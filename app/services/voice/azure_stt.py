"""Speech to text with Azure AI Speech (Fast transcription REST API).

One synchronous request per recording. Azure gets the three office languages
as candidate locales and identifies the spoken one itself; the locale of the
longest recognized speech is taken as the language of the recording. The
meeting room names and seat labels go in a phrase list, so they are written
as in the office.

https://learn.microsoft.com/azure/ai-services/speech-service/fast-transcription-create
"""

import json
from pathlib import Path

import httpx

from app.core.config import settings
from app.services.voice.azure_http import check_status, request_error
from app.services.voice.errors import (
    SpeechServiceError,
    SpeechServiceRejected,
    SpeechSetupError,
)
from app.services.voice.room_names import OFFICE_NAMES

# The phrase list needs API version 2025-10-15 or later
API_VERSION = "2025-10-15"
TIMEOUT_SECONDS = 30.0

LOCALES = {"ru": "ru-RU", "ro": "ro-RO", "en": "en-US"}
CANDIDATE_LOCALES = ["ru-RU", "ro-RO", "en-US"]

# The room names and a seat label, which general speech recognition spells
# its own way. The live check gave the same text with and without them, so
# the names are also put back after recognition (room_names.py).
PHRASES = list(OFFICE_NAMES)

# Answers where the audio itself is the problem: another service won't do better
REJECTED_STATUSES = {413, 415, 422}
# A 400 answer has an error code. These codes are about the audio itself; any
# other 400 (InvalidLocale, InvalidParameter, ...) is an error of the setup.
# https://learn.microsoft.com/rest/api/speechtotext/transcriptions/transcribe
AUDIO_ERROR_CODES = {
    "InvalidAudioFormat",
    "EmptyAudioFile",
    "AudioLengthLimitExceeded",
    "BadChannelConfiguration",
    "NoLanguageIdentified",
    "MultipleLanguagesIdentified",
    "UnsupportedMediaType",
    "UnprocessableEntity",
}


class AzureNotConfigured(SpeechServiceError):
    """AZURE_SPEECH_KEY is not set."""


def _transcription_url() -> str:
    if not settings.azure_speech_key:
        raise AzureNotConfigured("Azure Speech is not configured: set AZURE_SPEECH_KEY")
    region = settings.azure_speech_region
    return (
        f"https://{region}.api.cognitive.microsoft.com"
        "/speechtotext/transcriptions:transcribe"
    )


def main_locale(phrases: object) -> str | None:
    """Locale with the longest recognized speech, or None if Azure gave none."""
    if not isinstance(phrases, list):
        return None
    durations: dict[str, float] = {}
    for phrase in phrases:
        if not isinstance(phrase, dict):
            continue
        locale = phrase.get("locale")
        duration = phrase.get("durationMilliseconds")
        if not isinstance(locale, str) or not locale:
            continue
        if not isinstance(duration, int | float):
            duration = 0
        durations[locale] = durations.get(locale, 0) + duration
    if not durations:
        return None
    return max(durations, key=lambda locale: durations[locale])


def main_confidence(phrases: object) -> float | None:
    """How sure Azure is of the text, from 0 to 1, or None if it did not say.

    The confidence of each phrase counts by the length of its speech.
    """
    if not isinstance(phrases, list):
        return None
    total = weighted = 0.0
    for phrase in phrases:
        if not isinstance(phrase, dict):
            continue
        confidence = phrase.get("confidence")
        duration = phrase.get("durationMilliseconds")
        if isinstance(confidence, bool) or not isinstance(confidence, int | float):
            continue
        if isinstance(duration, bool) or not isinstance(duration, int | float):
            duration = 0
        duration = max(duration, 1)
        total += duration
        weighted += confidence * duration
    return weighted / total if total else None


def error_codes(response: httpx.Response) -> list[str]:
    """The error codes of an Azure answer: the main one and the inner ones."""
    try:
        error = response.json()
    except ValueError:
        return []
    codes = []
    # The code may be at the top or under "error", with inner codes nested
    if isinstance(error, dict) and isinstance(error.get("error"), dict):
        error = error["error"]
    while isinstance(error, dict) and len(codes) < 5:
        code = error.get("code")
        if isinstance(code, str):
            codes.append(code)
        error = error.get("innerError")
    return codes


def _check_bad_request(response: httpx.Response) -> None:
    """A 400 answer: bad audio, or a request Azure does not take (the setup)."""
    codes = error_codes(response)
    if AUDIO_ERROR_CODES.intersection(codes):
        raise SpeechServiceRejected(f"Azure Speech rejected the audio: {codes}")
    raise SpeechSetupError(f"Azure Speech refused the request: 400 {codes}")


def _post(http: httpx.Client, url: str, path: Path, definition: dict) -> httpx.Response:
    try:
        with path.open("rb") as audio:
            return http.post(
                url,
                params={"api-version": API_VERSION},
                headers={"Ocp-Apim-Subscription-Key": settings.azure_speech_key},
                files={"audio": (path.name, audio, "application/octet-stream")},
                data={"definition": json.dumps(definition, ensure_ascii=False)},
            )
    except httpx.HTTPError as exc:
        raise request_error(exc) from None


def transcribe_with_azure(
    file_path: str | Path,
    language: str | None,
    client: httpx.Client | None = None,
) -> tuple[str, str | None, float | None]:
    """Transcribe a recording: its text, the recognized locale and the confidence.

    language is "ru", "ro", "en" or None. None lets Azure choose between the
    three office languages.

    Raises AzureNotConfigured without a key, SpeechServiceBusy on 429,
    SpeechServiceRejected when Azure refuses the audio, SpeechSetupError on
    a 400 that is not about the audio, SpeechKeyRejected on 401/403,
    SpeechServiceError on other failures (5xx, timeout, network) and
    ValueError when the recording has no speech.
    """
    url = _transcription_url()
    locales = [LOCALES[language]] if language else CANDIDATE_LOCALES
    definition = {"locales": locales, "phraseList": {"phrases": PHRASES}}
    path = Path(file_path)

    own_client = client is None
    http = client or httpx.Client(timeout=TIMEOUT_SECONDS)
    try:
        response = _post(http, url, path, definition)
    finally:
        if own_client:
            http.close()

    status = response.status_code
    if status == 400:
        _check_bad_request(response)
    if status in REJECTED_STATUSES:
        raise SpeechServiceRejected(f"Azure Speech rejected the audio: {status}")
    check_status(status)

    try:
        body = response.json()
    except ValueError as exc:
        raise SpeechServiceError("Azure Speech answered with invalid JSON") from exc
    if not isinstance(body, dict):
        raise SpeechServiceError("Azure Speech answered with unexpected JSON")

    texts = [
        phrase["text"].strip()
        for phrase in body.get("combinedPhrases") or []
        if isinstance(phrase, dict) and isinstance(phrase.get("text"), str)
    ]
    text = " ".join(part for part in texts if part)
    if not text:
        raise ValueError("Transcription is empty")

    phrases = body.get("phrases")
    return text, main_locale(phrases), main_confidence(phrases)
