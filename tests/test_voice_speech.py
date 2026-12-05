"""Speech services: Azure transcription with the Groq reserve, and Azure text to speech.

No test goes to the network: Azure answers come from httpx.MockTransport,
Groq is replaced by a fake client.
"""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.services.voice import azure_stt, transcribe, tts
from app.services.voice.errors import (
    SpeechKeyRejected,
    SpeechServiceBusy,
    SpeechServiceError,
    SpeechServiceRejected,
    SpeechSetupError,
)


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "speech.webm"
    path.write_bytes(b"fake audio content")
    return path


@pytest.fixture
def azure_key(monkeypatch):
    monkeypatch.setattr(settings, "azure_speech_key", "test-key")
    monkeypatch.setattr(settings, "azure_speech_region", "northeurope")
    monkeypatch.setattr(settings, "groq_api_key", "groq-test-key")


@pytest.fixture
def no_azure_key(monkeypatch):
    monkeypatch.setattr(settings, "azure_speech_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "groq-test-key")


def azure_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def azure_answer(text: str, *locales: tuple[str, int]) -> dict:
    return {
        "combinedPhrases": [{"text": text}],
        "phrases": [
            {"text": "...", "locale": locale, "durationMilliseconds": duration}
            for locale, duration in locales
        ],
    }


def request_definition(request: httpx.Request) -> dict:
    """The "definition" field of the multipart request Azure gets."""
    body = request.content.decode("utf-8", errors="replace")
    start = body.index('name="definition"')
    start = body.index("{", start)
    end = body.index("\r\n--", start)
    return json.loads(body[start:end])


# Azure speech to text


def test_azure_request(azure_key, audio):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, json=azure_answer("Vreau un loc lângă fereastră", ("ro-RO", 2400))
        )

    text, locale, confidence = azure_stt.transcribe_with_azure(
        audio, None, azure_client(handler)
    )

    assert text == "Vreau un loc lângă fereastră"
    assert locale == "ro-RO"
    assert confidence is None
    request = requests[0]
    assert request.url.host == "northeurope.api.cognitive.microsoft.com"
    assert request.url.path == "/speechtotext/transcriptions:transcribe"
    assert request.url.params["api-version"] == azure_stt.API_VERSION
    assert request.headers["Ocp-Apim-Subscription-Key"] == "test-key"
    definition = request_definition(request)
    assert definition["locales"] == ["ru-RU", "ro-RO", "en-US"]
    # Room names and seat labels go in the phrase list
    assert "Boiling Room" in definition["phraseList"]["phrases"]
    assert "Cabină 1" in definition["phraseList"]["phrases"]
    assert b'name="audio"' in request.content


def test_azure_set_language_sends_one_locale(azure_key, audio):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=azure_answer("Hello", ("en-US", 500)))

    azure_stt.transcribe_with_azure(audio, "en", azure_client(handler))

    assert request_definition(requests[0])["locales"] == ["en-US"]


def test_main_locale_is_the_longest_speech():
    phrases = [
        {"locale": "en-US", "durationMilliseconds": 400},
        {"locale": "ro-RO", "durationMilliseconds": 900},
        {"locale": "en-US", "durationMilliseconds": 300},
    ]
    assert azure_stt.main_locale(phrases) == "ro-RO"
    assert azure_stt.main_locale([]) is None
    assert azure_stt.main_locale(None) is None


def test_azure_without_key_is_not_configured(no_azure_key, audio):
    with pytest.raises(azure_stt.AzureNotConfigured, match="AZURE_SPEECH_KEY"):
        azure_stt.transcribe_with_azure(audio, None)


@pytest.mark.parametrize(
    ("status_code", "error"),
    [
        (429, SpeechServiceBusy),
        (400, SpeechSetupError),
        (415, SpeechServiceRejected),
        (401, SpeechKeyRejected),
        (403, SpeechKeyRejected),
        (500, SpeechServiceError),
        (503, SpeechServiceError),
    ],
)
def test_azure_http_errors(azure_key, audio, status_code, error):
    client = azure_client(lambda request: httpx.Response(status_code))

    with pytest.raises(error):
        azure_stt.transcribe_with_azure(audio, None, client)


