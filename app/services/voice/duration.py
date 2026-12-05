"""How long a recording is, read from the audio file itself.

/voice/transcribe takes recordings up to MAX_AUDIO_SECONDS: every second is
paid for at the speech service. The length is read from the container
without decoding the audio and without new dependencies:
- WAV: the size of the data and the bytes per second in the header;
- Ogg (Opus, Vorbis): the position of the last page;
- FLAC: the number of samples in STREAMINFO;
- WebM (what Chrome, Edge and Firefox record): the time of the last audio
  block. Browsers write no Duration while recording, so the blocks are read.
For other formats (MP3, MP4) or a file it can't read, the length is None:
then only the size limit of upload.py applies.
"""

import struct
from pathlib import Path

# The longest recording that is transcribed. The assistant records up to 60 s;
# a little more is let through for the container's own rounding.
MAX_AUDIO_SECONDS = 60
TOLERANCE_SECONDS = 2

# Bytes from the end of an Ogg file in which the last page is looked for
OGG_TAIL_BYTES = 65536


def audio_seconds(path: str | Path) -> float | None:
    """Length of the recording in seconds, or None when it can't be read."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    try:
        if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
            return _wav_seconds(data)
        if data.startswith(b"OggS"):
            return _ogg_seconds(data)
        if data.startswith(b"fLaC"):
            return _flac_seconds(data)
        if data.startswith(b"\x1a\x45\xdf\xa3"):
            return _webm_seconds(data)
    except (struct.error, IndexError, ValueError):
        return None
    return None


def is_too_long(path: str | Path) -> bool:
    seconds = audio_seconds(path)
    return seconds is not None and seconds > MAX_AUDIO_SECONDS + TOLERANCE_SECONDS


def _wav_seconds(data: bytes) -> float | None:
    position = 12
    byte_rate = None
    while position + 8 <= len(data):
        chunk_id = data[position : position + 4]
        size = struct.unpack_from("<I", data, position + 4)[0]
        body = position + 8
        if chunk_id == b"fmt ":
            byte_rate = struct.unpack_from("<I", data, body + 8)[0]
        elif chunk_id == b"data":
            if not byte_rate:
                return None
            # A recorder that streams may leave the size 0 or 0xFFFFFFFF:
            # then the data goes to the end of the file
            available = len(data) - body
            if size == 0 or size > available:
                size = available
            return size / byte_rate
        # Chunks are padded to an even size
        position = body + size + (size & 1)
    return None


def _ogg_seconds(data: bytes) -> float | None:
    if b"OpusHead" in data[:512]:
        head = data.index(b"OpusHead")
        pre_skip = struct.unpack_from("<H", data, head + 10)[0]
        rate = 48000
    elif b"\x01vorbis" in data[:512]:
        head = data.index(b"\x01vorbis")
        pre_skip = 0
        rate = struct.unpack_from("<I", data, head + 12)[0]
    else:
        return None
    if not rate:
        return None
    tail_start = max(0, len(data) - OGG_TAIL_BYTES)
    last = data.rfind(b"OggS", tail_start)
    if last < 0 or data[last + 4] != 0:
        return None
    granule = struct.unpack_from("<q", data, last + 6)[0]
    if granule < 0:
        return None
    return max(granule - pre_skip, 0) / rate


def _flac_seconds(data: bytes) -> float | None:
    # fLaC, then the STREAMINFO block: a 4-byte header and 34 bytes
    if data[4] & 0x7F != 0:
        return None
    info = data[8:42]
    if len(info) < 34:
        return None
    packed = int.from_bytes(info[10:18], "big")
    rate = packed >> 44
    samples = packed & ((1 << 36) - 1)
    if not rate or not samples:
        return None
    return samples / rate


# EBML (WebM) element ids, with their marker bits
SEGMENT = 0x18538067
INFO = 0x1549A966
TIMECODE_SCALE = 0x2AD7B1
DURATION = 0x4489
CLUSTER = 0x1F43B675
CLUSTER_TIMECODE = 0xE7
BLOCK_GROUP = 0xA0
BLOCK = 0xA1
SIMPLE_BLOCK = 0xA3
# Elements the walk goes into; all others are stepped over by their size
CONTAINERS = {SEGMENT, INFO, CLUSTER, BLOCK_GROUP}
DEFAULT_TIMECODE_SCALE = 1_000_000  # nanoseconds: timecodes in milliseconds


def _vint(data: bytes, position: int, keep_marker: bool) -> tuple[int, int, bool]:
    """An EBML variable-size number: its value, its length, and whether it is
    the "unknown size" value (all bits set)."""
    first = data[position]
    length = 1
    mask = 0x80
    while length <= 8 and not first & mask:
        mask >>= 1
        length += 1
    if length > 8:
        raise ValueError("Invalid EBML number")
    raw = data[position : position + length]
    if len(raw) < length:
        raise IndexError("EBML number cut off")
    value = int.from_bytes(raw, "big")
    if keep_marker:
        return value, length, False
    value &= (1 << (7 * length)) - 1
    unknown = value == (1 << (7 * length)) - 1
    return value, length, unknown


def _webm_seconds(data: bytes) -> float | None:
    """Length of a WebM recording: its Duration, or the time of its last block.

    The elements are read one after another: the walk goes into the segment,
    its clusters and block groups (browsers write their size as unknown
    while recording) and steps over every other element.
    """
    scale = DEFAULT_TIMECODE_SCALE
    duration = None
    cluster_time = None
    last_time = None
    position = 0
    while position < len(data):
        element, id_length, _ = _vint(data, position, keep_marker=True)
        size, size_length, unknown = _vint(data, position + id_length, False)
        body = position + id_length + size_length
        if element in CONTAINERS:
            position = body
            continue
        if unknown:
            break
        content = data[body : body + size]
        if len(content) < size:
            break  # a file cut off: what was read so far counts
        if element == TIMECODE_SCALE:
            scale = int.from_bytes(content, "big") or DEFAULT_TIMECODE_SCALE
        elif element == DURATION and size in (4, 8):
            duration = struct.unpack(">f" if size == 4 else ">d", content)[0]
        elif element == CLUSTER_TIMECODE:
            cluster_time = int.from_bytes(content, "big")
        elif element in (SIMPLE_BLOCK, BLOCK) and cluster_time is not None:
            _, track_length, _ = _vint(content, 0, keep_marker=False)
            relative = struct.unpack_from(">h", content, track_length)[0]
            time = cluster_time + relative
            last_time = time if last_time is None else max(last_time, time)
        position = body + size
    seconds_per_tick = scale / 1_000_000_000
    if duration is not None and duration > 0:
        return duration * seconds_per_tick
    if last_time is None:
        return None
    return last_time * seconds_per_tick
