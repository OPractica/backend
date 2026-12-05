"""How the preference parser reads whole spoken requests, about ten per language.

True means "wanted", False means "not wanted", a missing key means "any".
When the parser is not sure, it says nothing: the assistant still reads the text.
"""

import pytest

from app.services.preferences.parser import extract_preferences

PHRASES = {
    "ru": [
        ("Место у окна с двумя мониторами", {"near_window": True, "monitors_min": 2}),
        ("тихое место, не у окна", {"quiet": True, "near_window": False}),
        ("Не тихое место", {"quiet": False}),
        ("у окна, но не в тихой зоне", {"near_window": True, "quiet": False}),
        ("Без док-станции", {"docking_station": False}),
        (
            "Окно не нужно, нужна док-станция",
            {"near_window": False, "docking_station": True},
        ),
        ("Не важно, тихо или нет, главное у окна", {"near_window": True}),
        ("Не хочу шумное, а тихое", {"quiet": True}),
        ("Не очень тихое место подойдёт", {}),
        ("Не могу работать у окна", {"near_window": False}),
        ("Не сиди у окна, там дует", {}),
        ("Не могу без окна", {"near_window": True}),
        ("Тихо скажи, где свободно", {}),
        ("Забронируй место на завтра с 9 до 18", {}),
    ],
    "ro": [
        (
            "Un loc liniștit lângă geam cu două monitoare",
            {"quiet": True, "near_window": True, "monitors_min": 2},
        ),
        ("un loc langa fereastra", {"near_window": True}),
        ("Nu vreau la geam", {"near_window": False}),
        ("nu-mi trebuie geam", {"near_window": False}),
        ("Departe de geam", {"near_window": False}),
        ("Fără stație de andocare", {"docking_station": False}),
        ("Nu într-o zonă liniștită", {"quiet": False}),
        ("Un loc liniștit, nu la geam", {"quiet": True, "near_window": False}),
        ("Nu neapărat liniștit, dar la geam", {"near_window": True}),
        ("Rezervă-mi un loc pentru mâine", {}),
        ("Nu stau lângă fereastră", {"near_window": False}),
        ("Nu prea liniștit", {}),
    ],
    "en": [
        ("A window seat with two monitors", {"near_window": True, "monitors_min": 2}),
        ("Quiet please", {"quiet": True}),
        ("Not near the window", {"near_window": False}),
        ("No docking station", {"docking_station": False}),
        ("I don't need a dock", {"docking_station": False}),
        ("A window seat, not quiet", {"near_window": True, "quiet": False}),
        (
            "I don't need a dock but I want a window seat",
            {"near_window": True, "docking_station": False},
        ),
        ("Quiet or not, any seat", {}),
        ("Something quite big near the window", {"near_window": True}),
        ("The window is broken, any seat", {}),
        ("I can't work near windows", {"near_window": False}),
        ("I have no window preference", {}),
        ("Not secluded", {"quiet": False}),
        ("Silent mode on", {}),
    ],
}


@pytest.mark.parametrize(
    ("language", "text", "attributes"),
    [
        (language, text, attributes)
        for language, cases in PHRASES.items()
        for text, attributes in cases
    ],
)
def test_spoken_request(language, text, attributes):
    result = extract_preferences(text, language)

    assert result["attributes"] == attributes
    assert result["needs_clarification"] == []


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Место без двух мониторов"),
        ("ru", "Не нужны два монитора"),
        ("ro", "Fără 2 monitoare"),
        ("ro", "Nu vreau două monitoare"),
        ("en", "Without two monitors"),
        ("en", "No dual monitors"),
    ],
)
def test_two_monitors_refused_are_not_asked_for(language, text):
    # A seat has one or two monitors: a refusal of two leaves the choice to the
    # assistant, and never turns into "two monitors wanted"
    assert "monitors_min" not in extract_preferences(text, language)["attributes"]


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Уютное место у окна"),
        ("ro", "Un loc confortabil"),
        ("en", "A cozy desk"),
    ],
)
def test_cozy_needs_a_question(language, text):
    assert extract_preferences(text, language)["needs_clarification"] == ["cozy"]