def test_azure_400_is_not_sent_again(azure_key, audio):
    # One recording is one request: a refusal is not retried, so no quota is spent twice
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(400, json={"error": "bad request"})

    with pytest.raises(SpeechSetupError):
        azure_stt.transcribe_with_azure(audio, None, azure_client(handler))

    assert len(requests) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"code": "InvalidRequest", "innerError": {"code": "InvalidAudioFormat"}},
        {"code": "InvalidRequest", "innerError": {"code": "EmptyAudioFile"}},
        {
            "error": {
                "code": "InvalidRequest",
                "innerError": {"code": "NoLanguageIdentified"},
            }
        },
        {"code": "UnsupportedMediaType", "message": "audio"},
    ],
)
def test_azure_400_about_the_audio_is_bad_audio(azure_key, audio, body):
    client = azure_client(lambda request: httpx.Response(400, json=body))

    with pytest.raises(SpeechServiceRejected):
        azure_stt.transcribe_with_azure(audio, None, client)


@pytest.mark.parametrize(
    "body",
    [
        {"code": "InvalidRequest", "innerError": {"code": "InvalidLocale"}},
        {"code": "InvalidArgument", "message": "phraseList is not supported"},
        "not json",
    ],
)
def test_azure_400_about_the_request_is_a_setup_error(azure_key, audio, body):
    def handler(request):
        if isinstance(body, str):
            return httpx.Response(400, text=body)
        return httpx.Response(400, json=body)

    with pytest.raises(SpeechSetupError) as error:
        azure_stt.transcribe_with_azure(audio, None, azure_client(handler))

    # A setup error is not bad audio: the reserve may still try the recording
    assert not isinstance(error.value, SpeechServiceRejected)


def test_azure_setup_error_goes_to_groq_and_is_logged(
    azure_key, monkeypatch, audio, caplog
):
    fake_azure(monkeypatch, error=SpeechSetupError("400 ['InvalidLocale']"))
    groq = fake_groq(monkeypatch, "Hello from Groq", "english")

    result = transcribe.transcribe_audio_with_language(audio, "en")

    assert len(groq) == 1
    assert result.text == "Hello from Groq"
    assert any(
        record.levelname == "ERROR" and "InvalidLocale" in record.getMessage()
        for record in caplog.records
    )


def test_azure_network_error(azure_key, audio):
    def handler(request):
        raise httpx.ConnectError("no network")

    with pytest.raises(SpeechServiceError, match="unreachable"):
        azure_stt.transcribe_with_azure(audio, None, azure_client(handler))


def test_azure_timeout(azure_key, audio):
    def handler(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(SpeechServiceError, match="timed out"):
        azure_stt.transcribe_with_azure(audio, None, azure_client(handler))


def test_azure_error_never_shows_the_key(azure_key, audio):
    def handler(request):
        raise httpx.ConnectError(f"failed with {request.headers}")

    with pytest.raises(SpeechServiceError) as error:
        azure_stt.transcribe_with_azure(audio, None, azure_client(handler))

    assert "test-key" not in str(error.value)


def test_azure_empty_transcription(azure_key, audio):
    client = azure_client(
        lambda request: httpx.Response(200, json={"combinedPhrases": []})
    )

    with pytest.raises(ValueError, match="empty"):
        azure_stt.transcribe_with_azure(audio, None, client)


# Azure first, Groq as the reserve


def fake_azure(monkeypatch, text=None, locale=None, error=None, confidence=0.9):
    calls = []

    def transcribe_with_azure(path, language):
        calls.append(language)
        if error:
            raise error
        return text, locale, confidence

    monkeypatch.setattr(transcribe, "transcribe_with_azure", transcribe_with_azure)
    return calls


def whisper_parts(text: str, sure: bool) -> list[dict]:
    """Whisper's parts of a text (verbose_json): sure, or written with doubt."""
    logprob = -0.2 if sure else -0.9
    return [{"text": text, "no_speech_prob": 0.01, "avg_logprob": logprob}]


def fake_groq(monkeypatch, text="Hello from Groq", language="english", sure=True):
    calls = []

    def create(**options):
        calls.append(options)
        return SimpleNamespace(
            text=text, language=language, segments=whisper_parts(text, sure)
        )

    client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)),
        close=lambda: None,
    )
    monkeypatch.setattr(transcribe, "Groq", lambda **_: client)
    return calls


def test_azure_is_used_first(azure_key, monkeypatch, audio):
    calls = fake_azure(monkeypatch, "Мне нужно место у окна", "ru-RU")
    groq = fake_groq(monkeypatch)

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert calls == [None]
    assert groq == []
    assert result.language == "ru"
    assert result.text == "Мне нужно место у окна"


