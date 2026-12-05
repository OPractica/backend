"""Speech to text: Azure AI Speech, with Groq Whisper as the reserve."""

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path

from groq import Groq, GroqError

from app.ai.language import detect_confident, detect_language
from app.core.config import settings
from app.services.voice.azure_stt import transcribe_with_azure
from app.services.voice.errors import (
    SpeechKeyRejected,
    SpeechServiceError,
    SpeechServiceRejected,
    SpeechSetupError,
)
from app.services.voice.romanian import fix_romanian
from app.services.voice.room_names import OFFICE_NAMES, fix_room_names

logger = logging.getLogger(__name__)

# The model is set in app/core/config.py (WHISPER_MODEL in .env), like the other settings
WHISPER_MODEL = settings.whisper_model
# Fewer words than this, in Latin letters, may not show the language
SHORT_REPLY_WORDS = 3
# Below this Azure confidence the text is often not what was said, and Groq
# Whisper hears the recording again in the same language. Live check with the
# language of the site: right Romanian texts came at 0.81-0.96, wrong ones
# ("un lock la jump", "Saluto Cupem", "Salt ți-aus.") at 0.2-0.73; right
# Russian and English texts came at 0.85-0.9. The Romanian threshold is
# between the two groups, so a right text stays with Azure.
MIN_AZURE_CONFIDENCE = {"ro": 0.75, "ru": 0.6, "en": 0.6}
# A Whisper part above this chance of no speech and below this average log
# probability was made up on silence (the thresholds Whisper itself uses)
NO_SPEECH_PROB = 0.6
MIN_AVG_LOGPROB = -1.0
# Whisper replaces a doubtful Azure text only when Whisper itself is sure:
# no part is likely silence, and the average log probability of its words
# is at least this (about 0.6 per word, like the Azure threshold)
SURE_WHISPER_AVG_LOGPROB = math.log(0.6)
# Groq Whisper is the reserve: one try, and not longer than this. The
# client's own default is 60 s with two retries.
GROQ_TIMEOUT_SECONDS = 20.0
# Formats upload.py accepts that are not in Azure's list of supported formats
AZURE_UNLISTED_FORMATS = {".mp4", ".m4a", ".mpeg", ".mpga"}
SUPPORTED_LANGUAGES = {"ru", "ro", "en"}

LANGUAGE_ALIASES = {
    "ru": "ru",
    "russian": "ru",
    "ro": "ro",
    "romanian": "ro",
    "en": "en",
    "english": "en",
}

# Whisper keeps the spelling of words from the prompt, so the meeting room
# names and seat labels are recognized as written in the office. The prompt
# has no sentences in any one language: it must not push Whisper towards
# Russian, Romanian or English when the language is detected automatically.
VOCABULARY_PROMPT = ", ".join(OFFICE_NAMES) + "."
# The office names in a text, left out when the language of a short reply is decided
OFFICE_NAME_WORDS = re.compile(
    "|".join(re.escape(name) for name in OFFICE_NAMES), re.IGNORECASE
)


# A recognizer may write its own tags for a recording without speech:
# the live check gave "Cnoise unknown." for noise. A text of such tags only
# is no speech, so it is not sent to the assistant.
# The tags are removed with one simple pattern, and then the rest is checked
# for letters and digits. One pattern for the whole text, with a repeated
# group of tags, took seconds on a text of many tags (catastrophic
# backtracking) and held the whole server meanwhile.
NOISE_TAG = re.compile(
    r"[<\[(]?\w?(?:noise|unknown|unk|music|silence|inaudible)[>\])]?",
    re.IGNORECASE,
)


def is_noise_only(text: str) -> bool:
    """The text has noise tags and nothing else: no letters, no digits."""
    if not NOISE_TAG.search(text):
        return False
    rest = NOISE_TAG.sub(" ", text)
    return not any(ch.isalnum() for ch in rest)


def _check_speech(text: str) -> str:
    """The text, or ValueError when it holds only noise tags."""
    if is_noise_only(text):
        raise ValueError("Transcription is empty")
    return text


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str


