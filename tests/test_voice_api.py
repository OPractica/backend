import struct
from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.v1 import voice as voice_api
from app.main import app
from app.models.chat import ChatSession
from app.models.database import User
from app.models.voice import VoiceRecord
from app.services.voice import rate_limit, storage, upload
from app.services.voice.errors import (
    SpeechServiceBusy,
    SpeechServiceError,
    SpeechServiceRejected,
)

WAV_DATA = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 32

TRANSCRIPTION_RESULT = {
    "transcription": "I need a quiet seat, not near a window",
    "language": "en",
    "attributes": {
        "quiet": True,
        "near_window": False,
    },
    "needs_clarification": [],
}

VOICE_URL = "/api/v1/voice/transcribe"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def voice_storage_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(upload, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(storage, "STORAGE_DIR", tmp_path)
    return tmp_path


@pytest.fixture
async def authenticated_client(
    client: AsyncClient,
    session: AsyncSession,
) -> AsyncIterator[tuple[AsyncClient, User]]:
    user = User(
        email="voice-test@example.com",
        password_hash="test-password-hash",
        full_name="Voice Test User",
        is_active=True,
    )

    session.add(user)
    await session.flush()

    app.dependency_overrides[get_current_user] = lambda: user

    yield client, user


@pytest.fixture
def mock_transcription(monkeypatch):
    def process(file_path, language, context_language=None):
        assert file_path.is_file()
        assert language == "auto"
        return TRANSCRIPTION_RESULT.copy()

    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        process,
    )


def make_audio(
    filename="recording.wav",
    content=WAV_DATA,
):
    return {
        "file": (
            filename,
            content,
            "audio/wav",
        )
    }


@pytest.mark.anyio
async def test_voice_requires_authentication(
    client,
    voice_storage_dir,
):
    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 401
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_transcription_success(
    authenticated_client,
    session,
    voice_storage_dir,
    mock_transcription,
):
    client, user = authenticated_client

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 201

    data = response.json()

    assert data["transcription"] == TRANSCRIPTION_RESULT["transcription"]
    assert data["language"] == "en"
    assert data["attributes"]["quiet"] is True
    assert data["attributes"]["near_window"] is False
    assert data["needs_clarification"] == []
    assert data["record_id"] > 0
    assert data["expires_at"]

    record = await session.get(
        VoiceRecord,
        data["record_id"],
    )

    assert record is not None
    assert record.user_id == user.id
    assert record.transcription == data["transcription"]
    assert record.language == data["language"]

    stored_files = list(voice_storage_dir.iterdir())

    assert len(stored_files) == 1
    assert stored_files[0].name == record.audio_path
    assert stored_files[0].read_bytes() == WAV_DATA


@pytest.mark.anyio
async def test_voice_supports_explicit_language(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client

    def process(file_path, language, context_language=None):
        assert file_path.is_file()
        assert language == "ro"

        return {
            **TRANSCRIPTION_RESULT,
            "transcription": "Vreau un loc linistit",
            "language": "ro",
        }

    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        process,
    )

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
        data={"language": "ro"},
    )

    assert response.status_code == 201
    assert response.json()["language"] == "ro"


def recording_process(calls: list):
    def process(file_path, language, context_language=None):
        calls.append((language, context_language))
        return TRANSCRIPTION_RESULT.copy()

    return process


@pytest.mark.anyio
async def test_voice_does_not_guess_the_language_from_chat_history(
    authenticated_client,
    session: AsyncSession,
    voice_storage_dir,
    monkeypatch,
):
    # The client sends the language of the site; the chat history is not read
    client, user = authenticated_client
    session.add(
        ChatSession(
            user_id=user.id,
            session_id="s1",
            messages=[
                {"type": "human", "data": {"content": "Bună ziua, am nevoie de o masă"}}
            ],
        )
    )
    await session.flush()
    calls = []
    monkeypatch.setattr(
        voice_api, "process_voice_preferences", recording_process(calls)
    )

    response = await client.post(VOICE_URL, files=make_audio())

    assert response.status_code == 201
    assert calls == [("auto", None)]


