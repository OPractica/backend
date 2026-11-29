import os
import re
from dataclasses import dataclass
from pathlib import Path

from groq import Groq

from app.core.config import settings

# whisper-large-v3 makes clearly fewer mistakes in Romanian and Russian than the
# "turbo" version; on Groq it is still fast. WHISPER_MODEL can switch it back.
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "whisper-large-v3")
SUPPORTED_LANGUAGES = {"ru", "ro", "en"}

LANGUAGE_ALIASES = {
    "ru": "ru",
    "russian": "ru",
    "ro": "ro",
    "romanian": "ro",
    "en": "en",
    "english": "en",
}


# Whisper keeps the spelling of words from the prompt, so the office vocabulary
# (room names, seat labels, equipment, days and times) is recognized correctly
# even in noise. The prompt is written in the dialog language: it also nudges
# Whisper to keep that language for short replies like "Ketchup".
CONTEXT_PROMPTS = {
    "ru": (
        "Здравствуйте. Мне нужно место у окна на завтра с 9 до 13. "
        "Хочу тихое место с двумя мониторами, но не у окна и без док-станции. "
        "Забронируй переговорную Chili, Ketchup или Boiling Room на среду "
        "на 5–7 человек, с телевизором и доской. Место 7-A03. Да, нет, отмени бронь."
    ),
    "ro": (
        "Salut! Bună ziua. Am nevoie de o masă cu un loc liniștit lângă fereastră, "
        "mâine de la 9 la 13. Nu vreau loc lângă geam, fără stație de andocare, "
        "să nu fie zgomot. Vreau două monitoare. Rezervați sala Chili, Ketchup "
        "sau Boiling Room miercuri pentru 5–7 persoane, cu televizor și tablă. "
        "Locul 7-A03. Nu contează. Da, nu, anulează rezervarea."
    ),
    "en": (
        "Hi! Hello. I need a quiet desk by the window tomorrow from 9 to 1 pm. "
        "Not by the window, please. I don't want a window seat and I don't need "
        "a docking station, without a dock is fine. "
        "Two monitors, please. Book the Chili, Ketchup or Boiling Room meeting "
        "room on Wednesday for 5 to 7 people, with a TV and a whiteboard. "
        "Seat 7-A03. It doesn't matter. Yes, no, cancel the booking."
    ),
}

# A transcription that repeats this many words of the prompt is an echo
PROMPT_ECHO_WORDS = 12

# Segments where Whisper itself is unsure: noise, music, or silence
NO_SPEECH_PROB = 0.6
MIN_AVG_LOGPROB = -1.0

# Phrases Whisper is known to invent on noise or silence (subtitle credits)
HALLUCINATIONS = (
    "продолжение следует",
    "субтитры",
    "редактор субтитров",
    "спасибо за просмотр",
    "подписывайтесь на канал",
    "thanks for watching",
    "thank you for watching",
    "subscribe to",
    "subtitles by",
    "mulțumesc pentru vizionare",
    "multumesc pentru vizionare",
    "abonează-te",
    # Endings of YouTube videos (cooking, vlogs) that Whisper was trained on
    "до встречи в следующем видео",
    "увидимся в следующем видео",
    "ставьте лайки",
    "не забудьте подписаться",
    "dimatorzok",
    "amara.org",
    "see you in the next video",
    "see you next time",
    "don't forget to subscribe",
    "like and subscribe",
    "next recipe",
    "să ne vedem la următoarea",
    "sa ne vedem la urmatoarea",
    "următoarea mea rețetă",
    "urmatoarea mea reteta",
    "nu uitați să vă abonați",
    "nu uitati sa va abonati",
    "abonați-vă",
    "abonati-va",
    "vă mulțumesc pentru vizionare",
    "pe data viitoare",
    "ne vedem în următorul video",
    "ne vedem in urmatorul video",
)


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _value(item: object, name: str) -> object:
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


def check_speech_quality(text: str, response: object, prompt: str | None) -> None:
    """Reject transcriptions that are noise rather than speech.

    Raises ValueError, which the API turns into 422: the client asks the
    user to repeat instead of sending invented text to the assistant.
    """
    words = _words(text)
    if not words:
        raise ValueError("Transcription has no words")

    if any(phrase in words for phrase in map(_words, HALLUCINATIONS)):
        raise ValueError("Transcription looks like a Whisper hallucination")

    # On silence Whisper may repeat a long piece of the prompt itself.
    # A short phrase from the prompt is normal speech ("am nevoie de o masă").
    if prompt and len(words.split()) >= PROMPT_ECHO_WORDS and words in _words(prompt):
        raise ValueError("Transcription repeats the prompt")

    segments = _value(response, "segments")
    if not isinstance(segments, list) or not segments:
        return

    def unsure(segment: object) -> bool:
        no_speech = _value(segment, "no_speech_prob")
        logprob = _value(segment, "avg_logprob")
        return (
            isinstance(no_speech, int | float)
            and isinstance(logprob, int | float)
            and no_speech > NO_SPEECH_PROB
            and logprob < MIN_AVG_LOGPROB
        )

    if all(unsure(segment) for segment in segments):
        raise ValueError("Transcription is not confident")


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str


