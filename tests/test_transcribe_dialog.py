"""Speech of a dialog with a known language: forced first, switching only when clearly better."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.voice import transcribe


@pytest.fixture
def client(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(transcribe, "Groq", MagicMock(return_value=client))
    return client


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "sample.webm"
    path.write_bytes(b"fake audio content")
    return path


def answer(text, language, logprob=-0.2, no_speech=0.05):
    return SimpleNamespace(
        text=text,
        language=language,
        segments=[{"no_speech_prob": no_speech, "avg_logprob": logprob}],
    )


def queue(client, *answers):
    client.audio.transcriptions.create.side_effect = list(answers)


def calls(client):
    return [c.kwargs for c in client.audio.transcriptions.create.call_args_list]


def run(audio, context):
    return transcribe.transcribe_audio_with_language(
        audio, "auto", context_language=context
    )


@pytest.mark.parametrize("context", ["ru", "ro", "en"])
def test_dialog_language_is_forced_with_its_prompt(client, audio, context):
    client.audio.transcriptions.create.return_value = answer("Ketchup", context)

    result = run(audio, context)

    [options] = calls(client)
    assert options["language"] == context
    assert options["prompt"] == transcribe.CONTEXT_PROMPTS[context]
    assert options["temperature"] == 0
    assert options["model"] == transcribe.WHISPER_MODEL
    assert result == transcribe.TranscriptionResult("Ketchup", context)


def test_default_model_is_the_accurate_one():
    assert transcribe.WHISPER_MODEL == "whisper-large-v3"


@pytest.mark.parametrize(
    ("language", "phrases"),
    [
        ("ro", ("Am nevoie de", "liniștit", "Nu vreau", "fără", "să nu fie")),
        ("ru", ("Мне нужно", "тихое", "не у окна", "без док-станции")),
        ("en", ("I need", "quiet", "I don't want", "I don't need")),
    ],
)
def test_prompts_have_booking_phrases_and_negations(language, phrases):
    for phrase in phrases:
        assert phrase in transcribe.CONTEXT_PROMPTS[language]


def test_unsure_dialog_language_is_compared_with_detection(client, audio):
    queue(
        client,
        answer("Бук э квайт сит фор тумороу", "ru", logprob=-1.3),
        answer("Book a quite seat for tomorrow", "english", logprob=-0.4),
        answer("Book a quiet seat for tomorrow", "en", logprob=-0.2),
    )

    result = run(audio, "ru")

    assert result == transcribe.TranscriptionResult(
        "Book a quiet seat for tomorrow", "en"
    )
    first, second, third = calls(client)
    assert first["language"] == "ru"
    assert first["prompt"] == transcribe.CONTEXT_PROMPTS["ru"]
    # Detection runs without the Russian prompt: it would pull towards Russian
    assert "language" not in second
    assert "prompt" not in second
    # The detected language is transcribed with its own vocabulary
    assert third["language"] == "en"
    assert third["prompt"] == transcribe.CONTEXT_PROMPTS["en"]


def test_romanian_in_a_russian_dialog_keeps_the_first_word(client, audio):
    # The Russian prompt made Whisper drop "Salut"; the Romanian pass keeps it
    queue(
        client,
        answer("Ам неvoie де о маса", "ru", logprob=-1.2),
        answer("am nevoie de o masă cu un loc liniștit", "romanian", logprob=-0.5),
        answer("Salut, am nevoie de o masă cu un loc liniștit.", "ro", logprob=-0.25),
    )

    assert run(audio, "ru") == transcribe.TranscriptionResult(
        "Salut, am nevoie de o masă cu un loc liniștit.", "ro"
    )


def test_failed_third_pass_uses_the_detection(client, audio):
    queue(
        client,
        answer("Ай нид э дэск", "ru", logprob=-1.4),
        answer("I need a desk by the window", "english", logprob=-0.3),
        SimpleNamespace(text="", language="en", segments=[]),
    )

    assert run(audio, "ru") == transcribe.TranscriptionResult(
        "I need a desk by the window", "en"
    )


def test_detection_must_be_clearly_better_to_switch(client, audio):
    queue(
        client,
        answer("Salut, am nevoie de o masă", "ro", logprob=-0.6),
        answer("Салут, ам невое де о маса", "russian", logprob=-0.55),
        answer("Салют, мне нужен стол", "ru", logprob=-0.5),
    )

    assert run(audio, "ro") == transcribe.TranscriptionResult(
        "Salut, am nevoie de o masă", "ro"
    )


def test_same_detected_language_keeps_the_forced_result(client, audio):
    queue(
        client,
        answer("Vreau un loc liniștit", "ro", logprob=-0.7),
        answer("Vreau un loc linistit", "romanian", logprob=-0.1),
    )

    assert run(audio, "ro").text == "Vreau un loc liniștit"


@pytest.mark.parametrize("detected", ["ukrainian", "bulgarian", "moldavian"])
def test_unsupported_detection_keeps_dialog_language(client, audio, detected):
    queue(
        client,
        answer("Bună ziua, vreau un loc", "ro", logprob=-0.9),
        answer("Буне зиуа", detected, logprob=-0.1),
    )

    assert run(audio, "ro") == transcribe.TranscriptionResult(
        "Bună ziua, vreau un loc", "ro"
    )


def test_empty_forced_pass_falls_back_to_detection(client, audio):
    queue(
        client,
        SimpleNamespace(text="  ", language="ro", segments=[]),
        answer("Book a seat for tomorrow", "english"),
        answer("Book a seat for tomorrow.", "en"),
    )

    assert run(audio, "ro") == transcribe.TranscriptionResult(
        "Book a seat for tomorrow.", "en"
    )


def test_both_passes_empty_is_an_error(client, audio):
    queue(
        client,
        SimpleNamespace(text="", language="ro", segments=[]),
        SimpleNamespace(text=" ", language="romanian", segments=[]),
    )

    with pytest.raises(ValueError):
        run(audio, "ro")


def test_failed_detection_pass_keeps_the_dialog_result(client, audio):
    queue(
        client,
        answer("Vreau un loc liniștit", "ro", logprob=-0.8),
        SimpleNamespace(text="", language="english", segments=[]),
    )

    assert run(audio, "ro") == transcribe.TranscriptionResult(
        "Vreau un loc liniștit", "ro"
    )


def test_short_prompt_phrase_is_normal_speech(client, audio):
    client.audio.transcriptions.create.return_value = answer(
        "Am nevoie de o masă cu un loc liniștit", "ro"
    )

    assert run(audio, "ro").text == "Am nevoie de o masă cu un loc liniștit"


def test_long_prompt_echo_on_silence_is_rejected(client, audio):
    echo = " ".join(transcribe.CONTEXT_PROMPTS["ro"].split()[:16])
    client.audio.transcriptions.create.return_value = answer(echo, "ro")

    with pytest.raises(ValueError, match="prompt"):
        run(audio, "ro")
