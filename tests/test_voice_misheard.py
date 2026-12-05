"""Romanian words that speech recognition bends, put back. No speech service is called."""

import pytest

from app.services.preferences.parser import extract_preferences
from app.services.voice import transcribe
from app.services.voice.romanian import fix_romanian
from app.services.voice.room_names import fix_room_names
from app.services.voice.transcribe import fix_misheard_words

# What Azure Speech wrote in the live check for
# "Salut, ocupă-mi te rog un loc pentru 21 decembrie cu două monitoare, un loc la geam"
LIVE_ROMANIAN = (
    "Salut o cupinte rog un loc pentru 21 decembrie ă cu dou monitoare, un loc la jam."
)


def test_live_romanian_phrase_is_put_back():
    assert fix_misheard_words(LIVE_ROMANIAN, "ro") == (
        "Salut ocupă-mi te rog un loc pentru 21 decembrie cu două monitoare, "
        "un loc la geam."
    )


def test_preferences_are_found_only_after_the_fix():
    assert extract_preferences(LIVE_ROMANIAN, "ro")["attributes"] == {}

    fixed = extract_preferences(fix_misheard_words(LIVE_ROMANIAN, "ro"), "ro")

    assert fixed["attributes"] == {"near_window": True, "monitors_min": 2}


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        # Booking verbs split or joined
        ("o cupinte rog un loc", "ocupă-mi te rog un loc"),
        ("O cupă-mi te rog un loc.", "Ocupă-mi te rog un loc."),
        ("o cupa mi te rog un loc", "ocupă-mi te rog un loc"),
        ("ocupa mi un loc", "ocupă-mi un loc"),
        ("Ocupami un loc", "Ocupă-mi un loc"),
        ("Rezervăm ei un loc", "Rezervă-mi un loc"),
        ("rezervăm i un loc", "rezervă-mi un loc"),
        ("rezerva mi un loc", "rezervă-mi un loc"),
        ("rezervami un loc", "rezervă-mi un loc"),
        ("Rezervă mi un loc", "Rezervă-mi un loc"),
        ("Brănează-mi un loc", "Bronează-mi un loc"),
        ("Brânează-mi un loc", "Bronează-mi un loc"),
        ("brunează-ne un loc", "bronează-ne un loc"),
        ("bronează mi un loc", "bronează-mi un loc"),
        # Live check: "-mi" heard as "îmi" after a comma
        ("Salut bronează, îmi te rog un loc", "Salut bronează-mi te rog un loc"),
        ("ocupă, îmi te rog un loc", "ocupă-mi te rog un loc"),
        ("Rezervă îmi un loc", "Rezervă-mi un loc"),
        ("rezerva, îmi sala Chili", "rezervă-mi sala Chili"),
        ("terog un loc", "te rog un loc"),
        ("un loc, te-rog", "un loc, te rog"),
        ("unloc la geam", "un loc la geam"),
        # Window
        ("un loc la jam", "un loc la geam"),
        ("un loc la djam", "un loc la geam"),
        ("un loc lângă jeam", "un loc lângă geam"),
        ("un loc la gheam", "un loc la geam"),
        ("un loc la gem", "un loc la geam"),
        ("un loc lângă ghem", "un loc lângă geam"),
        ("un loc langa fereastra", "un loc lângă fereastra"),
        ("un loc lângă fereastă", "un loc lângă fereastră"),
        ("un loc lângă ferestră", "un loc lângă fereastră"),
        # Monitors
        ("cu dou monitoare", "cu două monitoare"),
        ("cu doă monitoare", "cu două monitoare"),
        ("cu doi monitoare", "cu două monitoare"),
        ("cu doua monitoare", "cu două monitoare"),
        ("cu două monitore", "cu două monitoare"),
        ("cu dou ecrane", "cu două ecrane"),
        ("pentru dou ore", "pentru două ore"),
        # Dock and quiet
        ("cu statie de andocare", "cu stație de andocare"),
        ("cu stație de an docare", "cu stație de andocare"),
        ("un loc linistit", "un loc liniștit"),
        ("o zonă fara galagie", "o zonă fără gălăgie"),
        # Dates
        ("pentru maine", "pentru mâine"),
        ("pentru poi mâine", "pentru poimâine"),
        ("pentru poimaine", "pentru poimâine"),
        ("pentru poimâini", "pentru poimâine"),
        # Hesitations and stutter
        ("ă un loc", "un loc"),
        ("Ăă, rezervă-mi un loc", "rezervă-mi un loc"),
        ("un loc ăăm la geam", "un loc la geam"),
        ("un loc îî la geam", "un loc la geam"),
        ("hmm, un loc", "un loc"),
        ("eee un loc", "un loc"),
        ("un un loc la la geam", "un loc la geam"),
    ],
)
def test_romanian_misheard_words(heard, expected):
    assert fix_romanian(heard) == expected