def _request_transcription(
    file_path: str | Path,
    language: str | None,
    response_format: str,
    prompt: str | None = None,
    temperature: float | None = None,
) -> tuple[str, object]:
    if language is not None and language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")

    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")

    if path.stat().st_size == 0:
        raise ValueError("Audio file is empty")

    client = Groq(api_key=settings.groq_api_key)

    with path.open("rb") as audio:
        options = {
            "file": audio,
            "model": WHISPER_MODEL,
            "response_format": response_format,
        }

        if language is not None:
            options["language"] = language

        if prompt:
            options["prompt"] = prompt

        if temperature is not None:
            options["temperature"] = temperature

        result = client.audio.transcriptions.create(**options)

    text = getattr(result, "text", None)

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Transcription is empty")

    return text.strip(), result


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


def transcribe_audio(
    file_path: str | Path,
    language: str | None = None,
) -> str:
    """Transcribe audio and return text (legacy interface)."""
    text, _ = _request_transcription(
        file_path,
        language,
        response_format="json",
    )
    return text


def transcribe_audio_with_language(
    file_path: str | Path,
    language: str | None = "auto",
    context_language: str | None = None,
) -> TranscriptionResult:
    """Transcribe audio and return its text and resolved language.

    context_language: the language the dialog is in. Whisper first transcribes
    in this language (with its vocabulary prompt); another language wins only
    when Whisper is clearly more certain of it (see _transcribe_in_dialog).
    """
    if language not in {None, "auto", *SUPPORTED_LANGUAGES}:
        raise ValueError("Unsupported language")

    if context_language is not None and context_language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported context language")

    requested_language = None if language in {None, "auto"} else language
    prompt = CONTEXT_PROMPTS.get(context_language or requested_language or "")

    if requested_language is not None or context_language is None:
        text, response = _request_transcription(
            file_path,
            requested_language,
            response_format="verbose_json",
            prompt=prompt,
            # Deterministic decoding: fewer invented words on noisy audio
            temperature=0,
        )
        if requested_language is not None:
            resolved_language = requested_language
        else:
            resolved_language = _normalize_detected_language(
                getattr(response, "language", None)
            )
    else:
        text, response, resolved_language = _transcribe_in_dialog(
            file_path, context_language, prompt
        )
        # The prompt of the language that won: an echo is checked against it
        prompt = CONTEXT_PROMPTS.get(resolved_language, prompt)

    check_speech_quality(text, response, prompt)

    return TranscriptionResult(
        text=text,
        language=resolved_language,
    )


# How much better (in average log-probability) the detected language must
# score to win over the dialog language. Language detection on a few seconds
# of speech is unreliable: Whisper often hears Romanian as Russian or Ukrainian.
CONTEXT_LANGUAGE_BONUS = 0.15
# A transcription in the dialog language at least this certain is accepted at
# once. Clear speech usually scores -0.1...-0.4; speech in another language
# forced into the dialog language scores much lower.
CONFIDENT_LOGPROB = -0.45


def _supported_language(language: object) -> str | None:
    try:
        return _normalize_detected_language(language)
    except ValueError:
        return None


def _confidence(response: object) -> float:
    """Average log-probability of the transcription; higher is more certain."""
    segments = _value(response, "segments")
    if not isinstance(segments, list):
        return float("-inf")
    values = [
        value
        for value in (_value(segment, "avg_logprob") for segment in segments)
        if isinstance(value, int | float)
    ]
    return sum(values) / len(values) if values else float("-inf")


def _transcribe_in_dialog(
    file_path: str | Path,
    context_language: str,
    prompt: str | None,
) -> tuple[str, object, str]:
    """Transcribe speech of a dialog whose language is known.

    Whisper decodes much better when it is told the language: so the first
    pass uses the dialog language. Only when that result is not certain
    (the user may have switched language) a second pass detects the language.
    It has no prompt: a prompt in the dialog language pulls the detection
    towards that language and makes Whisper drop or bend words of another
    one. If another supported language is detected, a third pass transcribes
    in that language with its own prompt, and the more certain result wins.
    """
    try:
        text, response = _request_transcription(
            file_path,
            context_language,
            response_format="verbose_json",
            prompt=prompt,
            temperature=0,
        )
    except ValueError:
        text, response = "", None

    if response is not None and _confidence(response) >= CONFIDENT_LOGPROB:
        return text, response, context_language

    try:
        auto_text, auto_response = _request_transcription(
            file_path,
            None,
            response_format="verbose_json",
            temperature=0,
        )
    except ValueError:
        if response is None:
            raise
        return text, response, context_language

    detected = _supported_language(getattr(auto_response, "language", None))

    if detected is None or detected == context_language:
        if response is None:
            if detected is None:
                raise ValueError("Unsupported detected language")
            return auto_text, auto_response, detected
        return text, response, context_language

    # Another supported language: transcribe it as well as the dialog one,
    # with the language set and its own vocabulary.
    try:
        other_text, other_response = _request_transcription(
            file_path,
            detected,
            response_format="verbose_json",
            prompt=CONTEXT_PROMPTS.get(detected),
            temperature=0,
        )
    except ValueError:
        other_text, other_response = auto_text, auto_response

    if response is None or (
        _confidence(other_response) > _confidence(response) + CONTEXT_LANGUAGE_BONUS
    ):
        return other_text, other_response, detected
    return text, response, context_language
