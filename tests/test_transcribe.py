from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.voice import transcribe


@pytest.fixture
def fake_groq(monkeypatch):
    client = MagicMock()
    constructor = MagicMock(return_value=client)

    monkeypatch.setattr(transcribe, "Groq", constructor)

    return client, constructor


@pytest.mark.parametrize(
    ("language", "expected_text"),
    [
        ("ru", "Тихое место у окна"),
        ("ro", "Loc liniștit lângă fereastră"),
        ("en", "Quiet desk near the window"),
    ],
)
def test_transcription_supported_languages(
    tmp_path, fake_groq, language, expected_text
):
    client, constructor = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text=expected_text
    )

    result = transcribe.transcribe_audio(audio, language)

    assert result == expected_text

    constructor.assert_called_once_with(api_key=transcribe.settings.groq_api_key)

    options = client.audio.transcriptions.create.call_args.kwargs

    assert options["model"] == transcribe.WHISPER_MODEL
    assert options["language"] == language
    assert options["response_format"] == "json"


def test_automatic_language_detection(tmp_path, fake_groq):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(text="Hello")

    result = transcribe.transcribe_audio(audio)

    options = client.audio.transcriptions.create.call_args.kwargs

    assert result == "Hello"
    assert "language" not in options


def test_unsupported_language(tmp_path, fake_groq):
    _, constructor = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    with pytest.raises(ValueError, match="Unsupported language"):
        transcribe.transcribe_audio(audio, "fr")

    constructor.assert_not_called()


def test_missing_audio_file(tmp_path, fake_groq):
    _, constructor = fake_groq

    with pytest.raises(FileNotFoundError):
        transcribe.transcribe_audio(tmp_path / "missing.wav")

    constructor.assert_not_called()


def test_empty_audio_file(tmp_path, fake_groq):
    _, constructor = fake_groq

    audio = tmp_path / "empty.wav"
    audio.write_bytes(b"")

    with pytest.raises(ValueError, match="Audio file is empty"):
        transcribe.transcribe_audio(audio)

    constructor.assert_not_called()


def test_transcription_removes_whitespace(tmp_path, fake_groq):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="  Hello world  "
    )

    assert transcribe.transcribe_audio(audio, "en") == "Hello world"


def test_empty_transcription(tmp_path, fake_groq):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(text="   ")

    with pytest.raises(ValueError, match="Transcription is empty"):
        transcribe.transcribe_audio(audio, "en")


def test_groq_api_failure(tmp_path, fake_groq):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.side_effect = RuntimeError(
        "Groq service unavailable"
    )

    with pytest.raises(RuntimeError, match="Groq service unavailable"):
        transcribe.transcribe_audio(audio, "en")


@pytest.mark.parametrize(
    ("detected_language", "expected_language"),
    [
        ("Russian", "ru"),
        ("Romanian", "ro"),
        ("English", "en"),
        ("ro-RO", "ro"),
        ("EN_us", "en"),
    ],
)
def test_auto_language_detection(
    tmp_path, fake_groq, detected_language, expected_language
):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="  Test transcription  ",
        language=detected_language,
    )

    result = transcribe.transcribe_audio_with_language(audio)

    assert result.text == "Test transcription"
    assert result.language == expected_language

    options = client.audio.transcriptions.create.call_args.kwargs

    assert options["response_format"] == "verbose_json"
    assert options["model"] == transcribe.WHISPER_MODEL
    assert "language" not in options
    client.audio.transcriptions.create.assert_called_once()


@pytest.mark.parametrize("language", ["ru", "ro", "en"])
def test_explicit_language_selection(tmp_path, fake_groq, language):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Test transcription"
    )

    result = transcribe.transcribe_audio_with_language(audio, language)

    assert result.text == "Test transcription"
    assert result.language == language

    options = client.audio.transcriptions.create.call_args.kwargs

    assert options["language"] == language
    assert options["response_format"] == "verbose_json"
    client.audio.transcriptions.create.assert_called_once()


