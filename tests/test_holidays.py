from datetime import date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.database import MeetingRoom, Seat
from app.services.booking import BookingRuleError, validate_booking_rules
from app.services.holidays import HOLIDAYS, next_working_day, non_working_reason
from app.services.meeting_room import series_starts


@pytest.mark.parametrize("month,day", sorted(HOLIDAYS))
def test_non_working_reason_recognizes_all_fixed_holidays(month: int, day: int):
    # Pick a year (2030) and check either holiday or weekend (weekends take precedence)
    target = date(2030, month, day)
    expected = "weekend" if target.weekday() >= 5 else "holiday"
    assert non_working_reason(target) == expected


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2030, 1, 1), "holiday"),  # Tuesday, New Year
        (date(2030, 3, 8), "holiday"),  # Friday, Women's Day
        (date(2030, 5, 1), "holiday"),  # Wednesday, Labour Day
        (date(2030, 10, 14), "holiday"),  # Monday, Chisinau City Day
        (date(2030, 12, 25), "holiday"),  # Wednesday, Christmas
        (date(2030, 1, 19), "weekend"),  # Saturday
        (date(2030, 1, 20), "weekend"),  # Sunday
        (date(2030, 1, 15), None),  # Tuesday, normal working day
    ],
)
def test_non_working_reason(day: date, expected: str | None):
    assert non_working_reason(day) == expected


def test_next_working_day_normal_and_across_holiday_plus_weekend():
    # Normal weekday -> next day
    assert next_working_day(date(2030, 1, 15)) == date(2030, 1, 16)
    # 2030-03-08 is Friday (holiday), followed by Sat 03-09 and Sun 03-10 -> Monday 03-11
    assert next_working_day(date(2030, 3, 7)) == date(2030, 3, 11)
    # 2030-01-04 is Friday -> Sat 05, Sun 06, Mon 07 (holiday), Tue 08 (holiday) -> Wed 09
    assert next_working_day(date(2030, 1, 4)) == date(2030, 1, 9)


def test_validate_booking_rules_rejects_holiday_and_weekend():
    tz = ZoneInfo(settings.office_timezone)

    with pytest.raises(BookingRuleError) as exc_holiday:
        validate_booking_rules(
            datetime(2030, 12, 25, 10, 0, tzinfo=tz),
            datetime(2030, 12, 25, 12, 0, tzinfo=tz),
        )
    assert exc_holiday.value.code == "office_closed_holiday"

    with pytest.raises(BookingRuleError) as exc_weekend:
        validate_booking_rules(
            datetime(2030, 1, 19, 10, 0, tzinfo=tz),
            datetime(2030, 1, 19, 12, 0, tzinfo=tz),
        )
    assert exc_weekend.value.code == "office_closed_weekend"


def test_daily_meeting_series_skips_public_holidays():
    tz = ZoneInfo(settings.office_timezone)
    starts = series_starts(
        datetime(2030, 12, 24, 10, 0, tzinfo=tz),
        "daily",
        date(2030, 12, 27),
    )
    assert [d.date() for d in starts] == [
        date(2030, 12, 24),
        date(2030, 12, 26),
        date(2030, 12, 27),
    ]


async def _auth_headers(client: AsyncClient) -> dict[str, str]:
    email = f"{uuid4().hex}@example.com"
    password = "secret-password"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Holiday Tester"},
    )
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.anyio
async def test_seat_booking_on_holiday_is_rejected(
    client: AsyncClient, session: AsyncSession
):
    seat = Seat(label="7-H01", floor=7, zone="window", is_active=True)
    session.add(seat)
    await session.flush()

    headers = await _auth_headers(client)
    response = await client.post(
        "/api/v1/bookings",
        headers=headers,
        json={
            "seat_id": seat.id,
            "starts_at": "2030-12-25T09:00:00Z",
            "ends_at": "2030-12-25T11:00:00Z",
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "office_closed_holiday"


@pytest.mark.anyio
async def test_meeting_room_booking_on_holiday_is_rejected(
    client: AsyncClient, session: AsyncSession
):
    room = MeetingRoom(
        id=10399,
        office_id=1,
        email="holiday-room@orange.md",
        alias="Orange {kITchen} - Holiday Test",
        capacity=6,
        equipments="TV",
        is_active=True,
    )
    session.add(room)
    await session.flush()

    headers = await _auth_headers(client)
    response = await client.post(
        "/api/v1/meeting/bookings",
        headers=headers,
        json={
            "room_id": room.id,
            "starts_at": "2030-12-25T09:00:00Z",
            "ends_at": "2030-12-25T10:00:00Z",
            "subject": "Holiday meeting",
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "office_closed_holiday"