def _request_transcription(
    file_path: str | Path,
    language: str | None,
    response_format: str,
) -> tuple[str, object]:
    if language is not None and language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")

    path = Path(file_path)
    client = Groq(
        api_key=settings.groq_api_key,
        timeout=GROQ_TIMEOUT_SECONDS,
        max_retries=0,
    )

    try:
        with path.open("rb") as audio:
            options = {
                "file": audio,
                "model": WHISPER_MODEL,
                "response_format": response_format,
                "prompt": VOCABULARY_PROMPT,
            }

            if language is not None:
                options["language"] = language

            result = client.audio.transcriptions.create(**options)
    finally:
        # The client holds a pool of HTTP connections: one client per request
        client.close()

    text = _speech_only(
        getattr(result, "text", None), getattr(result, "segments", None)
    )

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Transcription is empty")

    return text.strip(), result


def _field(segment: object, name: str) -> object:
    if isinstance(segment, dict):
        return segment.get(name)
    return getattr(segment, name, None)


def _made_up_on_silence(segment: object) -> bool:
    no_speech = _field(segment, "no_speech_prob")
    logprob = _field(segment, "avg_logprob")
    return (
        isinstance(no_speech, int | float)
        and isinstance(logprob, int | float)
        and no_speech > NO_SPEECH_PROB
        and logprob < MIN_AVG_LOGPROB
    )


def whisper_is_sure(response: object) -> bool:
    """Whisper is sure of its text: then it may replace a doubtful Azure text.

    Sure means: Whisper gave its parts (response_format "verbose_json"), no
    part it kept is likely silence, and its words are likely on average
    (SURE_WHISPER_AVG_LOGPROB). Without the parts nothing shows how sure it
    is, so it is not sure.
    """
    segments = _field(response, "segments")
    if not isinstance(segments, list) or not segments:
        return False
    total = weighted = 0.0
    for segment in segments:
        if _made_up_on_silence(segment):
            continue
        part = _field(segment, "text")
        if not isinstance(part, str) or not part.strip():
            continue
        no_speech = _field(segment, "no_speech_prob")
        logprob = _field(segment, "avg_logprob")
        if isinstance(no_speech, bool) or not isinstance(no_speech, int | float):
            return False
        if isinstance(logprob, bool) or not isinstance(logprob, int | float):
            return False
        if no_speech > NO_SPEECH_PROB:
            return False
        # A longer part counts more
        size = len(part.strip())
        total += size
        weighted += logprob * size
    return total > 0 and weighted / total >= SURE_WHISPER_AVG_LOGPROB


def _speech_only(text: object, segments: object) -> object:
    """The text without the parts Whisper made up on silence.

    On silence Whisper may write a phrase nobody said ("Thank you."). Such a
    part is both likely no speech and written with low confidence: the same
    test Whisper itself uses (no_speech_prob above 0.6, avg_logprob below -1).
    Without segments (response_format "json") the text is kept as it is.
    """
    if not isinstance(segments, list) or not segments:
        return text
    kept = []
    for segment in segments:
        if _made_up_on_silence(segment):
            continue
        part = _field(segment, "text")
        if isinstance(part, str) and part.strip():
            kept.append(part.strip())
    return " ".join(kept)


def _normalize_detected_language(language: object) -> str:
    if not isinstance(language, str) or not language.strip():
        raise ValueError("Detected language is missing")

    normalized = language.strip().casefold()
    normalized = normalized.replace("_", "-")

    if normalized in LANGUAGE_ALIASES:
        return LANGUAGE_ALIASES[normalized]

    base_language = normalized.split("-", maxsplit=1)[0]

    if base_language in SUPPORTED_LANGUAGES:
        return base_language

    raise ValueError("Unsupported detected language")


