import asyncio
import logging
import math
from contextlib import suppress
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile, status
from groq import APIConnectionError, APIStatusError, RateLimitError
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from app.api.deps import CurrentUser
from app.api.errors import APIError
from app.api.openapi import AUTH_RESPONSES
from app.core.db import SessionDep
from app.schemas.voice import VoiceProcessingResult, VoiceTranscriptionResponse
from app.services.voice.duration import MAX_AUDIO_SECONDS, is_too_long
from app.services.voice.errors import (
    SpeechServiceBusy,
    SpeechServiceError,
    SpeechServiceRejected,
)
from app.services.voice.process import process_voice_preferences
from app.services.voice.rate_limit import VOICE_REQUESTS_PER_MINUTE, voice_limiter
from app.services.voice.storage import save_voice_record
from app.services.voice.upload import (
    AudioTooLargeError,
    InvalidAudioError,
    save_uploaded_audio,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/voice", tags=["voice"])

# The client sends the language of the site, and speech is recognized in it.
# "auto" lets Azure choose between the three office languages.
Language = Literal["auto", "ru", "ro", "en"]


def voice_error(
    status_code: int,
    detail: str,
    code: str,
    headers: dict[str, str] | None = None,
) -> APIError:
    return APIError(
        status_code=status_code,
        detail=detail,
        code=code,
        headers=headers,
    )


@router.post(
    "/transcribe",
    response_model=VoiceTranscriptionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Transcribe audio and extract workspace preferences",
    description=(
        "Upload an audio recording in Russian, Romanian, or English, "
        f"up to {MAX_AUDIO_SECONDS} seconds. "
        "The service transcribes speech in the given language, "
        "extracts workspace preferences, and stores the recording "
        "with a 24-hour expiration. It does not create bookings. "
        f"A user may send up to {VOICE_REQUESTS_PER_MINUTE} recordings a minute."
    ),
    responses={
        413: {"description": "Audio file is too large or too long"},
        415: {"description": "Unsupported audio format"},
        422: {"description": "Audio cannot be transcribed"},
        429: {
            "description": "Too many recordings from the user, "
            "or transcription provider rate limit"
        },
        503: {"description": "Voice service unavailable"},
        **AUTH_RESPONSES,
    },
)
async def transcribe_voice(
    file: Annotated[
        UploadFile,
        File(description="Audio recording to transcribe"),
    ],
    current_user: CurrentUser,
    session: SessionDep,
    language: Annotated[Language, Form()] = "auto",
) -> VoiceTranscriptionResponse:
    """Process audio without triggering any booking actions."""

    audio_path: Path | None = None
    saved = False

    try:
        # Checked first: a refused request costs neither disk nor speech service
        wait = voice_limiter.check(current_user.id)
        if wait is not None:
            raise voice_error(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "too many recordings, try again in a minute",
                "voice_rate_limited",
                headers={"Retry-After": str(max(1, math.ceil(wait)))},
            )

        try:
            audio_path = await save_uploaded_audio(file)

        except AudioTooLargeError:
            raise voice_error(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "audio file is too large",
                "audio_too_large",
            ) from None

        except InvalidAudioError:
            raise voice_error(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "unsupported or invalid audio file",
                "invalid_audio",
            ) from None

        if await asyncio.to_thread(is_too_long, audio_path):
            raise voice_error(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"audio is longer than {MAX_AUDIO_SECONDS} seconds",
                "audio_too_long",
            )

        processing_task = asyncio.create_task(
            asyncio.to_thread(
                process_voice_preferences,
                audio_path,
                language,
            )
        )

        try:
            result = await asyncio.shield(processing_task)

        except asyncio.CancelledError:
            # A cancelled request does not stop the running thread.
            # Keep the audio file until the worker has finished.
            while not processing_task.done():
                try:
                    await asyncio.shield(processing_task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    logger.exception("Voice worker failed during request cancellation")
                    break

            try:
                processing_task.result()
            except Exception:
                logger.exception("Voice processing failed after request cancellation")

            raise

        except (RateLimitError, SpeechServiceBusy):
            raise voice_error(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "transcription service is busy, try again later",
                "voice_busy",
            ) from None

        except SpeechServiceRejected:
            raise voice_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "audio could not be processed",
                "audio_unprocessable",
            ) from None

        except SpeechServiceError:
            logger.exception("Speech-to-text service failed")
            raise voice_error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "transcription service is unavailable",
                "voice_unavailable",
            ) from None

        except APIConnectionError as exc:
            logger.warning("Groq Whisper is unreachable: %s", type(exc).__name__)
            raise voice_error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "transcription service is unavailable",
                "voice_unavailable",
            ) from None

        except APIStatusError as exc:
            # A wrong GROQ_API_KEY must not stay unnoticed behind a 503
            log = logger.error if exc.status_code in {401, 403} else logger.warning
            log("Groq Whisper answered %s", exc.status_code)
            if exc.status_code in {400, 413, 415, 422}:
                raise voice_error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "audio could not be processed",
                    "audio_unprocessable",
                ) from None

            raise voice_error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "transcription service is unavailable",
                "voice_unavailable",
            ) from None

        except ValueError:
            raise voice_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "audio contains no usable speech or supported language",
                "transcription_invalid",
            ) from None

        try:
            processed = VoiceProcessingResult.model_validate(result)
            processed_data = processed.model_dump(mode="json")
        except (ValidationError, PydanticSerializationError):
            logger.exception("Voice processor returned invalid data")
            raise voice_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "voice processing returned invalid data",
                "voice_processing_invalid",
            ) from None

        saving_task = asyncio.create_task(
            save_voice_record(
                session=session,
                audio_path=audio_path,
                text=processed.transcription,
                language=processed.language,
                user_id=current_user.id,
            )
        )

        try:
            record = await asyncio.shield(saving_task)

        except asyncio.CancelledError:
            # The database operation must finish before file cleanup.
            while not saving_task.done():
                try:
                    await asyncio.shield(saving_task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    logger.exception("Voice save failed after request cancellation")
                    break

            if (
                saving_task.done()
                and not saving_task.cancelled()
                and saving_task.exception() is None
            ):
                # The save completed successfully: keep its audio file.
                saved = True

            raise

        except Exception:
            logger.exception("Failed to save voice record metadata")
            raise voice_error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "voice recording could not be saved",
                "voice_storage_unavailable",
            ) from None

        else:
            saved = True

        return VoiceTranscriptionResponse(
            record_id=record.id,
            expires_at=record.expires_at,
            **processed_data,
        )

    finally:
        await file.close()

        if audio_path is not None and not saved:
            with suppress(OSError):
                await asyncio.to_thread(
                    audio_path.unlink,
                    missing_ok=True,
                )
