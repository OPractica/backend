from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile

from app.services.voice.storage import STORAGE_DIR

# A recording is up to 60 s (duration.py). A minute of the WAV the assistant
# writes in Safari (16 kHz mono) is about 2 MB; webm/ogg are much smaller.
MAX_AUDIO_BYTES = 4_000_000
CHUNK_SIZE = 1024 * 1024

SUPPORTED_EXTENSIONS = {
    ".flac",
    ".mp3",
    ".mp4",
    ".mpeg",
    ".mpga",
    ".m4a",
    ".ogg",
    ".wav",
    ".webm",
}


class InvalidAudioError(ValueError):
    """The uploaded file is empty, invalid, or unsupported."""


class AudioTooLargeError(ValueError):
    """The uploaded audio exceeds the configured size limit."""


def _detect_audio_suffix(header: bytes) -> str | None:
    """Return the extension of the audio container found in the header, if any."""
    if header.startswith(b"RIFF") and header[8:12] == b"WAVE":
        return ".wav"

    if header.startswith(b"fLaC"):
        return ".flac"

    if header.startswith(b"OggS"):
        return ".ogg"

    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"

    if header[4:8] == b"ftyp":
        return ".mp4"

    if header.startswith(b"ID3") or (
        len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0
    ):
        return ".mp3"

    return None


# Extensions that name the same container as the detected one.
_SAME_CONTAINER = {
    ".mp4": {".mp4", ".m4a"},
    ".mp3": {".mp3", ".mpeg", ".mpga"},
}


async def save_uploaded_audio(file: UploadFile) -> Path:
    """Validate and store uploaded audio with a random filename."""
    suffix = Path(file.filename or "").suffix.lower()

    if suffix not in SUPPORTED_EXTENSIONS:
        raise InvalidAudioError("Unsupported audio format")

    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    audio_path = STORAGE_DIR / f"{uuid4().hex}{suffix}"

    total_size = 0
    header = b""

    try:
        with audio_path.open("xb") as destination:
            while chunk := await file.read(CHUNK_SIZE):
                total_size += len(chunk)

                if total_size > MAX_AUDIO_BYTES:
                    raise AudioTooLargeError("Audio file exceeds the 4 MB limit")

                if len(header) < 16:
                    header += chunk[: 16 - len(header)]

                destination.write(chunk)

        if total_size == 0:
            raise InvalidAudioError("Audio file is empty")

        # The format comes from the file content, not the name: browsers do not always
        # report the type they recorded (Firefox), so the extension may not match.
        detected = _detect_audio_suffix(header)
        if detected is None:
            raise InvalidAudioError(
                "File content does not match a supported audio format"
            )

        if suffix not in _SAME_CONTAINER.get(detected, {detected}):
            renamed = audio_path.with_suffix(detected)
            audio_path.rename(renamed)
            audio_path = renamed

        return audio_path

    except BaseException:
        with suppress(OSError):
            audio_path.unlink(missing_ok=True)
        raise