# Whisper sometimes labels short Romanian speech as a neighbour Romance
# language. The text itself is still Romanian, so it is kept as Romanian
# instead of being rejected.
ROMANCE_NEIGHBOURS = {
    "it", "italian", "es", "spanish", "pt", "portuguese",
    "ca", "catalan", "gl", "galician",
}  # fmt: skip
# Accented Russian is sometimes labelled as a neighbour Cyrillic language
CYRILLIC_NEIGHBOURS = {
    "uk", "ukrainian", "be", "belarusian", "bg", "bulgarian",
    "sr", "serbian", "mk", "macedonian",
}  # fmt: skip
CYRILLIC = re.compile(r"[Ѐ-ӿ]")
LATIN = re.compile(r"[A-Za-zÀ-ɏ]")


def fix_misheard_words(text: str, language: str) -> str:
    """Put back office words that speech recognition bends in a known way."""
    if language != "ro":
        return text
    return fix_romanian(text)


def _resolve_detected_language(
    detected: object,
    text: str,
    context_language: str | None,
) -> str:
    """Office language of the speech from the label the recognizer gave."""
    if (not isinstance(detected, str) or not detected.strip()) and context_language:
        return context_language
    try:
        return _normalize_detected_language(detected)
    except ValueError:
        label = str(detected).strip().casefold().replace("_", "-")
        base = label.split("-", maxsplit=1)[0]
        cyrillic = len(CYRILLIC.findall(text))
        latin = len(LATIN.findall(text))
        if (
            label in ROMANCE_NEIGHBOURS or base in ROMANCE_NEIGHBOURS
        ) and latin > cyrillic:
            return "ro"
        if (
            label in CYRILLIC_NEIGHBOURS or base in CYRILLIC_NEIGHBOURS
        ) and cyrillic > latin:
            return "ru"
        raise


def _check_audio_file(file_path: str | Path) -> Path:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")
    if path.stat().st_size == 0:
        raise ValueError("Audio file is empty")
    return path


def _azure_language(locale: object) -> str | None:
    """ "ro" for "ro-RO" and so on; None for a locale outside the office languages."""
    try:
        return _normalize_detected_language(locale)
    except ValueError:
        return None


def _recognize(
    file_path: str | Path,
    language: str | None,
    response_format: str,
) -> tuple[str, object, str]:
    """Recognize speech with Azure, or with Groq Whisper when Azure fails.

    Returns the text, the language label of the service and the service name.
    Azure recognizes first, in the language given (the language of the
    site). Groq Whisper is only the reserve:
    - Azure is not sure of its text: Whisper hears the recording again in
      the same language, and its text is taken only when Whisper itself is
      sure (whisper_is_sure); otherwise, or if Whisper fails, Azure's text
      is kept;
    - Azure itself fails (no key, 401/403, 429, 5xx, timeout or network):
      Whisper takes over.
    When Azure hears only noise, refuses the audio or hears no speech, Groq
    would not do better: ValueError or the error goes straight to the user,
    who is asked to say it again.
    """
    path = _check_audio_file(file_path)

    if settings.azure_speech_key:
        try:
            text, locale, confidence = transcribe_with_azure(path, language)
        except SpeechServiceRejected as exc:
            # Azure does not list the MP4 container (Safari records in it) and
            # MPEG, which Whisper reads: only for them Groq gets a second try
            if (
                path.suffix.lower() not in AZURE_UNLISTED_FORMATS
                or not settings.groq_api_key
            ):
                raise
            logger.warning(
                "Azure Speech refused %s (%s), using Groq Whisper", path.suffix, exc
            )
        except SpeechServiceError as exc:
            # An error of the setup (wrong key, wrong region or request) is
            # not a passing failure: it is logged as an error, so it is not
            # lost behind the reserve
            log = (
                logger.error
                if isinstance(exc, SpeechKeyRejected | SpeechSetupError)
                else logger.warning
            )
            if not settings.groq_api_key:
                raise
            log("Azure Speech failed (%s), using Groq Whisper", exc)
        else:
            if is_noise_only(text):
                # Only noise tags: nobody spoke. Whisper is not asked, as on
                # noise it writes phrases nobody said ("Thank you.").
                raise ValueError("Transcription is empty")
            heard = language or _azure_language(locale)
            unsure = confidence is not None and confidence < MIN_AZURE_CONFIDENCE.get(
                heard or "", 0.6
            )
            if settings.groq_api_key and unsure:
                # Whisper is told the language only when that language is
                # sure: the one of the site, never one Azure guessed on a
                # doubtful text (the live check gave Romanian speech labelled
                # Russian at 0.3, and Whisper told "ru" wrote it in Cyrillic).
                logger.info(
                    "Azure Speech is not sure of its text (%s, confidence %s), "
                    "asking Groq Whisper",
                    locale,
                    confidence,
                )
                try:
                    whisper_text, response = _request_transcription(
                        path, language, "verbose_json"
                    )
                except (GroqError, ValueError) as exc:
                    logger.warning(
                        "Groq Whisper failed (%s), keeping Azure Speech text",
                        type(exc).__name__,
                    )
                else:
                    if whisper_is_sure(response) and not is_noise_only(whisper_text):
                        label = language or getattr(response, "language", None)
                        logger.info("Speech recognized by Groq Whisper")
                        return whisper_text, label, "groq"
                    logger.info("Groq Whisper is not sure either, keeping Azure text")
            logger.info("Speech recognized by Azure Speech")
            return text, locale, "azure"
    elif not settings.groq_api_key:
        raise SpeechServiceError(
            "No speech service is configured: set AZURE_SPEECH_KEY"
        )
    else:
        logger.info("AZURE_SPEECH_KEY is not set, using Groq Whisper")

    text, response = _request_transcription(path, language, response_format)
    logger.info("Speech recognized by Groq Whisper")
    return text, getattr(response, "language", None), "groq"


