"""Limits of /voice/transcribe: noise filter speed, recording length, requests per minute."""

import struct
import time

import pytest

from app.services.voice import duration
from app.services.voice.rate_limit import RateLimiter
from app.services.voice.transcribe import _check_speech, is_noise_only

# Noise tags


@pytest.mark.parametrize(
    "text",
    ["Cnoise unknown.", "<noise>", "[music] [silence]", "Unknown.", "<unk> <unk>"],
)
def test_noise_tags_only(text):
    assert is_noise_only(text)
    with pytest.raises(ValueError, match="Transcription is empty"):
        _check_speech(text)


@pytest.mark.parametrize(
    "text", ["A desk with no noise", "<unk> да", "...", "", "7-A03", "Musical room"]
)
def test_text_with_speech_is_not_noise(text):
    assert not is_noise_only(text)


@pytest.mark.parametrize(
    "text",
    [
        "<unk> " * 2000 + "да",
        "[music]" * 5000 + "x",
        "unknown " * 3000,
        "<" * 20000 + "noise",
    ],
    # Short ids: the id goes into an environment variable (32767 characters on Windows)
    ids=["unk-tags", "music-tags", "unknown-words", "brackets"],
)
def test_noise_check_is_fast_on_many_tags(text):
    # The old pattern took seconds on "<unk> " * 11 + "да" and held the server
    started = time.perf_counter()
    is_noise_only(text)
    assert time.perf_counter() - started < 0.5


# Length of a recording


def wav(seconds: float, rate: int = 16000, data_size: int | None = None) -> bytes:
    data = b"\x00\x00" * int(seconds * rate)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    size = len(data) if data_size is None else data_size
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(data))
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"LIST"
        + struct.pack("<I", 3)
        + b"abc\x00"
        + b"data"
        + struct.pack("<I", size)
        + data
    )


def ebml(element: int, content: bytes, unknown_size: bool = False) -> bytes:
    element_id = element.to_bytes((element.bit_length() + 7) // 8, "big")
    if unknown_size:
        return element_id + b"\x01\xff\xff\xff\xff\xff\xff\xff" + content
    return element_id + (0x10000000 | len(content)).to_bytes(4, "big") + content


def webm(cluster_starts_ms: list[int], block_ms: int = 980) -> bytes:
    """WebM as a browser records it: segment and clusters of unknown size."""
    header = ebml(0x1A45DFA3, ebml(0x4282, b"webm"))
    info = ebml(0x1549A966, ebml(0x2AD7B1, (1_000_000).to_bytes(3, "big")))
    tracks = ebml(0x1654AE6B, b"\x00" * 10)
    clusters = b""
    for start in cluster_starts_ms:
        blocks = b""
        for relative in range(0, block_ms + 1, 20):
            blocks += ebml(0xA3, b"\x81" + struct.pack(">h", relative) + b"\x80xx")
        clusters += ebml(
            0x1F43B675,
            ebml(0xE7, start.to_bytes(4, "big")) + blocks,
            unknown_size=True,
        )
    return header + ebml(0x18538067, info + tracks + clusters, unknown_size=True)


def ogg_opus(seconds: float) -> bytes:
    def page(granule: int, payload: bytes) -> bytes:
        return (
            b"OggS\x00\x00"
            + struct.pack("<q", granule)
            + b"\x00" * 12
            + bytes([1, len(payload)])
            + payload
        )

    head = (
        b"OpusHead\x01\x01" + struct.pack("<H", 312) + b"\x80\xbb\x00\x00\x00\x00\x00"
    )
    return page(0, head) + page(312 + int(seconds * 48000), b"audio")


def flac(seconds: float, rate: int = 16000) -> bytes:
    samples = int(seconds * rate)
    packed = (rate << 44) | (0 << 41) | (15 << 36) | samples
    info = b"\x00" * 10 + packed.to_bytes(8, "big") + b"\x00" * 16
    return b"fLaC" + b"\x00\x00\x00\x22" + info


@pytest.mark.parametrize(
    ("content", "seconds"),
    [
        (wav(12.5), 12.5),
        (wav(3, data_size=0xFFFFFFFF), 3.0),
        (webm([0, 1000, 59000]), 59.98),
        (webm([0, 65000]), 65.98),
        (ogg_opus(42), 42.0),
        (flac(30), 30.0),
    ],
    # Short ids: pytest puts the id into the PYTEST_CURRENT_TEST environment
    # variable, and on Windows a variable can't be longer than 32767 characters
    ids=["wav", "wav-streamed", "webm", "webm-long", "ogg-opus", "flac"],
)
def test_audio_seconds(tmp_path, content, seconds):
    path = tmp_path / "recording"
    path.write_bytes(content)

    assert duration.audio_seconds(path) == pytest.approx(seconds, abs=0.01)


@pytest.mark.parametrize(
    "content",
    [
        b"ID3\x03\x00" + b"\x00" * 100,  # MP3: not read, the size limit applies
        b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 32,
        b"\x1a\x45\xdf\xa3\xff",  # WebM cut off
        b"OggS" + b"\x00" * 10,
        b"",
    ],
    ids=["mp3", "wav-without-data", "webm-cut-off", "ogg-without-head", "empty"],
)
def test_audio_seconds_unknown(tmp_path, content):
    path = tmp_path / "recording"
    path.write_bytes(content)

    assert duration.audio_seconds(path) is None
    assert not duration.is_too_long(path)


def test_too_long_recording(tmp_path):
    path = tmp_path / "recording.webm"
    path.write_bytes(webm([0, 30000, 61000, 70000]))

    assert duration.is_too_long(path)


def test_a_minute_is_not_too_long(tmp_path):
    path = tmp_path / "recording.wav"
    path.write_bytes(wav(60))

    assert not duration.is_too_long(path)


# Requests per minute


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_rate_limit_per_user():
    clock = Clock()
    limiter = RateLimiter(limit=3, window=60, clock=clock)

    assert [limiter.check(1) for _ in range(3)] == [None, None, None]
    assert limiter.check(1) == pytest.approx(60)
    # Another user has their own count
    assert limiter.check(2) is None

    clock.now += 30
    assert limiter.check(1) == pytest.approx(30)
    clock.now += 30.5
    # A minute after the first request it no longer counts
    assert limiter.check(1) is None
    assert limiter.check(1) is None
    assert limiter.check(1) is None
    assert limiter.check(1) is not None


def test_refused_requests_do_not_extend_the_wait():
    clock = Clock()
    limiter = RateLimiter(limit=1, window=60, clock=clock)

    assert limiter.check(1) is None
    for _ in range(10):
        clock.now += 1
        limiter.check(1)

    clock.now += 50
    assert limiter.check(1) is None