def test_sure_romanian_azure_text_stays(azure_key, monkeypatch, audio):
    # Live check, language of the site: right Romanian texts came at 0.81-0.96
    calls = fake_azure(monkeypatch, "Salut am nevoie de o masă.", "ro-RO", None, 0.81)
    groq = fake_groq(monkeypatch)

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert calls == ["ro"]
    assert groq == []
    assert result.text == "Salut am nevoie de o masă."
    assert result.language == "ro"


def test_doubtful_romanian_goes_to_whisper_in_romanian(azure_key, monkeypatch, audio):
    # Live check: Azure wrote "un lock la jump" at 0.73, Whisper heard it right
    fake_azure(monkeypatch, "Salut rezervant rog un lock la jump", "ro-RO", None, 0.73)
    groq = fake_groq(monkeypatch, "Salut! Brănează-mi un loc la geam", "Romanian")

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert len(groq) == 1
    assert groq[0]["language"] == "ro"
    assert result.language == "ro"
    # Known misheard words are fixed for every service
    assert result.text == "Salut! Bronează-mi un loc la geam"


def test_doubtful_text_keeps_azure_when_groq_fails(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "Brănează-mi un loc lângă fereastră", "ro-RO", None, 0.5)

    def failing(**_):
        raise ValueError("Transcription is empty")

    client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=failing)),
        close=lambda: None,
    )
    monkeypatch.setattr(transcribe, "Groq", lambda **_: client)

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert result.language == "ro"
    assert result.text == "Bronează-mi un loc lângă fereastră"


def test_romanian_without_groq_key_keeps_azure(azure_key, monkeypatch, audio):
    monkeypatch.setattr(settings, "groq_api_key", "")
    fake_azure(monkeypatch, "Vreau un loc la geam", "ro-RO", None, 0.5)

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert result.text == "Vreau un loc la geam"


def test_doubtful_russian_goes_to_whisper_in_russian(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "Мне нужно мест", "ru-RU", confidence=0.3)
    groq = fake_groq(monkeypatch, "Мне нужно место у окна", "Russian")

    result = transcribe.transcribe_audio_with_language(audio, "ru")

    assert groq[0]["language"] == "ru"
    assert result.text == "Мне нужно место у окна"
    assert result.language == "ru"


def test_auto_whisper_is_not_told_a_language_azure_guessed(
    azure_key, monkeypatch, audio
):
    # Live check: Romanian speech labelled Russian at 0.33; Whisper told "ru"
    # wrote it in Cyrillic. Without a sure language Whisper finds it itself.
    fake_azure(monkeypatch, "Салут, а мне выйду масса", "ru-RU", confidence=0.33)
    groq = fake_groq(monkeypatch, "Salut! Am nevoie de o masă", "Romanian")

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert "language" not in groq[0]
    assert result.language == "ro"


def test_set_language_is_sent_to_azure(azure_key, monkeypatch, audio):
    calls = fake_azure(monkeypatch, "Да, бронируй", "ru-RU")

    result = transcribe.transcribe_audio_with_language(audio, "ru")

    assert calls == ["ru"]
    assert result.language == "ru"


@pytest.mark.parametrize(
    "error",
    [
        SpeechServiceBusy("quota"),
        SpeechKeyRejected("Azure Speech refused the key: 401"),
        SpeechServiceError("Azure Speech answered 503"),
        SpeechServiceError("Azure Speech timed out"),
    ],
)
def test_groq_is_the_reserve_when_azure_fails(azure_key, monkeypatch, audio, error):
    fake_azure(monkeypatch, error=error)
    groq = fake_groq(monkeypatch, "Hello from Groq", "english")

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert len(groq) == 1
    assert result.text == "Hello from Groq"
    assert result.language == "en"


