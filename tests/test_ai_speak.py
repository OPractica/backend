"""POST /ai/speak: an assistant answer read aloud by Azure Speech (mocked)."""

import httpx
import pytest
from httpx import AsyncClient

from app.api.v1 import ai as ai_api
from app.core.config import settings
from app.services.voice import tts
from app.services.voice.errors import (
    SpeechServiceBusy,
    SpeechServiceError,
    SpeechServiceRejected,
)
from tests.test_ai_chat import register_and_login

pytestmark = pytest.mark.anyio

SPEAK_URL = "/api/v1/ai/speak"


@pytest.fixture
def azure(monkeypatch):
    """Azure TTS answers from a mock: the requests it got are returned."""
    monkeypatch.setattr(settings, "azure_speech_key", "test-key")
    monkeypatch.setattr(settings, "azure_speech_region", "northeurope")
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=b"ID3fake-mp3")

    real_synthesize = tts.synthesize_with_azure

    async def synthesize_with_azure(text, voice, client=None):
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as mock_client:
            return await real_synthesize(text, voice, mock_client)

    monkeypatch.setattr(tts, "synthesize_with_azure", synthesize_with_azure)
    return requests


async def test_speak_requires_login(client: AsyncClient, azure):
    response = await client.post(SPEAK_URL, json={"text": "Hello", "language": "en"})

    assert response.status_code in (401, 403)
    assert azure == []


async def test_speak_returns_mp3(client: AsyncClient, azure):
    headers, _ = await register_and_login(client)

    response = await client.post(
        SPEAK_URL,
        json={"text": "**Gata!** Locul <7-A03> & masa", "language": "ro"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["content-language"] == "ro"
    assert response.content == b"ID3fake-mp3"
    ssml = azure[0].content.decode()
    assert f"name='{settings.azure_tts_voice_ro}'" in ssml
    # Markdown is not read aloud, and the text can't break the SSML
    assert "Gata! Locul &lt;7-A03&gt; &amp; masa." in ssml
    assert "**" not in ssml


async def test_speak_reads_long_text_up_to_the_limit(
    client: AsyncClient, azure, monkeypatch
):
    monkeypatch.setattr(settings, "azure_tts_max_chars", 100)
    headers, _ = await register_and_login(client)

    response = await client.post(
        SPEAK_URL,
        json={"text": "Это предложение. " * 50, "language": "ru"},
        headers=headers,
    )

    assert response.status_code == 200
    ssml = azure[0].content.decode()
    spoken = ssml.split(">", 2)[2].split("</voice>")[0]
    assert len(spoken) <= 100
    assert spoken.endswith(".")


@pytest.mark.parametrize(
    "body",
    [
        {"text": "", "language": "ru"},
        {"text": "x" * 5001, "language": "ru"},
        {"text": "Hello", "language": "de"},
        {"text": "Hello"},
    ],
)
async def test_speak_rejects_invalid_body(client: AsyncClient, azure, body):
    headers, _ = await register_and_login(client)

    response = await client.post(SPEAK_URL, json=body, headers=headers)

    assert response.status_code == 422
    assert azure == []


async def test_speak_without_key_is_unavailable(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(settings, "azure_speech_key", "")
    headers, _ = await register_and_login(client)

    response = await client.post(
        SPEAK_URL, json={"text": "Hello", "language": "en"}, headers=headers
    )

    assert response.status_code == 503
    assert response.json()["code"] == "tts_unavailable"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (SpeechServiceRejected("nothing"), 422, "tts_empty"),
        (SpeechServiceBusy("429"), 429, "tts_busy"),
        (tts.TtsUnavailable("no key"), 503, "tts_unavailable"),
        (SpeechServiceError("Azure Speech answered 500"), 503, "tts_unavailable"),
    ],
)
async def test_speak_errors(client: AsyncClient, monkeypatch, error, status_code, code):
    async def synthesize(text, language):
        raise error

    monkeypatch.setattr(ai_api, "synthesize", synthesize)
    headers, _ = await register_and_login(client)

    response = await client.post(
        SPEAK_URL, json={"text": "Hello there", "language": "en"}, headers=headers
    )

    assert response.status_code == status_code
    assert response.json()["code"] == code


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        # Live check: an English answer in a Romanian dialog
        ("Which seat would you like to book for December 21?", "ro", "en"),
        ("Ce loc doriți să rezervați pe 21 decembrie?", "ro", "ro"),
        ("Какое место забронировать?", "ro", "ru"),
        ("Locul 7-A03 este rezervat.", "en", "ro"),
        # Nothing sure in the text: the dialog language stays
        ("7-A03", "ro", "ro"),
        ("Chili, Ketchup", "ru", "ru"),
    ],
)
def test_voice_follows_the_language_of_the_text(text, language, expected):
    assert tts.spoken_language(text, language) == expected