@pytest.mark.anyio
async def test_voice_without_language_stays_auto(
    authenticated_client,
    voice_storage_dir,
    mock_transcription,
):
    client, _ = authenticated_client

    response = await client.post(VOICE_URL, files=make_audio())

    assert response.status_code == 201
    assert response.json()["transcription"] == TRANSCRIPTION_RESULT["transcription"]


@pytest.mark.anyio
async def test_voice_language_of_the_site_is_passed_on(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client
    calls = []
    monkeypatch.setattr(
        voice_api, "process_voice_preferences", recording_process(calls)
    )

    response = await client.post(VOICE_URL, files=make_audio(), data={"language": "ro"})

    assert response.status_code == 201
    assert calls == [("ro", None)]


@pytest.mark.anyio
async def test_voice_limits_recordings_per_minute(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client
    calls = []
    monkeypatch.setattr(
        voice_api, "process_voice_preferences", recording_process(calls)
    )
    limit = rate_limit.VOICE_REQUESTS_PER_MINUTE

    for _ in range(limit):
        response = await client.post(VOICE_URL, files=make_audio())
        assert response.status_code == 201

    response = await client.post(VOICE_URL, files=make_audio())

    assert response.status_code == 429
    assert response.json()["code"] == "voice_rate_limited"
    assert 1 <= int(response.headers["Retry-After"]) <= 60
    # The refused recording went neither to the speech service nor to the disk
    assert len(calls) == limit
    assert len(list(voice_storage_dir.iterdir())) == limit


def wav_of(seconds: float, rate: int = 8000) -> bytes:
    """A silent WAV recording, 8-bit mono, of the given length."""
    data = b"\x80" * int(seconds * rate)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate, 1, 8)
    return (
        b"RIFF"
        + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(data))
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(data))
        + data
    )