def test_wrong_azure_key_is_logged_as_an_error(azure_key, monkeypatch, audio, caplog):
    # The reserve keeps the voice working, but a broken key must not go unnoticed
    fake_azure(
        monkeypatch, error=SpeechKeyRejected("Azure Speech refused the key: 401")
    )
    fake_groq(monkeypatch, "Hello from Groq", "english")

    transcribe.transcribe_audio_with_language(audio, "auto")

    assert any(
        record.levelname == "ERROR" and "refused the key" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.parametrize(
    "error",
    [SpeechServiceRejected("bad audio"), ValueError("Transcription is empty")],
)
def test_bad_audio_does_not_go_to_groq(azure_key, monkeypatch, audio, error):
    fake_azure(monkeypatch, error=error)
    groq = fake_groq(monkeypatch)

    with pytest.raises(type(error)):
        transcribe.transcribe_audio_with_language(audio, "auto")

    assert groq == []


@pytest.mark.parametrize("suffix", [".mp4", ".m4a"])
def test_format_azure_refuses_goes_to_groq(azure_key, monkeypatch, tmp_path, suffix):
    recording = tmp_path / f"speech{suffix}"
    recording.write_bytes(b"fake audio content")
    fake_azure(monkeypatch, error=SpeechServiceRejected("415"))
    groq = fake_groq(monkeypatch, "Hello from Groq", "english")

    result = transcribe.transcribe_audio_with_language(recording, "auto")

    assert len(groq) == 1
    assert result.text == "Hello from Groq"


def test_azure_failure_without_groq_key(azure_key, monkeypatch, audio):
    monkeypatch.setattr(settings, "groq_api_key", "")
    fake_azure(monkeypatch, error=SpeechServiceBusy("quota"))
    groq = fake_groq(monkeypatch)

    with pytest.raises(SpeechServiceBusy):
        transcribe.transcribe_audio_with_language(audio, "auto")

    assert groq == []


def test_without_azure_key_groq_is_used(no_azure_key, monkeypatch, audio):
    calls = fake_azure(monkeypatch, "never", "en-US")
    groq = fake_groq(monkeypatch, "Мне нужно место", "russian")

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert calls == []
    assert len(groq) == 1
    assert result.language == "ru"


def test_without_any_key_service_is_unavailable(monkeypatch, audio):
    monkeypatch.setattr(settings, "azure_speech_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")

    with pytest.raises(SpeechServiceError, match="AZURE_SPEECH_KEY"):
        transcribe.transcribe_audio_with_language(audio, "auto")


def test_legacy_transcribe_uses_azure(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "Hello", "en-US")

    assert transcribe.transcribe_audio(audio) == "Hello"


# Language of short replies


@pytest.mark.parametrize(
    ("text", "locale", "context", "expected"),
    [
        # "da" or a room name labelled English keeps the dialog language
        ("da", "en-US", "ro", "ro"),
        ("Ketchup", "en-US", "ru", "ru"),
        ("7-A03", "en-US", "ro", "ro"),
        # An office name with Romanian letters does not change the language
        ("Cabină 1", "en-US", "ru", "ru"),
        # Romanian letters outside the names are a sure sign of Romanian
        ("Mulțumesc", "en-US", "ru", "ro"),
        # Cyrillic and longer phrases keep their own language
        ("да", "ru-RU", "en", "ru"),
        ("I need a desk", "en-US", "ru", "en"),
        # Without a dialog language the service decides
        ("da", "en-US", None, "en"),
    ],
)
def test_short_reply_language(
    azure_key, monkeypatch, audio, text, locale, context, expected
):
    fake_azure(monkeypatch, text, locale)

    result = transcribe.transcribe_audio_with_language(
        audio, "auto", context_language=context
    )

    assert result.language == expected


def test_azure_without_locale_uses_text(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "Мне нужно место у окна", None)

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert result.language == "ru"


# Whisper (the reserve) calling Romanian a neighbour language


@pytest.mark.parametrize("detected", ["italian", "spanish", "portuguese"])
def test_romanian_heard_as_neighbour_language(
    no_azure_key, monkeypatch, audio, detected
):
    fake_groq(monkeypatch, "Vreau un loc liniștit lângă fereastră", detected)

    result = transcribe.transcribe_audio_with_language(audio)

    assert result.language == "ro"


def test_russian_heard_as_ukrainian(no_azure_key, monkeypatch, audio):
    fake_groq(monkeypatch, "Мне нужно место у окна на завтра", "ukrainian")

    result = transcribe.transcribe_audio_with_language(audio)

    assert result.language == "ru"


def test_other_unknown_language_is_still_rejected(no_azure_key, monkeypatch, audio):
    fake_groq(monkeypatch, "Je voudrais une place près de la fenêtre", "french")

    with pytest.raises(ValueError, match="Unsupported detected language"):
        transcribe.transcribe_audio_with_language(audio)


# Text to speech


def test_speech_text_removes_markdown():
    answer = (
        "**Готово!** Место [7-A03](/seats/7) забронировано.\n"
        "- завтра с 9 до 13\n"
        "- у окна\n"
    )

    assert tts.speech_text(answer) == (
        "Готово! Место 7-A03 забронировано. завтра с 9 до 13. у окна."
    )


def test_speech_text_does_not_cut_inside_a_date():
    text = "Locul A03 e liber. Rezervarea pe 05.12.2026 de la 9:00 este gata"

    assert tts.speech_text(text, max_chars=40) == "Locul A03 e liber."


def test_speech_text_cuts_long_answer_at_sentence_end(monkeypatch):
    monkeypatch.setattr(settings, "azure_tts_max_chars", 100)
    answer = "Это предложение. " * 50

    spoken = tts.speech_text(answer)

    assert len(spoken) <= 100
    assert spoken.endswith(".")


@pytest.mark.parametrize("text", ["", "  ", "***", "- "])
def test_nothing_to_speak(azure_key, text):
    with pytest.raises(SpeechServiceRejected):
        asyncio.run(tts.synthesize(text, "ru"))


def test_tts_without_key_is_unavailable(no_azure_key):
    with pytest.raises(tts.TtsUnavailable):
        asyncio.run(tts.synthesize("Hello", "en"))


def run_azure_tts(handler, text, voice):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await tts.synthesize_with_azure(text, voice, client)

    return asyncio.run(run())


def test_azure_tts_request(azure_key):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=b"ID3azure")

    audio = run_azure_tts(handler, 'Rezervat <7-A03> & "gata"', "ro-RO-AlinaNeural")

    assert audio == b"ID3azure"
    request = requests[0]
    assert request.url.host == "northeurope.tts.speech.microsoft.com"
    assert request.url.path == "/cognitiveservices/v1"
    assert request.headers["Ocp-Apim-Subscription-Key"] == "test-key"
    assert request.headers["Content-Type"] == "application/ssml+xml"
    assert request.headers["X-Microsoft-OutputFormat"] == tts.AZURE_OUTPUT_FORMAT
    ssml = request.content.decode()
    assert "name='ro-RO-AlinaNeural'" in ssml
    assert "xml:lang='ro-RO'" in ssml
    # The text is escaped, so it can't break the SSML
    assert 'Rezervat &lt;7-A03&gt; &amp; "gata"' in ssml


