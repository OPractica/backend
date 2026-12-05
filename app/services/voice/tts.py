"""Text to speech for the assistant's answers (POST /ai/speak), with Azure AI Speech.

The answer is turned into plain text first: Markdown marks are removed, so
they are not read aloud, and a long answer is cut at the end of the last
sentence that fits AZURE_TTS_MAX_CHARS. The free tier has about half a
million characters a month.

https://learn.microsoft.com/azure/ai-services/speech-service/rest-text-to-speech
"""

import re
from xml.sax.saxutils import escape

import httpx

from app.ai.language import detect_confident
from app.core.config import settings
from app.services.voice.azure_http import check_status, request_error
from app.services.voice.errors import SpeechServiceError, SpeechServiceRejected

AUDIO_MEDIA_TYPE = "audio/mpeg"
AZURE_OUTPUT_FORMAT = "audio-24khz-48kbitrate-mono-mp3"
TIMEOUT_SECONDS = 15.0

CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
EMPHASIS = re.compile(r"\*+|__+|~~|`")
HEADING = re.compile(r"^\s{0,3}(#{1,6}\s+|>\s*)")
SENTENCE_BREAK = re.compile(r"[.!?…](?=\s|$)")
LIST_MARKER = re.compile(r"^\s*([-*+•]|\d+[.)])(\s+|$)")
SENTENCE_END = ".!?…:;"


class TtsUnavailable(SpeechServiceError):
    """The server has no voice: AZURE_SPEECH_KEY is not set."""


def voice_for(language: str) -> str:
    voices = {
        "ru": settings.azure_tts_voice_ru,
        "ro": settings.azure_tts_voice_ro,
        "en": settings.azure_tts_voice_en,
    }
    return voices.get(language, settings.azure_tts_voice_en)


# Common English words: a text with them and without Russian or Romanian
# signs is English, whatever language the dialog has
ENGLISH_WORDS = frozenset(
    {
        "the", "you", "your", "is", "are", "for", "please", "seat", "seats",
        "booking", "book", "free", "which", "would", "and", "to", "from", "at",
    }
)  # fmt: skip


def spoken_language(text: str, language: str) -> str:
    """Language of the voice that reads the text.

    The voice follows the text itself when its language is sure: an English
    answer in a Romanian dialog read by the Romanian voice sounds like Spanish
    (live check). Otherwise the language of the dialog is kept.
    """
    found = detect_confident(text)
    if found in ("ru", "ro"):
        return found
    words = {word.strip(".,:;!?()\"'").casefold() for word in text.split()}
    if found == "en" and words & ENGLISH_WORDS:
        return "en"
    return language


def speech_text(text: str, max_chars: int | None = None) -> str:
    """Plain text to read aloud: no Markdown, each line a sentence, not too long."""
    limit = max_chars or settings.azure_tts_max_chars
    text = CODE_BLOCK.sub(" ", text)
    text = LINK.sub(r"\1", text)
    text = EMPHASIS.sub("", text)

    sentences = []
    for line in text.splitlines():
        line = HEADING.sub("", line)
        line = LIST_MARKER.sub("", line).strip()
        if not any(ch.isalnum() for ch in line):
            continue
        if line[-1] not in SENTENCE_END:
            line += "."
        sentences.append(line)
    spoken = " ".join(sentences)

    if len(spoken) <= limit:
        return spoken
    cut = spoken[:limit]
    # A sentence ends where a space follows the mark: "05.12.2026" and "3.5" go on.
    # One more character is looked at, to see the space after a mark at the limit.
    ends = [
        m.start()
        for m in SENTENCE_BREAK.finditer(spoken[: limit + 1])
        if m.start() < limit
    ]
    if ends:
        return spoken[: ends[-1] + 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut[: limit - 1]) + "."


async def synthesize_with_azure(
    text: str,
    voice: str,
    client: httpx.AsyncClient | None = None,
) -> bytes:
    if not settings.azure_speech_key:
        raise TtsUnavailable("Azure Speech is not configured: set AZURE_SPEECH_KEY")

    locale = voice[:5]
    # The answer may contain <, & or quotes: escaped, they can't break the SSML
    ssml = (
        f"<speak version='1.0' xml:lang='{locale}'>"
        f"<voice name='{escape(voice)}'>{escape(text)}</voice></speak>"
    )
    url = (
        f"https://{settings.azure_speech_region}.tts.speech.microsoft.com"
        "/cognitiveservices/v1"
    )
    headers = {
        "Ocp-Apim-Subscription-Key": settings.azure_speech_key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": AZURE_OUTPUT_FORMAT,
        "User-Agent": "office-booking",
    }

    own_client = client is None
    http = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
    try:
        response = await http.post(url, content=ssml.encode("utf-8"), headers=headers)
    except httpx.HTTPError as exc:
        raise request_error(exc) from None
    finally:
        if own_client:
            await http.aclose()

    check_status(response.status_code)
    if not response.content:
        raise SpeechServiceError("Azure Speech returned no audio")
    return response.content


async def synthesize(text: str, language: str) -> bytes:
    """MP3 audio of the text, spoken in the voice of its language."""
    spoken = speech_text(text)
    if not spoken:
        raise SpeechServiceRejected("Nothing to speak")
    return await synthesize_with_azure(
        spoken, voice_for(spoken_language(spoken, language))
    )
