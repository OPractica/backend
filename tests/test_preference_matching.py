"""Parser preferences checked against seat properties as they are in the database."""

import pytest

from app.services.preferences.matching import seat_matches, seat_requirements
from app.services.preferences.parser import extract_preferences

# Seat properties as in scripts/dev_reset_db.py
WINDOW_TWO_MONITORS_DOCK = {"window": True, "quiet": False, "monitors": 2, "dock": True}
WINDOW_QUIET_ONE_MONITOR = {"window": True, "quiet": True, "monitors": 1, "dock": False}


def test_parser_names_become_seat_property_names():
    attributes = {
        "near_window": True,
        "quiet": False,
        "docking_station": True,
        "monitors_min": 2,
    }

    assert seat_requirements(attributes) == {
        "window": True,
        "quiet": False,
        "dock": True,
        "monitors": 2,
    }


def test_unknown_and_wrong_values_are_ignored():
    assert seat_requirements({"cozy": True, "monitors_min": True, "quiet": "yes"}) == {}


@pytest.mark.parametrize(
    ("language", "text", "fits"),
    [
        ("ru", "место у окна с двумя мониторами", [True, False]),
        ("ro", "un loc liniștit lângă geam", [False, True]),
        ("en", "no docking station", [False, True]),
        ("ru", "без док-станции, не в тихой зоне", [False, False]),
        ("en", "any seat", [True, True]),
    ],
)
def test_seats_that_fit_a_spoken_request(language, text, fits):
    requirements = seat_requirements(extract_preferences(text, language)["attributes"])

    seats = [WINDOW_TWO_MONITORS_DOCK, WINDOW_QUIET_ONE_MONITOR]
    assert [seat_matches(seat, requirements) for seat in seats] == fits


def test_missing_property_counts_as_absent():
    assert seat_matches({}, {"window": False, "dock": False})
    assert not seat_matches(None, {"window": True})
    assert not seat_matches({"monitors": None}, {"monitors": 1})
