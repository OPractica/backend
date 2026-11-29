"""Transcripts with recognition mistakes: one wrong, lost, extra or swapped letter."""

import pytest

from app.services.preferences.parser import (
    correct_misheard,
    extract_preferences,
    normalize,
)


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        # Romanian: diacritics lost or mixed, letters dropped
        ("ro", "Am nevoie de o masă cu un loc linistt", {"quiet": True}),
        ("ro", "Salut, un loc Liniști, vă rog", {"quiet": True}),
        ("ro", "Vreau un loc lânga ferastra", {"near_window": True}),
        ("ro", "Vreau două monitore", {"monitors_min": 2}),
        ("ro", "Cu stație de andocre", {"docking_station": True}),
        # Russian
        ("ru", "С двумя монитрами", {"monitors_min": 2}),
        ("ru", "Нужна докстанцыя", {"docking_station": True}),
        # English
        ("en", "Near the windw please", {"near_window": True}),
        ("en", "With two monitros", {"monitors_min": 2}),
        ("en", "A desk with a dockin station", {"docking_station": True}),
    ],
)
def test_misheard_wishes_are_understood(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        # A lost letter in the negation must not turn a refusal into a wish
        ("ro", "Nu vreu loc lânga fereastră", {"near_window": False}),
        ("ro", "Nu vreau loc lânga ferastra", {"near_window": False}),
        ("ro", "Fără stație de andocre", {"docking_station": False}),
        (
            "ro",
            "Să nu fie lânga geam, dar un loc linistt",
            {
                "near_window": False,
                "quiet": True,
            },
        ),
        ("ru", "Не нужн двух мониторв", {}),
        ("ru", "Мониторов два не нужно", {}),
        ("en", "I dont need a dockin station", {"docking_station": False}),
        ("en", "I don't want to sit near the windw", {"near_window": False}),
        ("en", "No extra monitros", {}),
    ],
)
def test_misheard_refusals_stay_refusals(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("en", "quite a big desk"),
        ("en", "I want a white desk"),
        ("ro", "Mâine la ora zece"),
        ("ru", "Завтра в десять утра"),
    ],
)
def test_ordinary_words_are_not_corrected(language, text):
    normalized = normalize(text)
    assert correct_misheard(normalized, language) == normalized
    assert extract_preferences(text, language)["attributes"] == {}


def test_correction_keeps_punctuation_and_other_words():
    text = normalize("Salut, am nevoie de un loc linistt!")
    assert correct_misheard(text, "ro") == "salut, am nevoie de un loc liniste!"