def is_short_latin_reply(text: str) -> bool:
    """A reply like "da", "Ketchup" or "7-A03" that does not show its language."""
    return len(text.split()) < SHORT_REPLY_WORDS and not CYRILLIC.search(text)


def _resolve_language(
    text: str,
    label: object,
    service: str,
    context_language: str | None,
) -> str:
    """Office language of the speech.

    A short Latin reply keeps the language of the dialog: a recognizer often
    labels "da" or a room name as English. Only Romanian words or letters
    in it are a sure sign of Romanian, but not those of an office name:
    "Cabină 1" is said the same way in every language.
    """
    if context_language and is_short_latin_reply(text):
        words = OFFICE_NAME_WORDS.sub(" ", text)
        if detect_language(words, default=context_language) == "ro":
            return "ro"
        return context_language

    if service == "azure":
        try:
            return _normalize_detected_language(label)
        except ValueError:
            return detect_confident(text) or detect_language(text)

    return _resolve_detected_language(label, text, context_language)


def transcribe_audio(
    file_path: str | Path,
    language: str | None = None,
) -> str:
    """Transcribe audio and return text (legacy interface)."""
    if language is not None and language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")
    text, _, _ = _recognize(file_path, language, response_format="json")
    return fix_room_names(_check_speech(text))


def transcribe_audio_with_language(
    file_path: str | Path,
    language: str | None = "auto",
    context_language: str | None = None,
) -> TranscriptionResult:
    """Transcribe audio and return its text and resolved language.

    context_language is the language of the dialog so far. It never forces
    the speech language; it only decides for a short reply that does not
    show one (a seat label, a room name, "da").
    """
    if language not in {None, "auto", *SUPPORTED_LANGUAGES}:
        raise ValueError("Unsupported language")
    if context_language not in {None, *SUPPORTED_LANGUAGES}:
        context_language = None

    requested_language = None if language in {None, "auto"} else language

    text, label, service = _recognize(
        file_path, requested_language, response_format="verbose_json"
    )
    _check_speech(text)
    resolved_language = requested_language or _resolve_language(
        text, label, service, context_language
    )

    return TranscriptionResult(
        text=fix_room_names(fix_misheard_words(text, resolved_language)),
        language=resolved_language,
    )
