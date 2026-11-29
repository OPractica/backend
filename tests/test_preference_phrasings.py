"""Everyday phrasings of seat wishes, as people say them aloud."""

import pytest

from app.services.preferences.parser import extract_preferences


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        # Quiet: people, focus, "not noisy"
        ("ru", "Хочу место подальше от людей", {"quiet": True}),
        ("ru", "Где-нибудь, где не шумно", {"quiet": True}),
        ("ru", "Чтобы никто не мешал работать", {"quiet": True}),
        ("ru", "Мне нужно сосредоточиться", {"quiet": True}),
        ("ru", "Уединённое место на завтра", {"quiet": True}),
        ("ro", "Un loc retras, vă rog", {"quiet": True}),
        ("ro", "Vreau să mă pot concentra", {"quiet": True}),
        ("ro", "Ceva departe de oameni", {"quiet": True}),
        ("en", "Somewhere away from people", {"quiet": True}),
        ("en", "Not noisy please", {"quiet": True}),
        ("en", "A secluded desk where I can focus", {"quiet": True}),
        # Window: light and view
        ("ru", "Где светло, с видом из окна", {"near_window": True}),
        ("ru", "Хочу естественный свет", {"near_window": True}),
        ("ro", "Cu lumină naturală", {"near_window": True}),
        ("ro", "Un birou cu vedere spre oraș", {"near_window": True}),
        ("en", "Natural light would be great", {"near_window": True}),
        ("en", "Something with a view", {"near_window": True}),
        # Monitors: second / extra / multiple
        ("ru", "Нужен второй монитор", {"monitors_min": 2}),
        ("ru", "Несколько мониторов", {"monitors_min": 2}),
        ("ro", "Am nevoie de al doilea monitor", {"monitors_min": 2}),
        ("ro", "Mai multe monitoare", {"monitors_min": 2}),
        ("en", "I need a second monitor", {"monitors_min": 2}),
        ("en", "Multiple monitors", {"monitors_min": 2}),
        # Dock: connecting a laptop
        ("ru", "Куда подключить ноутбук", {"docking_station": True}),
        ("ro", "Să conectez laptopul", {"docking_station": True}),
        ("en", "I want to plug in my laptop", {"docking_station": True}),
        # Several wishes in one breath
        (
            "en",
            "Somewhere quiet with natural light and a second monitor",
            {"quiet": True, "near_window": True, "monitors_min": 2},
        ),
        (
            "ru",
            "Подальше от людей, где светло, и чтобы подключить ноутбук",
            {"quiet": True, "near_window": True, "docking_station": True},
        ),
    ],
)
def test_everyday_phrasings(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("ru", "Не нужен второй монитор", {}),
        ("ru", "Монитор не нужен", {}),
        (
            "ru",
            "Окно не нужно, а тихое место нужно",
            {"near_window": False, "quiet": True},
        ),
        ("en", "No extra monitor", {}),
        ("en", "I don't need natural light", {"near_window": False}),
        ("ru", "Мне не нужно подключить ноутбук", {"docking_station": False}),
        ("en", "No need to connect my laptop", {"docking_station": False}),
    ],
)
def test_rejections_of_new_phrasings(language, text, expected):
    assert extract_preferences(text, language)["attributes"] == expected