def test_auto_language_with_none(tmp_path, fake_groq):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Hello",
        language="English",
    )

    result = transcribe.transcribe_audio_with_language(audio, None)

    assert result.language == "en"
    assert "language" not in client.audio.transcriptions.create.call_args.kwargs


@pytest.mark.parametrize(
    ("detected_language", "expected_error"),
    [
        (None, "Detected language is missing"),
        ("", "Detected language is missing"),
        ("French", "Unsupported detected language"),
        ("fr", "Unsupported detected language"),
    ],
)
def test_invalid_detected_language(
    tmp_path, fake_groq, detected_language, expected_error
):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Bonjour",
        language=detected_language,
    )

    with pytest.raises(ValueError, match=expected_error):
        transcribe.transcribe_audio_with_language(audio)


def test_invalid_requested_language(tmp_path, fake_groq):
    _, constructor = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    with pytest.raises(ValueError, match="Unsupported language"):
        transcribe.transcribe_audio_with_language(audio, "fr")

    constructor.assert_not_called()


def test_empty_verbose_transcription(tmp_path, fake_groq):
    client, _ = fake_groq

    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")

    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="   ",
        language="Russian",
    )

    with pytest.raises(ValueError, match="Transcription is empty"):
        transcribe.transcribe_audio_with_language(audio)


# --- vocabulary prompt and speech quality ---


def segment(no_speech_prob=0.05, avg_logprob=-0.3):
    return {"no_speech_prob": no_speech_prob, "avg_logprob": avg_logprob}


def test_no_context_means_no_prompt(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Hello there", language="english"
    )

    transcribe.transcribe_audio_with_language(audio)

    options = client.audio.transcriptions.create.call_args.kwargs
    assert "prompt" not in options


def test_unsupported_context_language(tmp_path, fake_groq):
    _, constructor = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")

    with pytest.raises(ValueError, match="context"):
        transcribe.transcribe_audio_with_language(audio, context_language="fr")

    constructor.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "Продолжение следует...",
        "Субтитры сделал DimaTorzok",
        "Thanks for watching!",
        "...",
        "Să ne vedem la următoarea mea rețetă.",
        "Nu uitați să vă abonați!",
        "See you in the next video.",
        "До встречи в следующем видео!",
    ],
)
def test_hallucinations_on_noise_are_rejected(tmp_path, fake_groq, text):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text=text, language="russian", segments=[segment()]
    )

    with pytest.raises(ValueError):
        transcribe.transcribe_audio_with_language(audio)


def test_unsure_segments_are_rejected(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="мм да",
        language="russian",
        segments=[segment(no_speech_prob=0.9, avg_logprob=-1.5)],
    )

    with pytest.raises(ValueError, match="confident"):
        transcribe.transcribe_audio_with_language(audio)


def test_one_clear_segment_is_enough(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Забронируй Ketchup на среду",
        language="russian",
        segments=[
            segment(),
            SimpleNamespace(no_speech_prob=0.9, avg_logprob=-1.5),
        ],
    )

    result = transcribe.transcribe_audio_with_language(audio)

    assert result.text == "Забронируй Ketchup на среду"
    assert result.language == "ru"


def test_unsupported_language_without_context_is_rejected(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Буне зиуа", language="ukrainian", segments=[segment()]
    )

    with pytest.raises(ValueError, match="Unsupported detected language"):
        transcribe.transcribe_audio_with_language(audio)


@pytest.mark.parametrize(
    "text",
    [
        "Pe mâine, vreau un loc lângă fereastră",
        "Mulțumesc, rezervă sala Chili",
        "See you tomorrow, book me a seat",
    ],
)
def test_normal_phrases_are_not_hallucinations(tmp_path, fake_groq, text):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text=text, language="romanian", segments=[segment()]
    )

    assert transcribe.transcribe_audio_with_language(audio).text == text