@pytest.mark.anyio
async def test_voice_rejects_a_recording_longer_than_a_minute(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client
    calls = []
    monkeypatch.setattr(
        voice_api, "process_voice_preferences", recording_process(calls)
    )

    response = await client.post(VOICE_URL, files=make_audio(content=wav_of(70)))

    assert response.status_code == 413
    assert response.json()["code"] == "audio_too_long"
    assert calls == []
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_takes_a_recording_of_a_minute(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client
    calls = []
    monkeypatch.setattr(
        voice_api, "process_voice_preferences", recording_process(calls)
    )

    response = await client.post(VOICE_URL, files=make_audio(content=wav_of(60)))

    assert response.status_code == 201
    assert len(calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("empty.wav", b""),
        ("document.txt", WAV_DATA),
        ("fake.wav", b"this is not audio"),
    ],
)
async def test_voice_rejects_invalid_audio(
    authenticated_client,
    voice_storage_dir,
    filename,
    content,
):
    client, _ = authenticated_client

    response = await client.post(
        VOICE_URL,
        files=make_audio(filename, content),
    )

    assert response.status_code == 415
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_rejects_oversized_audio(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client

    monkeypatch.setattr(upload, "MAX_AUDIO_BYTES", 16)

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 413
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_rejects_unsupported_language(
    authenticated_client,
    voice_storage_dir,
):
    client, _ = authenticated_client

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
        data={"language": "fr"},
    )

    assert response.status_code == 422
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_handles_transcription_error(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client

    def failing_transcription(file_path, language, context_language=None):
        raise ValueError("Transcription is empty")

    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        failing_transcription,
    )

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 422
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_handles_provider_rate_limit(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client

    class FakeRateLimitError(Exception):
        pass

    def failing_transcription(file_path, language, context_language=None):
        raise FakeRateLimitError("Rate limit")

    monkeypatch.setattr(
        voice_api,
        "RateLimitError",
        FakeRateLimitError,
    )
    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        failing_transcription,
    )

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 429
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_handles_storage_error(
    authenticated_client,
    voice_storage_dir,
    mock_transcription,
    monkeypatch,
):
    client, _ = authenticated_client

    async def failing_save(*args, **kwargs):
        raise RuntimeError("Database unavailable")

    monkeypatch.setattr(
        voice_api,
        "save_voice_record",
        failing_save,
    )

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 503
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_invalid_result_is_not_saved(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client

    def invalid_process(file_path, language, context_language=None):
        return {
            **TRANSCRIPTION_RESULT,
            "attributes": "invalid attributes",
        }

    async def unexpected_save(*args, **kwargs):
        pytest.fail("Invalid processing result must not be saved")

    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        invalid_process,
    )
    monkeypatch.setattr(
        voice_api,
        "save_voice_record",
        unexpected_save,
    )

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 500
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_unserializable_result_is_not_saved(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    client, _ = authenticated_client

    def invalid_process(file_path, language, context_language=None):
        return {
            **TRANSCRIPTION_RESULT,
            "attributes": {"unexpected": object()},
        }

    async def unexpected_save(*args, **kwargs):
        pytest.fail("Unserializable data must not be saved")

    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        invalid_process,
    )
    monkeypatch.setattr(
        voice_api,
        "save_voice_record",
        unexpected_save,
    )

    response = await client.post(
        VOICE_URL,
        files=make_audio(),
    )

    assert response.status_code == 500
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_cancellation_keeps_audio_until_worker_finishes(
    authenticated_client,
    voice_storage_dir,
    monkeypatch,
):
    import asyncio
    from threading import Event

    client, _ = authenticated_client
    started = Event()
    release = Event()
    worker_saw_file = []

    def slow_process(file_path, language, context_language=None):
        started.set()

        if not release.wait(timeout=10):
            raise TimeoutError("Test worker was not released")

        worker_saw_file.append(file_path.exists())
        return TRANSCRIPTION_RESULT

    monkeypatch.setattr(
        voice_api,
        "process_voice_preferences",
        slow_process,
    )

    request = asyncio.create_task(client.post(VOICE_URL, files=make_audio()))

    try:
        assert await asyncio.to_thread(started.wait, 3)

        request.cancel()
        await asyncio.sleep(0.1)

        assert len(list(voice_storage_dir.iterdir())) == 1, (
            "Audio was deleted while transcription was still running"
        )
    finally:
        release.set()

        try:
            await asyncio.wait_for(request, timeout=5)
        except asyncio.CancelledError:
            pass

    assert worker_saw_file == [True]
    assert list(voice_storage_dir.iterdir()) == []


@pytest.mark.anyio
async def test_voice_cancellation_after_commit_preserves_audio(
    authenticated_client,
    session,
    voice_storage_dir,
    mock_transcription,
    monkeypatch,
):
    import asyncio

    client, _ = authenticated_client
    committed = asyncio.Event()
    release = asyncio.Event()
    record_ids = []

    original_save = voice_api.save_voice_record

    async def paused_save(*args, **kwargs):
        record = await original_save(*args, **kwargs)
        record_ids.append(record.id)
        committed.set()
        await release.wait()
        return record

    monkeypatch.setattr(
        voice_api,
        "save_voice_record",
        paused_save,
    )

    request = asyncio.create_task(client.post(VOICE_URL, files=make_audio()))

    try:
        await asyncio.wait_for(committed.wait(), timeout=5)

        request.cancel()
        await asyncio.sleep(0.1)

        assert len(list(voice_storage_dir.iterdir())) == 1, (
            "Committed voice record lost its audio file"
        )
    finally:
        release.set()
        try:
            await asyncio.wait_for(request, timeout=5)
        except asyncio.CancelledError:
            pass

    record = await session.get(VoiceRecord, record_ids[0])

    assert record is not None
    assert (voice_storage_dir / record.audio_path).is_file()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (SpeechServiceBusy("429"), 429, "voice_busy"),
        (SpeechServiceRejected("400"), 422, "audio_unprocessable"),
        (SpeechServiceError("down"), 503, "voice_unavailable"),
    ],
)
async def test_transcribe_maps_provider_errors(
    authenticated_client, voice_storage_dir, monkeypatch, error, status_code, code
):
    client, _ = authenticated_client

    def process(file_path, language, context_language=None):
        raise error

    monkeypatch.setattr(voice_api, "process_voice_preferences", process)

    response = await client.post(VOICE_URL, files=make_audio())

    assert response.status_code == status_code
    assert response.json()["code"] == code
    assert list(voice_storage_dir.iterdir()) == []
