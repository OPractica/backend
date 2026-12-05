from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.voice import transcribe


@pytest.fixture
def fake_groq(monkeypatch):
    # These tests cover Groq Whisper, the reserve service: without an Azure key
    # it is used directly, whatever the developer's .env holds
    monkeypatch.setattr(transcribe.settings, "azure_speech_key", "")
    monkeypatch.setattr(transcribe.settings, "groq_api_key", "groq-test-key")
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

    constructor.assert_called_once_with(
        api_key=transcribe.settings.groq_api_key, timeout=20.0, max_retries=0
    )
    client.close.assert_called_once()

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


# --- one request with the office vocabulary ---


def test_one_request_with_room_names_in_the_prompt(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.webm"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Rezervă sala Ketchup", language="romanian"
    )

    result = transcribe.transcribe_audio_with_language(audio)

    assert result == transcribe.TranscriptionResult("Rezervă sala Ketchup", "ro")
    client.audio.transcriptions.create.assert_called_once()
    options = client.audio.transcriptions.create.call_args.kwargs
    for room in ("Chili", "Ketchup", "Boiling Room", "Cabină 1", "Cabină 2"):
        assert room in options["prompt"]


def test_model_comes_from_config():
    assert transcribe.WHISPER_MODEL == transcribe.settings.whisper_model


@pytest.mark.parametrize(
    "text", ["Cnoise unknown.", "<noise>", "[music] [silence]", "Unknown."]
)
def test_noise_tags_are_no_speech(tmp_path, fake_groq, text):
    client, _ = fake_groq
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text=text, language="Russian"
    )

    with pytest.raises(ValueError, match="Transcription is empty"):
        transcribe.transcribe_audio_with_language(audio)


def test_speech_with_a_noise_word_is_kept(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="A desk with no noise", language="English"
    )

    result = transcribe.transcribe_audio_with_language(audio)

    assert result.text == "A desk with no noise"


def test_whisper_text_made_up_on_silence_is_dropped(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Un loc la geam. Thank you.",
        language="Romanian",
        segments=[
            {"text": " Un loc la geam.", "no_speech_prob": 0.01, "avg_logprob": -0.2},
            {"text": " Thank you.", "no_speech_prob": 0.9, "avg_logprob": -1.4},
        ],
    )

    result = transcribe.transcribe_audio_with_language(audio)

    assert result.text == "Un loc la geam."


def test_whisper_silence_only_is_no_speech(tmp_path, fake_groq):
    client, _ = fake_groq
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Thank you.",
        language="English",
        segments=[{"text": "Thank you.", "no_speech_prob": 0.95, "avg_logprob": -1.2}],
    )

    with pytest.raises(ValueError, match="Transcription is empty"):
        transcribe.transcribe_audio_with_language(audio)


def test_quiet_but_sure_whisper_text_is_kept(tmp_path, fake_groq):
    # A low voice: a high chance of no speech alone does not drop a sure part
    client, _ = fake_groq
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"fake audio content")
    client.audio.transcriptions.create.return_value = SimpleNamespace(
        text="Da",
        language="Romanian",
        segments=[{"text": "Da", "no_speech_prob": 0.8, "avg_logprob": -0.3}],
    )

    assert transcribe.transcribe_audio_with_language(audio).text == "Da"
