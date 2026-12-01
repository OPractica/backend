import pytest

from app.services.preferences.parser import extract_preferences


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Не хочу место у окна"),
        ("ro", "Nu vreau un loc lângă geam"),
        ("en", "I don't want a window seat"),
    ],
)
def test_negative_window_preference(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"]["near_window"] is False


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Не хочу тихое место"),
        ("ro", "Nu vreau un loc liniștit"),
        ("en", "I don't want a quiet place"),
    ],
)
def test_negative_quiet_preference(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"]["quiet"] is False


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Мне не обязательно тихое место"),
        ("ro", "Nu neapărat un loc liniștit"),
        ("en", "Not necessarily a quiet place"),
    ],
)
def test_optional_quiet_preference(language, text):
    result = extract_preferences(text, language)

    assert "quiet" not in result["attributes"]


def test_negative_and_positive_preferences_together():
    result = extract_preferences(
        "I don't want a window seat, but I want a quiet place",
        "en",
    )

    assert result["attributes"]["near_window"] is False
    assert result["attributes"]["quiet"] is True


def test_negation_does_not_cross_sentences():
    result = extract_preferences(
        "I don't want a quiet place. I want a desk near the window",
        "en",
    )

    assert result["attributes"]["quiet"] is False
    assert result["attributes"]["near_window"] is True


def test_positive_preference_still_works():
    result = extract_preferences(
        "Хочу тихое место возле окна",
        "ru",
    )

    assert result["attributes"]["quiet"] is True
    assert result["attributes"]["near_window"] is True


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (
            "ru",
            "Не хочу место у окна, но хочу место с двумя мониторами",
        ),
        (
            "ro",
            "Nu vreau un loc lângă geam, vreau două monitoare",
        ),
        (
            "en",
            "I don't want a window seat, but I want two monitors",
        ),
    ],
)
def test_negative_window_with_positive_monitors(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"]["near_window"] is False
    assert result["attributes"]["monitors_min"] == 2


def test_russian_negation_between_sentences():
    result = extract_preferences(
        "Не хочу тихое место. Хочу стол у самого окна",
        "ru",
    )

    assert result["attributes"]["quiet"] is False
    assert result["attributes"]["near_window"] is True


def test_positive_request_without_negation():
    result = extract_preferences(
        "I want a quiet desk near the window",
        "en",
    )

    assert result["attributes"]["near_window"] is True
    assert result["attributes"]["quiet"] is True


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Не хочу два монитора"),
        ("ro", "Nu vreau două monitoare"),
        ("en", "I don't want two monitors"),
    ],
)
def test_rejected_two_monitors_not_required(language, text):
    result = extract_preferences(text, language)

    assert "monitors_min" not in result["attributes"]


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ru", "Не хочу док-станцию"),
        ("ro", "Nu vreau stație de andocare"),
        ("en", "I don't want a docking station"),
    ],
)
def test_negative_docking_station(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"]["docking_station"] is False


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("ro", "Nu, cred că mai bine ocup un loc la geam fără două monitoare."),
        ("ru", "Место у окна без двух мониторов"),
        ("en", "A window seat without two monitors"),
    ],
)
def test_without_two_monitors_drops_monitor_requirement(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"]["near_window"] is True
    assert "monitors_min" not in result["attributes"]


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (
            "ro",
            (
                "Ocupă-mi, te rog, un loc unde voi avea multe persoane lângă mine "
                "să nu fie liniște."
            ),
        ),
        ("ru", "Место, чтобы не было тихо"),
        ("en", "A desk that is not quiet"),
    ],
)
def test_not_quiet_rejects_quiet_seats(language, text):
    result = extract_preferences(text, language)

    assert result["attributes"]["quiet"] is False
