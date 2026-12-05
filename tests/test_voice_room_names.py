import pytest

from app.services.voice import transcribe
from app.services.voice.room_names import fix_room_names, sound_key


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        # What Azure Speech wrote in the live check
        (
            "Забронируй переговорную кетчерп на завтра с 10 до 12.",
            "Забронируй переговорную Ketchup на завтра с 10 до 12.",
        ),
        (
            "Rezervăm ei sa la builin rom mâine de la ora 10:00.",
            "Rezervăm ei sala Boiling Room mâine de la ora 10:00.",
        ),
        (
            "Rezervă locul de lângă fereastră în cabină unu.",
            "Rezervă locul de lângă fereastră în Cabină 1.",
        ),
        # What Groq Whisper wrote
        (
            "Book the chilly meeting room for six people tomorrow at 10.",
            "Book the Chili meeting room for six people tomorrow at 10.",
        ),
        # Russian spelling of the names
        ("забронируй бойлинг рум на час", "забронируй Boiling Room на час"),
        ("хочу чили на 3 часа, переговорка", "хочу Chili на 3 часа, переговорка"),
        ("забронируй кабину номер два", "забронируй Cabină 2"),
        ("book cabin one for me", "book Cabină 1 for me"),
        ("book the bowling room please", "book the Boiling Room please"),
        # romanian.py puts back "două" before the room names are fixed
        ("Rezervă cabina două mâine", "Rezervă Cabină 2 mâine"),
        ("rezervă cabina doua", "rezervă Cabină 2"),
        # The name alone, as a reply to "which room?"
        ("кетчуп", "Ketchup"),
        ("chili", "Chili"),
    ],
)
def test_misheard_room_names_are_put_back(heard, expected):
    assert fix_room_names(heard) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Rezervă-mi Ketchup mâine și Cabină 2.",
        "Book Boiling Room at ten, and seat 7-A03.",
        "Забронируй Chili на завтра.",
    ],
)
def test_names_already_right_stay_the_same(text):
    assert fix_room_names(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "It is chilly near the window, book a seat far from it.",
        "Book a seat for my child.",
        "Book a seat near the kitchen with boiling water.",
        "Rezervă un loc lângă bucătărie, nu în sala de ședințe.",
        "Мне нужно место у окна в зале, не у кухни.",
        "забронируй место рядом с кабинетом",
        "Book a seat with a monitor near the cabinet.",
        # A near match without any talk of rooms or booking is left alone
        "кетчерп",
        "builin rom",
        # Real words close to a name are not the name
        "I need a booking room for tomorrow",
        "Book the billing room at ten",
        "забронируй букинг рум",
        "Book a seat near the cooling room",
        # A name said as an ordinary word, in speech not about rooms
        "I like chili",
        "Cabina două ore",
    ],
)
def test_ordinary_words_are_not_replaced(text):
    assert fix_room_names(text) == text


def test_transcription_fixes_romanian_cabin_number(monkeypatch, tmp_path):
    audio = tmp_path / "speech.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(
        transcribe,
        "_recognize",
        lambda *args, **kwargs: ("Rezervă cabina doua mâine", "ro-RO", "azure"),
    )

    result = transcribe.transcribe_audio_with_language(audio, "ro")

    assert result.text == "Rezervă Cabină 2 mâine"


def test_sound_key_ignores_alphabet_case_and_diacritics():
    assert sound_key("Кетчуп") == sound_key("ketchup")
    assert sound_key("Бойлинг рум") == sound_key("Boiling Room")
    assert sound_key("Chilli") == sound_key("chili")


def test_transcription_puts_back_room_names(monkeypatch, tmp_path):
    audio = tmp_path / "speech.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(
        transcribe,
        "_recognize",
        lambda *args, **kwargs: (
            "Забронируй переговорную кетчерп на завтра",
            "ru-RU",
            "azure",
        ),
    )

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert result.text == "Забронируй переговорную Ketchup на завтра"
    assert transcribe.transcribe_audio(audio) == result.text
