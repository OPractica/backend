"""Match seats against the preferences found by the parser.

The parser and the seats in the database use different names for the same
things, and the database is not changed:

    parser          seat property
    near_window     window
    quiet           quiet
    docking_station dock
    monitors_min    monitors (a minimum)
"""

from typing import Any

# Parser attribute -> seat property with a true/false value
BOOLEAN_PROPERTIES = {
    "near_window": "window",
    "quiet": "quiet",
    "docking_station": "dock",
}
MONITORS_PROPERTY = "monitors"


def seat_requirements(attributes: dict[str, Any]) -> dict[str, bool | int]:
    """Translate parser attributes into seat property requirements.

    {"near_window": True, "quiet": False, "monitors_min": 2}
    -> {"window": True, "quiet": False, "monitors": 2}
    Unknown attributes are ignored.
    """
    requirements: dict[str, bool | int] = {}
    for attribute, seat_property in BOOLEAN_PROPERTIES.items():
        value = attributes.get(attribute)
        if isinstance(value, bool):
            requirements[seat_property] = value

    monitors = attributes.get("monitors_min")
    if isinstance(monitors, int) and not isinstance(monitors, bool) and monitors > 0:
        requirements[MONITORS_PROPERTY] = monitors
    return requirements


def seat_matches(
    seat_properties: dict[str, Any] | None,
    requirements: dict[str, bool | int],
) -> bool:
    """Check whether a seat has every required property.

    A missing true/false property counts as False; "monitors" is a minimum.
    """
    properties = seat_properties or {}
    for seat_property, wanted in requirements.items():
        value = properties.get(seat_property)
        if seat_property == MONITORS_PROPERTY:
            if isinstance(value, bool) or not isinstance(value, int) or value < wanted:
                return False
        elif bool(value) is not wanted:
            return False
    return True