@pytest.mark.parametrize(
    "text",
    [
        # Right Romanian words that look like mistakes
        "Vreau gem de căpșuni.",
        "Un ghem de lână.",
        "Un gem bun.",
        "Rezervăm un loc pentru echipă.",
        "Ocup locul acesta.",
        "Doi colegi vor două locuri.",
        "Am nevoie de un loc lângă fereastra mare.",
        "Rezerva este confirmată.",
        "Ăsta e locul meu.",
        "Îmi trebuie un loc.",
        "Rezervă, îmi trebuie un loc.",
        "Ocupă, îmi place locul.",
        "Îți mulțumesc.",
        "Am o cupă de cafea.",
        "Da da, confirm.",
        "Nu nu, alt loc.",
        "Foarte foarte bine.",
        "Rezervă un loc la geam cu două monitoare.",
        "Ocupă-mi te rog locul A03.",
        "Bronează-mi un loc pentru 10:00.",
        "Locul 7-A03 la ora 9.",
    ],
)
def test_right_romanian_words_stay(text):
    assert fix_romanian(text) == text


@pytest.mark.parametrize("language", ["ru", "en"])
def test_other_languages_are_not_changed(language):
    text = "a jam session, dou monitors, ă"
    assert fix_misheard_words(text, language) == text


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        (
            "Rezervăm ei sa la builin rom mâine de la ora 10:00.",
            "Rezervă-mi sala Boiling Room mâine de la ora 10:00.",
        ),
        (
            "ă o cupinte rog cabină unu pentru maine",
            "ocupă-mi te rog Cabină 1 pentru mâine",
        ),
        ("Ocupami sa la ketchup poi maine", "Ocupă-mi sala Ketchup poimâine"),
    ],
)
def test_room_names_and_romanian_words_together(heard, expected):
    assert fix_room_names(fix_misheard_words(heard, "ro")) == expected


@pytest.mark.parametrize(
    ("heard", "attributes"),
    [
        ("Ocupami un loc la djam", {"near_window": True}),
        ("rezerva mi un loc cu dou monitoare", {"monitors_min": 2}),
        (
            "un loc linistit cu statie de andocare",
            {"quiet": True, "docking_station": True},
        ),
        ("ă un loc langa fereastra", {"near_window": True}),
    ],
)
def test_preferences_from_misheard_romanian(heard, attributes):
    preferences = extract_preferences(fix_misheard_words(heard, "ro"), "ro")
    assert preferences["attributes"] == attributes


def test_transcription_fixes_romanian_speech(monkeypatch, tmp_path):
    audio = tmp_path / "speech.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(
        transcribe,
        "_recognize",
        lambda *args, **kwargs: (LIVE_ROMANIAN, "ro-RO", "azure"),
    )

    result = transcribe.transcribe_audio_with_language(audio, "auto")

    assert result.language == "ro"
    assert result.text.startswith("Salut ocupă-mi te rog un loc")
    assert result.text.endswith("un loc la geam.")


# What Azure Speech wrote in the second live check for
# "Salut, ocupă-mi te rog un loc pentru 21 decembrie, lângă geam de la nouă până la zece"
LIVE_ROMANIAN_TIME = (
    "Salută cu pun te rog un loc pentru 21 decembrie, lângă Geam de la 9-a până la 10."
)


def test_second_live_romanian_phrase_is_put_back():
    assert fix_misheard_words(LIVE_ROMANIAN_TIME, "ro") == (
        "Salut, ocupă-mi te rog un loc pentru 21 decembrie, lângă Geam "
        "de la 9 până la 10."
    )


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("cu pun te rog un loc", "ocupă-mi te rog un loc"),
        ("o cu pun te rog un loc", "ocupă-mi te rog un loc"),
        ("Cupun rog un loc", "Ocupă-mi rog un loc"),
        ("de la ora 9-a până la ora 11", "de la ora 9 până la ora 11"),
        ("până la 10-a", "până la 10"),
        # Not a time: the ordinal stays
        ("etajul 7-a", "etajul 7-a"),
        # "cu" without "te rog" after it is a right word
        ("un loc cu pun", "un loc cu pun"),
    ],
)
def test_second_live_check_fixes(heard, expected):
    assert fix_romanian(heard) == expected


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        # What Whisper wrote for the live check recordings
        ("Salut! Progneaza-mi, te rog, un loc", "Salut! Bronează-mi, te rog, un loc"),
        ("Salut! Ocupăm, te rog, un loc", "Salut! Ocupă-mi te rog, un loc"),
        # Right words stay
        ("Vremea se prognozează caldă", "Vremea se prognozează caldă"),
        ("Ocupăm sala mâine", "Ocupăm sala mâine"),
    ],
)
def test_whisper_live_check_fixes(heard, expected):
    assert fix_romanian(heard) == expected


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("Salut! Brână-mi te rog un loc", "Salut! Bronează-mi te rog un loc"),
        ("brana-mi un loc", "bronează-mi un loc"),
        ("Brână mi te rog un loc", "Bronează-mi te rog un loc"),
        ("brână mi un loc la geam", "bronează-mi un loc la geam"),
        # Without "-mi" it is not the booking word
        ("Brâna e frumoasă", "Brâna e frumoasă"),
    ],
)
def test_brana_mi_is_put_back(heard, expected):
    assert fix_romanian(heard) == expected
