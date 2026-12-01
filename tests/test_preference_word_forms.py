"""Word forms, spelling variants and negations the exact phrase list missed."""

import pytest

from app.services.preferences.parser import extract_preferences, normalize


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ș ş Ț ţ Ă Â Î ё", "s s t t a a i е"),
        ("don’t  want", "don't want"),
        ("nu‑mi trebuie", "nu-mi trebuie"),
    ],
)
def test_normalize_folds_spelling_variants(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        # Russian: other cases, diminutives, plural, words in between
        ("ru", "Хочу место у окошка", {"near_window": True}),
        ("ru", "Место около окон", {"near_window": True}),
        ("ru", "Рядом с большим окном", {"near_window": True}),
        ("ru", "Тихое местечко", {"quiet": True}),
        ("ru", "Где-нибудь в тишине", {"quiet": True}),
        ("ru", "Спокойный стол", {"quiet": True}),
        ("ru", "С двумя большими мониторами", {"monitors_min": 2}),
        ("ru", "Мониторов два", {"monitors_min": 2}),
        ("ru", "С докстанцией", {"docking_station": True}),
        ("ru", "Стол с док-станциями", {"docking_station": True}),
        ("ru", "Без шума, тихое место", {"quiet": True}),
        ("ru", "Без шума тихое место", {"quiet": True}),
        # Romanian: mixed, cedilla and old diacritics, plural, articles
        ("ro", "Vreau un loc lângă fereastra", {"near_window": True}),
        ("ro", "Lângă ferestre", {"near_window": True}),
        ("ro", "La geamuri", {"near_window": True}),
        ("ro", "Lîngă fereastră", {"near_window": True}),
        ("ro", "Un loc liniştit", {"quiet": True}),
        ("ro", "Un loc mai liniștit", {"quiet": True}),
        ("ro", "Undeva în liniște", {"quiet": True}),
        ("ro", "Cu două monitoare mari", {"monitors_min": 2}),
        ("ro", "Cu stația de andocare", {"docking_station": True}),
        ("ro", "Un birou cu dock", {"docking_station": True}),
        # English
        (
            "en",
            "A quieter spot with dual 27 inch monitors",
            {"quiet": True, "monitors_min": 2},
        ),
    ],
)
def test_word_forms_are_recognized(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("ru", "Окно не нужно", {"near_window": False}),
        ("ru", "Без окна", {"near_window": False}),
        ("ru", "Мне не нужно тихое место", {"quiet": False}),
        ("ru", "Тихое место мне не нужно", {"quiet": False}),
        ("ru", "Не нужна док-станция", {"docking_station": False}),
        ("ru", "Не нужны мониторы, хочу у окна", {"near_window": True}),
        ("ro", "Nu-mi trebuie două monitoare", {}),
        ("ro", "Nu îmi trebuie stație de andocare", {"docking_station": False}),
        ("ro", "Nu lîngă fereastră", {"near_window": False}),
        ("ro", "Fără fereastră", {"near_window": False}),
        ("ro", "Geamul nu-mi trebuie", {"near_window": False}),
        ("en", "I'd rather not sit by the window", {"near_window": False}),
        ("en", "Without a docking station", {"docking_station": False}),
        ("en", "No need for a quiet place", {"quiet": False}),
    ],
)
def test_word_form_negations(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("ru", "Мне неважно у окна или нет", {}),
        ("ru", "Тишина не важна", {}),
        ("ro", "Nu contează dacă e lângă geam", {}),
    ],
)
def test_optional_preferences_are_dropped(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        # A negation of one preference does not reject the other one
        ("ru", "Хочу место у окна и не нужно два монитора", {"near_window": True}),
        ("ru", "Не хочу шумное место, хочу тихое место", {"quiet": True}),
        ("ro", "Nu vreau zgomot, dar un loc liniștit", {"quiet": True}),
        (
            "en",
            "I don't need a dock but I want a window seat",
            {"near_window": True, "docking_station": False},
        ),
    ],
)
def test_negation_stays_in_its_part_of_sentence(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Забронируй место на завтра с 9 до 11"),
        ("ru", "У меня встреча в 2 часа"),
        ("ro", "Vreau un loc la ora 9 mâine"),
        ("en", "Book a seat tomorrow at 9"),
    ],
)
def test_no_false_positives_in_plain_requests(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"] == {}
    assert result["needs_clarification"] == []


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Уютное местечко"),
        ("ro", "Un loc mai comod"),
        ("en", "Somewhere cozy"),
    ],
)
def test_ambiguous_word_forms_need_clarification(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"] == {}
    assert result["needs_clarification"] == ["cozy"]
