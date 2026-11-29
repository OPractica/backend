"""Seat wishes as Whisper writes them down from live speech in English and Romanian.

Whisper adds punctuation and capitals, sometimes drops diacritics, and writes
short answers ("Window, please.") and negations in many ways.
"""

import pytest

from app.services.preferences.parser import extract_preferences


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("en", "Hi, I need a desk by the window for tomorrow.", {"near_window": True}),
        (
            "en",
            "Hello, can you book me a quiet spot near the window?",
            {"quiet": True, "near_window": True},
        ),
        ("en", "I'd like a seat next to the window, please.", {"near_window": True}),
        ("en", "I'd like a window seat for Friday.", {"near_window": True}),
        ("en", "Can I get a place with two screens?", {"monitors_min": 2}),
        (
            "en",
            "I need dual monitors and a docking station.",
            {"monitors_min": 2, "docking_station": True},
        ),
        ("en", "Somewhere calm where I can concentrate.", {"quiet": True}),
        ("en", "A silent area, please.", {"quiet": True}),
        ("en", "I need a low-noise place.", {"quiet": True}),
        ("en", "Something peaceful, away from the kitchen.", {"quiet": True}),
        ("en", "I want a docking station for my laptop.", {"docking_station": True}),
        ("en", "A desk with a dock, please.", {"docking_station": True}),
        ("en", "I need a seat with a USB-C dock.", {"docking_station": True}),
        ("en", "Give me a bright spot with lots of daylight.", {"near_window": True}),
        ("en", "I need two displays.", {"monitors_min": 2}),
        ("en", "I need a double monitor setup.", {"monitors_min": 2}),
        ("en", "Book a desk with 2 monitors.", {"monitors_min": 2}),
        (
            "en",
            "I want a seat by the window but it doesn't need to be quiet.",
            {"near_window": True},
        ),
        ("ro", "Salut, am nevoie de o masă cu un loc liniștit.", {"quiet": True}),
        (
            "ro",
            "Bună ziua, aș vrea un loc lângă fereastră pentru mâine.",
            {"near_window": True},
        ),
        ("ro", "Vreau un birou lângă geam.", {"near_window": True}),
        ("ro", "Aș dori un loc la fereastră.", {"near_window": True}),
        (
            "ro",
            "Am nevoie de două monitoare și o stație de andocare.",
            {"monitors_min": 2, "docking_station": True},
        ),
        ("ro", "Un loc unde e liniște, vă rog.", {"quiet": True}),
        ("ro", "Un loc fără zgomot.", {"quiet": True}),
        ("ro", "Vreau un loc calm.", {"quiet": True}),
        ("ro", "Cu doi monitori, vă rog.", {"monitors_min": 2}),
        ("ro", "Vreau un dock pentru laptop.", {"docking_station": True}),
        ("ro", "Cu stație de andocare.", {"docking_station": True}),
        ("ro", "Un loc luminos.", {"near_window": True}),
        (
            "ro",
            "Vreau un loc linistit langa fereastra.",
            {"quiet": True, "near_window": True},
        ),
        ("en", "Something peaceful, please.", {"quiet": True}),
        ("en", "I need a quite place to work.", {"quiet": True}),
        ("en", "I need a desk with dual monitor.", {"monitors_min": 2}),
        (
            "en",
            "I need two monitor and a doc station.",
            {"monitors_min": 2, "docking_station": True},
        ),
        ("en", "Is there a docking station?", {"docking_station": True}),
        ("en", "Window, please.", {"near_window": True}),
        (
            "en",
            "A window desk, quiet if possible.",
            {"near_window": True, "quiet": True},
        ),
        ("en", "I don't want a noisy place.", {"quiet": True}),
        ("ro", "Vreau un loc lîngă geamul din colț.", {"near_window": True}),
        ("ro", "Cu două monitoarele.", {"monitors_min": 2}),
        ("ro", "Am nevoie de stația de andocare.", {"docking_station": True}),
        ("ro", "Nu vreau un loc zgomotos.", {"quiet": True}),
    ],
)
def test_spoken_wishes(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("en", "Not by the window, please.", {"near_window": False}),
        ("en", "I don't want to sit by the window.", {"near_window": False}),
        ("en", "Anywhere except near the window.", {"near_window": False}),
        ("en", "Please avoid the window.", {"near_window": False}),
        ("en", "I'd rather not sit near the window.", {"near_window": False}),
        ("en", "No window seat.", {"near_window": False}),
        ("en", "Away from the window, please.", {"near_window": False}),
        ("en", "I don't need a docking station.", {"docking_station": False}),
        ("en", "I won't need a dock.", {"docking_station": False}),
        ("en", "Without a docking station is fine.", {"docking_station": False}),
        ("en", "No dock needed.", {"docking_station": False}),
        ("en", "One monitor is enough.", {}),
        ("en", "I don't need two monitors.", {}),
        ("en", "It doesn't have to be quiet.", {}),
        ("en", "Quiet doesn't matter.", {}),
        ("en", "The window doesn't matter to me.", {}),
        ("en", "I don't care about the window.", {}),
        (
            "en",
            "A quiet place, but not by the window.",
            {"quiet": True, "near_window": False},
        ),
        (
            "en",
            "I need a quiet desk, not near the window and without a dock.",
            {"quiet": True, "near_window": False, "docking_station": False},
        ),
        (
            "en",
            "Two monitors, no docking station.",
            {"monitors_min": 2, "docking_station": False},
        ),
        (
            "en",
            "I'd prefer a quiet spot, no window please.",
            {"quiet": True, "near_window": False},
        ),
        ("ro", "Nu lângă fereastră, vă rog.", {"near_window": False}),
        ("ro", "Nu vreau să stau lângă fereastră.", {"near_window": False}),
        ("ro", "Departe de fereastră.", {"near_window": False}),
        ("ro", "Fără fereastră.", {"near_window": False}),
        ("ro", "Nu am nevoie de stație de andocare.", {"docking_station": False}),
        ("ro", "Nu-mi trebuie dock.", {"docking_station": False}),
        ("ro", "Un singur monitor e suficient.", {}),
        ("ro", "Nu am nevoie de două monitoare.", {}),
        ("ro", "Nu contează dacă e liniște.", {}),
        ("ro", "Fereastra nu contează.", {}),
        (
            "ro",
            "Un loc liniștit, dar nu lângă fereastră.",
            {"quiet": True, "near_window": False},
        ),
        (
            "ro",
            "Vreau liniște, fără stație de andocare și nu la geam.",
            {"quiet": True, "docking_station": False, "near_window": False},
        ),
        (
            "ro",
            "Două monitoare, fără dock.",
            {"monitors_min": 2, "docking_station": False},
        ),
        ("ro", "Nu-i nevoie să fie liniște.", {}),
        ("ro", "Aș prefera să nu fie lângă fereastră.", {"near_window": False}),
        (
            "ro",
            "Nu vreau langa geam si fara statie de andocare.",
            {"near_window": False, "docking_station": False},
        ),
        ("en", "It's quite far from here.", {}),
        ("en", "Book the Ketchup room for Wednesday at 3 pm.", {}),
        ("en", "Yes, please.", {}),
        ("en", "No.", {}),
        ("en", "I don't know.", {}),
        ("en", "Cancel my booking for tomorrow.", {}),
        ("en", "No, not the window one.", {"near_window": False}),
        (
            "en",
            "Not near windows and not noisy.",
            {"near_window": False, "quiet": True},
        ),
        ("en", "I hate sitting by the window.", {"near_window": False}),
        ("en", "I'd prefer not to be near the window.", {"near_window": False}),
        ("en", "Never by the window.", {"near_window": False}),
        ("en", "Not a window seat, but quiet.", {"near_window": False, "quiet": True}),
        ("en", "Without the second monitor.", {}),
        ("en", "A monitor is enough, I don't need a second one.", {}),
        (
            "en",
            "Quiet please, I don't need the dock.",
            {"quiet": True, "docking_station": False},
        ),
        ("ro", "Rezervați sala Ketchup miercuri la ora 3.", {}),
        ("ro", "Da, vă rog.", {}),
        ("ro", "Nu.", {}),
        ("ro", "Anulează rezervarea de mâine.", {}),
        ("ro", "Urăsc să stau lângă geam.", {"near_window": False}),
        ("ro", "Nicidecum lângă fereastră.", {"near_window": False}),
        ("ro", "Prefer să nu stau la geam.", {"near_window": False}),
        ("ro", "Fereastra nu, dar liniște da.", {"near_window": False, "quiet": True}),
        ("ro", "Nu mă deranjează zgomotul.", {}),
        ("ro", "Un monitor ajunge, nu-mi trebuie al doilea.", {}),
        (
            "ro",
            "Liniștit, vă rog, și fără dock.",
            {"quiet": True, "docking_station": False},
        ),
        ("ro", "Fără al doilea monitor.", {}),
        ("ro", "Nu-mi pasă de fereastră.", {}),
    ],
)
def test_spoken_negations_and_neutral_phrases(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("ru", "Окно, пожалуйста.", {"near_window": True}),
        ("ru", "Ненавижу сидеть у окна", {"near_window": False}),
        ("ru", "Окно нет, тишина да", {"quiet": True, "near_window": False}),
        ("ru", "Не хочу шумное место", {"quiet": True}),
        ("ru", "Мне неважно у окна или нет", {}),
        ("en", "Do you have something by the window or not?", {"near_window": True}),
        ("en", "I'm not sure, maybe by the window.", {"near_window": True}),
        ("en", "Not necessarily a quiet place.", {}),
        ("ro", "Nu știu, poate lângă geam.", {"near_window": True}),
        ("ro", "Nu contează dacă e lângă geam sau nu.", {}),
    ],
)
def test_doubt_and_either_way_are_not_rejections(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected
