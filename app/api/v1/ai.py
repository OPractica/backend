import logging
from typing import Annotated

from fastapi import APIRouter, Body, Response, status
from langchain_core.exceptions import ModelRateLimitError

from app.ai.chat import run_chat
from app.ai.llm import MODEL_ERRORS, LLMNotConfiguredError
from app.api.deps import CurrentUser
from app.api.errors import APIError
from app.api.openapi import (
    AUTH_RESPONSES,
    error_response,
    example_response,
)
from app.schemas.schemas import ChatRequest, ChatResponse, SpeakRequest
from app.services.voice.errors import (
    SpeechKeyRejected,
    SpeechServiceBusy,
    SpeechServiceError,
    SpeechServiceRejected,
)
from app.services.voice.tts import AUDIO_MEDIA_TYPE, TtsUnavailable, synthesize

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Chat with the booking assistant",
    description=(
        "Sends a text message to the AI assistant, which can find free seats and "
        "book or cancel them. Pass the `session_id` from the previous answer to "
        "continue the same conversation."
    ),
    responses={
        200: example_response(
            "The assistant answer",
            {
                "answer": "Seat A-01 is free tomorrow from 09:00 to 13:00. Book it?",
                "session_id": "5f0c1c1e-8f7a-4b0e-9d0b-2a7c3a6f9e11",
                "language": "en",
            },
        ),
        429: error_response(
            "The AI provider rate limit is reached",
            "the AI assistant is busy, try again in a minute",
            "ai_busy",
        ),
        503: error_response(
            "The AI assistant is not configured or the provider failed",
            "the AI assistant is temporarily unavailable",
            "ai_unavailable",
        ),
        **AUTH_RESPONSES,
    },
)
async def chat(
    body: Annotated[
        ChatRequest,
        Body(
            openapi_examples={
                "new_conversation": {
                    "summary": "Start a conversation",
                    "value": {"text": "Find me a free seat tomorrow morning"},
                },
                "follow_up": {
                    "summary": "Continue a conversation",
                    "value": {
                        "text": "Yes, book it",
                        "session_id": "5f0c1c1e-8f7a-4b0e-9d0b-2a7c3a6f9e11",
                    },
                },
            }
        ),
    ],
    current_user: CurrentUser,
):
    try:
        answer, session_id, language = await run_chat(
            current_user.id, body.text, body.session_id, body.language
        )
    except ModelRateLimitError:
        raise APIError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="the AI assistant is busy, try again in a minute",
            code="ai_busy",
        ) from None
    except (*MODEL_ERRORS, LLMNotConfiguredError):
        raise APIError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="the AI assistant is temporarily unavailable",
            code="ai_unavailable",
        ) from None
    return ChatResponse(answer=answer, session_id=session_id, language=language)


@router.post(
    "/speak",
    response_class=Response,
    summary="Read an assistant answer aloud",
    description=(
        "Returns MP3 audio of the text in the voice of `language` (Azure Speech). "
        "Markdown is removed, and a text longer than the server limit is read up "
        "to the last sentence that fits. Use the `language` from `/ai/chat`."
    ),
    responses={
        200: {"content": {AUDIO_MEDIA_TYPE: {}}, "description": "MP3 audio"},
        422: error_response(
            "The text has nothing to read aloud",
            "the text has nothing to read aloud",
            "tts_empty",
        ),
        429: error_response(
            "The speech service rate limit or monthly quota is reached",
            "speech synthesis is busy, try again later",
            "tts_busy",
        ),
        503: error_response(
            "Speech synthesis is not configured or the service failed",
            "speech synthesis is temporarily unavailable",
            "tts_unavailable",
        ),
        **AUTH_RESPONSES,
    },
)
async def speak(body: SpeakRequest, current_user: CurrentUser) -> Response:
    try:
        audio = await synthesize(body.text, body.language)
    except SpeechServiceRejected:
        raise APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="the text has nothing to read aloud",
            code="tts_empty",
        ) from None
    except SpeechServiceBusy:
        raise APIError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="speech synthesis is busy, try again later",
            code="tts_busy",
        ) from None
    except TtsUnavailable:
        raise APIError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="speech synthesis is temporarily unavailable",
            code="tts_unavailable",
        ) from None
    except SpeechServiceError as exc:
        log = logger.error if isinstance(exc, SpeechKeyRejected) else logger.warning
        log("Text-to-speech failed: %s", exc)
        raise APIError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="speech synthesis is temporarily unavailable",
            code="tts_unavailable",
        ) from None

    return Response(
        content=audio,
        media_type=AUDIO_MEDIA_TYPE,
        headers={"Cache-Control": "no-store", "Content-Language": body.language},
    )
