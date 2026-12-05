"""Public holidays and working-day calendar for the Chisinau office."""

from datetime import date, timedelta

# Fixed Moldova public holidays and Chisinau City Day (14.10) as (month, day).
HOLIDAYS: frozenset[tuple[int, int]] = frozenset(
    {
        (1, 1),
        (1, 7),
        (1, 8),
        (3, 8),
        (5, 1),
        (5, 9),
        (6, 1),
        (8, 27),
        (8, 31),
        (10, 14),
        (12, 25),
    }
)


def non_working_reason(day: date) -> str | None:
    """Return 'weekend', 'holiday', or None if the office is open on day."""
    if day.weekday() >= 5:
        return "weekend"
    if (day.month, day.day) in HOLIDAYS:
        return "holiday"
    return None


def next_working_day(day: date) -> date:
    """Return the first working day strictly after day."""
    candidate = day + timedelta(days=1)
    while non_working_reason(candidate) is not None:
        candidate += timedelta(days=1)
    return candidate