@pytest.mark.parametrize(
    ("language", "voice_setting"),
    [
        ("ru", "azure_tts_voice_ru"),
        ("ro", "azure_tts_voice_ro"),
        ("en", "azure_tts_voice_en"),
    ],
)
def test_voice_of_each_language(azure_key, monkeypatch, language, voice_setting):
    calls = []

    async def synthesize_with_azure(text, voice):
        calls.append(voice)
        return b"ID3"

    monkeypatch.setattr(tts, "synthesize_with_azure", synthesize_with_azure)

    asyncio.run(tts.synthesize("Gata.", language))

    assert calls == [getattr(settings, voice_setting)]


@pytest.mark.parametrize(
    ("status_code", "error"),
    [(429, SpeechServiceBusy), (401, SpeechServiceError), (500, SpeechServiceError)],
)
def test_azure_tts_errors(azure_key, status_code, error):
    with pytest.raises(error):
        run_azure_tts(
            lambda request: httpx.Response(status_code), "Hi", "en-US-JennyNeural"
        )


def test_azure_tts_timeout(azure_key):
    def handler(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(SpeechServiceError, match="timed out"):
        run_azure_tts(handler, "Hi", "en-US-JennyNeural")


def test_azure_noise_tags_are_no_speech_without_asking_groq(
    azure_key, monkeypatch, audio
):
    # Azure heard only noise ("Cnoise unknown." in the live check): the user is
    # asked to say it again. Whisper is not asked: on noise it writes phrases
    # nobody said ("Продолжение следует...").
    fake_azure(monkeypatch, "Cnoise unknown.", "ru-RU")
    groq = fake_groq(monkeypatch, "Продолжение следует...", "russian")

    with pytest.raises(ValueError, match="Transcription is empty"):
        transcribe.transcribe_audio_with_language(audio, "ru")

    assert groq == []


def test_azure_noise_tags_without_groq_are_no_speech(azure_key, monkeypatch, audio):
    monkeypatch.setattr(settings, "groq_api_key", "")
    fake_azure(monkeypatch, "Cnoise unknown.", "ru-RU")

    with pytest.raises(ValueError, match="Transcription is empty"):
        transcribe.transcribe_audio_with_language(audio, "auto")


def test_azure_confidence_counts_by_speech_length():
    phrases = [
        {"confidence": 0.9, "durationMilliseconds": 3000},
        {"confidence": 0.3, "durationMilliseconds": 1000},
        {"text": "no confidence", "durationMilliseconds": 5000},
    ]

    assert azure_stt.main_confidence(phrases) == pytest.approx(0.75)
    assert azure_stt.main_confidence([]) is None
    assert azure_stt.main_confidence(None) is None


def test_unsure_azure_text_goes_to_groq(azure_key, monkeypatch, audio):
    # Live check: a Romanian request came back at 0.4 as nonsense
    fake_azure(
        monkeypatch,
        "Salo D Brunja Zentro un do claudjampe",
        "ro-RO",
        confidence=0.4,
    )
    groq = fake_groq(monkeypatch, "Salut! Ocupă-mi, te rog, un loc la geam", "romanian")

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert len(groq) == 1
    assert result.text == "Salut! Ocupă-mi, te rog, un loc la geam"
    assert result.language == "ro"


def test_sure_azure_text_stays(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "I need a desk by the window", "en-US", confidence=0.76)
    groq = fake_groq(monkeypatch)

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert groq == []
    assert result.text == "I need a desk by the window"


def test_unsure_whisper_does_not_replace_azure(azure_key, monkeypatch, audio):
    # Whisper is the reserve: its text replaces a doubtful Azure text only
    # when Whisper itself is sure
    fake_azure(monkeypatch, "Vreau un loc la geam", "ro-RO", confidence=0.5)
    groq = fake_groq(monkeypatch, "Subtitrare de Nicolae", "romanian", sure=False)

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert len(groq) == 1
    assert result.text == "Vreau un loc la geam"


def test_whisper_without_parts_does_not_replace_azure(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "Vreau un loc la geam", "ro-RO", confidence=0.5)
    client = SimpleNamespace(
        audio=SimpleNamespace(
            transcriptions=SimpleNamespace(
                create=lambda **_: SimpleNamespace(text="Altceva", language="ro")
            )
        ),
        close=lambda: None,
    )
    monkeypatch.setattr(transcribe, "Groq", lambda **_: client)

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert result.text == "Vreau un loc la geam"


def test_whisper_likely_silence_does_not_replace_azure(azure_key, monkeypatch, audio):
    fake_azure(monkeypatch, "Мне нужно место", "ru-RU", confidence=0.4)
    client = SimpleNamespace(
        audio=SimpleNamespace(
            transcriptions=SimpleNamespace(
                create=lambda **_: SimpleNamespace(
                    text="Субтитры сделал DimaTorzok",
                    language="russian",
                    segments=[
                        {
                            "text": "Субтитры сделал DimaTorzok",
                            "no_speech_prob": 0.7,
                            "avg_logprob": -0.3,
                        }
                    ],
                )
            )
        ),
        close=lambda: None,
    )
    monkeypatch.setattr(transcribe, "Groq", lambda **_: client)

    result = transcribe.transcribe_audio_with_language(audio, "ru")

    assert result.text == "Мне нужно место"


def test_groq_reserve_asks_for_parts_and_has_a_short_timeout(
    azure_key, monkeypatch, audio
):
    fake_azure(monkeypatch, "Мне нужно мест", "ru-RU", confidence=0.3)
    created = []
    closed = []

    def create(**options):
        created.append(options)
        return SimpleNamespace(
            text="Мне нужно место",
            language="russian",
            segments=whisper_parts("Мне нужно место", sure=True),
        )

    def groq(**options):
        created.append(options)
        return SimpleNamespace(
            audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)),
            close=lambda: closed.append(True),
        )

    monkeypatch.setattr(transcribe, "Groq", groq)

    result = transcribe.transcribe_audio_with_language(audio, "ru")

    assert result.text == "Мне нужно место"
    client_options, request_options = created
    assert client_options["timeout"] == 20
    assert client_options["max_retries"] == 0
    assert request_options["response_format"] == "verbose_json"
    assert closed == [True]


def test_unsure_azure_text_without_groq_is_kept(azure_key, monkeypatch, audio):
    monkeypatch.setattr(settings, "groq_api_key", "")
    fake_azure(monkeypatch, "Vreau un loc la geam", "ro-RO", confidence=0.4)

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert result.text == "Vreau un loc la geam"
