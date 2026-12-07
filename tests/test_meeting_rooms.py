from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.database import MeetingRoom, MeetingRoomBooking, User
from app.services.meeting_room import auto_cancel_room_checkin, series_starts

pytestmark = pytest.mark.anyio

STATUS_URL = "/api/v1/meeting/getMeetingRoomsWithStatusByOfficeId"
BUSY_URL = "/api/v1/meeting/getBusyMeetingRoomsByOfficeId"
BOOKINGS_URL = "/api/v1/meeting/bookings"

# 2030-01-15 is a Tuesday, 09:00Z is 11:00 office time
PARAMS = {
    "officeId": 1,
    "fromDate": "2030-01-15T09:00:00Z",
    "toDate": "2030-01-15T09:30:00Z",
}
STARTS_AT = datetime(2030, 1, 15, 9, tzinfo=UTC)
ENDS_AT = datetime(2030, 1, 15, 9, 30, tzinfo=UTC)


async def add_room(
    session: AsyncSession,
    room_id: int,
    alias: str,
    office_id: int = 1,
    is_active: bool = True,
) -> MeetingRoom:
    room = MeetingRoom(
        id=room_id,
        office_id=office_id,
        email=f"{alias.lower()}@orange.md",
        alias=f"Orange {{kITchen}} - {alias}",
        capacity=10,
        equipments="Room, TV, Whiteboard",
        is_active=is_active,
    )
    session.add(room)
    await session.flush()
    return room


async def add_room_booking(
    session: AsyncSession,
    room: MeetingRoom,
    starts_at: datetime = STARTS_AT,
    ends_at: datetime = ENDS_AT,
    status: str = "confirmed",
) -> MeetingRoomBooking:
    user = User(email=f"{uuid4().hex}@example.com", password_hash="x", full_name="U")
    session.add(user)
    await session.flush()
    booking = MeetingRoomBooking(
        room_id=room.id,
        user_id=user.id,
        starts_at=starts_at,
        ends_at=ends_at,
        status=status,
    )
    session.add(booking)
    await session.flush()
    return booking


async def auth_headers(client: AsyncClient) -> dict[str, str]:
    email = f"{uuid4().hex}@example.com"
    password = "secret-password"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Tester"},
    )
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_rooms_with_status_returns_guide_fields(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    await add_room(session, 10302, "Pepper")
    await add_room_booking(session, chili)

    response = await client.get(STATUS_URL, params=PARAMS)

    assert response.status_code == 200
    assert response.json() == [
        {
            "roomId": 10301,
            "roomEmail": "chili@orange.md",
            "roomAlias": "Orange {kITchen} - Chili",
            "roomCapacity": "10",
            "roomEquipments": "Room, TV, Whiteboard",
            "isBusy": True,
        },
        {
            "roomId": 10302,
            "roomEmail": "pepper@orange.md",
            "roomAlias": "Orange {kITchen} - Pepper",
            "roomCapacity": "10",
            "roomEquipments": "Room, TV, Whiteboard",
            "isBusy": False,
        },
    ]


async def test_rooms_with_status_skips_other_offices_and_inactive_rooms(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    await add_room(session, 20301, "Other", office_id=2)
    await add_room(session, 10303, "Closed", is_active=False)

    response = await client.get(STATUS_URL, params=PARAMS)

    assert [room["roomId"] for room in response.json()] == [10301]


async def test_unknown_office_returns_empty_list(client: AsyncClient):
    response = await client.get(STATUS_URL, params={**PARAMS, "officeId": 999})

    assert response.status_code == 200
    assert response.json() == []


async def test_busy_rooms_returns_only_busy_ids(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    await add_room(session, 10302, "Pepper")
    garlic = await add_room(session, 10304, "Garlic")
    await add_room_booking(session, chili)
    await add_room_booking(session, garlic)

    response = await client.get(BUSY_URL, params=PARAMS)

    assert response.status_code == 200
    assert response.json() == [10301, 10304]


@pytest.mark.parametrize(
    ("starts_at", "ends_at", "status"),
    [
        # Ends exactly when the requested range starts
        (datetime(2030, 1, 15, 8, 30, tzinfo=UTC), STARTS_AT, "confirmed"),
        (STARTS_AT, ENDS_AT, "cancelled"),
    ],
)
async def test_adjacent_or_cancelled_booking_does_not_make_room_busy(
    client: AsyncClient,
    session: AsyncSession,
    starts_at: datetime,
    ends_at: datetime,
    status: str,
):
    chili = await add_room(session, 10301, "Chili")
    await add_room_booking(session, chili, starts_at, ends_at, status)

    response = await client.get(BUSY_URL, params=PARAMS)

    assert response.json() == []


@pytest.mark.parametrize("url", [STATUS_URL, BUSY_URL])
async def test_invalid_time_range_returns_422(client: AsyncClient, url: str):
    response = await client.get(
        url,
        params={**PARAMS, "fromDate": PARAMS["toDate"], "toDate": PARAMS["fromDate"]},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_time_range"


async def test_missing_office_id_returns_422(client: AsyncClient):
    params = {key: value for key, value in PARAMS.items() if key != "officeId"}

    response = await client.get(STATUS_URL, params=params)

    assert response.status_code == 422


async def test_book_room_then_it_is_busy_and_cancel_frees_it(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    created = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": 10301,
            "subject": "Sync",
            "starts_at": PARAMS["fromDate"],
            "ends_at": PARAMS["toDate"],
        },
    )
    assert created.status_code == 201
    assert created.json()["status"] == "confirmed"
    assert (await client.get(BUSY_URL, params=PARAMS)).json() == [10301]

    mine = await client.get(f"{BOOKINGS_URL}/me", headers=headers)
    assert [b["id"] for b in mine.json()] == [created.json()["id"]]

    cancelled = await client.patch(
        f"{BOOKINGS_URL}/{created.json()['id']}/cancel", headers=headers
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (await client.get(BUSY_URL, params=PARAMS)).json() == []
    # Cancelled bookings are not listed, as with seat bookings
    assert (await client.get(f"{BOOKINGS_URL}/me", headers=headers)).json() == []


async def test_book_busy_room_returns_409(client: AsyncClient, session: AsyncSession):
    chili = await add_room(session, 10301, "Chili")
    await add_room_booking(session, chili)
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": chili.id,
            "subject": "Sync",
            "starts_at": "2030-01-15T09:15:00Z",
            "ends_at": "2030-01-15T10:00:00Z",
        },
    )

    assert response.status_code == 409
    assert response.json()["code"] == "room_already_booked"


async def test_book_unknown_room_returns_409(client: AsyncClient):
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": 999,
            "subject": "Sync",
            "starts_at": PARAMS["fromDate"],
            "ends_at": PARAMS["toDate"],
        },
    )

    assert response.status_code == 409
    assert response.json()["code"] == "room_not_found"


async def test_book_room_on_weekend_returns_422(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": 10301,
            "subject": "Sync",
            "starts_at": "2030-01-19T09:00:00Z",
            "ends_at": "2030-01-19T09:30:00Z",
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "office_closed_weekend"


async def test_book_room_saves_subject_agenda_and_attendees(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)
    attendee = User(
        email=f"{uuid4().hex}@example.com", password_hash="x", full_name="A"
    )
    session.add(attendee)
    await session.flush()

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": 10301,
            "starts_at": PARAMS["fromDate"],
            "ends_at": PARAMS["toDate"],
            "subject": "Sprint planning",
            "agenda": "1. Demo\n2. Backlog",
            "attendee_ids": [attendee.id, attendee.id],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["subject"] == "Sprint planning"
    assert body["agenda"] == "1. Demo\n2. Backlog"
    assert body["attendees"] == [
        {"id": attendee.id, "email": attendee.email, "full_name": "A"}
    ]
    mine = await client.get(f"{BOOKINGS_URL}/me", headers=headers)
    assert mine.json()[0]["attendees"][0]["id"] == attendee.id


async def test_invited_attendee_sees_the_meeting_in_their_list(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10302, "Ketchup")
    organizer = await auth_headers(client)
    attendee = await auth_headers(client)
    outsider = await auth_headers(client)
    me = await client.get("/api/v1/auth/me", headers=attendee)
    booked = await client.post(
        BOOKINGS_URL,
        headers=organizer,
        json={
            "room_id": 10302,
            "starts_at": PARAMS["fromDate"],
            "ends_at": PARAMS["toDate"],
            "subject": "Demo",
            "attendee_ids": [me.json()["id"]],
        },
    )
    assert booked.status_code == 201

    invited = (await client.get(f"{BOOKINGS_URL}/me", headers=attendee)).json()
    assert [b["id"] for b in invited] == [booked.json()["id"]]
    assert invited[0]["organizer"]["full_name"] == "Tester"
    own = (await client.get(f"{BOOKINGS_URL}/me", headers=organizer)).json()
    assert own[0]["organizer"]["id"] == booked.json()["user_id"]
    assert (await client.get(f"{BOOKINGS_URL}/me", headers=outsider)).json() == []

    # Only the organizer can cancel
    cancel = await client.patch(
        f"{BOOKINGS_URL}/{booked.json()['id']}/cancel", headers=attendee
    )
    assert cancel.status_code == 404


async def test_book_room_with_unknown_attendee_returns_422(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": 10301,
            "starts_at": PARAMS["fromDate"],
            "ends_at": PARAMS["toDate"],
            "subject": "Sync",
            "attendee_ids": [999999],
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "attendee_not_found"


async def test_book_room_without_subject_returns_422(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json={
            "room_id": 10301,
            "starts_at": PARAMS["fromDate"],
            "ends_at": PARAMS["toDate"],
        },
    )

    assert response.status_code == 422


async def test_book_room_requires_auth(client: AsyncClient):
    response = await client.post(BOOKINGS_URL, json={})

    assert response.status_code == 401


async def test_cancel_someone_elses_room_booking_returns_404(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    booking = await add_room_booking(session, chili)
    headers = await auth_headers(client)

    response = await client.patch(
        f"{BOOKINGS_URL}/{booking.id}/cancel", headers=headers
    )

    assert response.status_code == 404
    assert response.json()["code"] == "booking_not_found"


async def auth_user(client: AsyncClient, session: AsyncSession):
    """Register and log in a user, return (user, headers)."""
    email = f"{uuid4().hex}@example.com"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "secret-password", "full_name": "Tester"},
    )
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": "secret-password"}
    )
    user = await session.scalar(select(User).where(User.email == email))
    return user, {"Authorization": f"Bearer {response.json()['access_token']}"}


async def add_own_room_booking(
    session: AsyncSession,
    room: MeetingRoom,
    user: User,
    starts_at: datetime,
    ends_at: datetime,
) -> MeetingRoomBooking:
    booking = MeetingRoomBooking(
        room_id=room.id,
        user_id=user.id,
        starts_at=starts_at,
        ends_at=ends_at,
        # Like the service: the response reads attendees, and an async session
        # cannot load them lazily
        attendees=[],
    )
    session.add(booking)
    await session.flush()
    return booking


def check_in_url(booking_id: int) -> str:
    return f"{BOOKINGS_URL}/{booking_id}/check-in"


async def test_check_in_during_window_confirms_presence(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    user, headers = await auth_user(client, session)
    now = datetime.now(UTC)
    booking = await add_own_room_booking(
        session, chili, user, now - timedelta(minutes=1), now + timedelta(hours=1)
    )

    response = await client.post(check_in_url(booking.id), headers=headers)

    assert response.status_code == 200
    assert response.json()["is_checked_in"] is True
    assert response.json()["status"] == "confirmed"


async def test_check_in_too_early_returns_422(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    user, headers = await auth_user(client, session)
    now = datetime.now(UTC)
    booking = await add_own_room_booking(
        session, chili, user, now + timedelta(minutes=30), now + timedelta(hours=1)
    )

    response = await client.post(check_in_url(booking.id), headers=headers)

    assert response.status_code == 422
    assert response.json()["code"] == "checkin_not_available_yet"


async def test_check_in_after_window_cancels_booking(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    user, headers = await auth_user(client, session)
    now = datetime.now(UTC)
    booking = await add_own_room_booking(
        session, chili, user, now - timedelta(minutes=30), now + timedelta(minutes=30)
    )

    response = await client.post(check_in_url(booking.id), headers=headers)

    assert response.status_code == 409
    assert response.json()["code"] == "checkin_window_expired"
    await session.refresh(booking)
    assert booking.status == "cancelled"


async def test_check_in_twice_returns_409(client: AsyncClient, session: AsyncSession):
    chili = await add_room(session, 10301, "Chili")
    user, headers = await auth_user(client, session)
    now = datetime.now(UTC)
    booking = await add_own_room_booking(
        session, chili, user, now - timedelta(minutes=1), now + timedelta(hours=1)
    )
    await client.post(check_in_url(booking.id), headers=headers)

    response = await client.post(check_in_url(booking.id), headers=headers)

    assert response.status_code == 409
    assert response.json()["code"] == "room_already_checked_in"


async def test_check_in_cancelled_booking_returns_409(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    user, headers = await auth_user(client, session)
    now = datetime.now(UTC)
    booking = await add_own_room_booking(
        session, chili, user, now - timedelta(minutes=1), now + timedelta(hours=1)
    )
    booking.status = "cancelled"
    await session.flush()

    response = await client.post(check_in_url(booking.id), headers=headers)

    assert response.status_code == 409
    assert response.json()["code"] == "booking_already_cancelled"


async def test_check_in_someone_elses_booking_returns_404(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    booking = await add_room_booking(session, chili)
    _, headers = await auth_user(client, session)

    response = await client.post(check_in_url(booking.id), headers=headers)

    assert response.status_code == 404
    assert response.json()["code"] == "booking_not_found"


async def test_check_in_requires_auth(client: AsyncClient):
    response = await client.post(check_in_url(1))

    assert response.status_code == 401


async def test_auto_cancel_frees_room_without_check_in(session: AsyncSession):
    chili = await add_room(session, 10301, "Chili")
    user = User(email=f"{uuid4().hex}@example.com", password_hash="x", full_name="U")
    session.add(user)
    await session.flush()
    now = datetime.now(UTC)
    # Started 30 minutes ago, nobody checked in: cancelled
    forgotten = await add_own_room_booking(
        session, chili, user, now - timedelta(minutes=30), now + timedelta(minutes=30)
    )
    # Started 30 minutes ago, checked in: kept (another room, the times overlap)
    ketchup = await add_room(session, 10302, "Ketchup")
    attended = await add_own_room_booking(
        session, ketchup, user, now - timedelta(minutes=30), now + timedelta(minutes=30)
    )
    attended.is_checked_in = True
    await session.flush()

    expired = await auto_cancel_room_checkin(session)

    assert [b.id for b in expired] == [forgotten.id]
    await session.refresh(forgotten)
    await session.refresh(attended)
    assert forgotten.status == "cancelled"
    assert attended.status == "confirmed"


def series_body(**fields) -> dict:
    return {
        "room_id": 10301,
        "starts_at": PARAMS["fromDate"],
        "ends_at": PARAMS["toDate"],
        "subject": "Weekly sync",
        **fields,
    }


async def test_weekly_series_books_every_week(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json=series_body(recurrence="weekly", repeat_until="2030-01-29"),
    )

    assert response.status_code == 201
    first = response.json()
    assert first["recurrence"] == "weekly"
    assert first["series_id"] is not None
    mine = (await client.get(f"{BOOKINGS_URL}/me", headers=headers)).json()
    assert [b["starts_at"][:10] for b in mine] == [
        "2030-01-15",
        "2030-01-22",
        "2030-01-29",
    ]
    assert {b["series_id"] for b in mine} == {first["series_id"]}


async def test_daily_series_skips_weekends(client: AsyncClient, session: AsyncSession):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    # 2030-01-18 is a Friday
    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json=series_body(
            starts_at="2030-01-18T09:00:00Z",
            ends_at="2030-01-18T09:30:00Z",
            recurrence="daily",
            repeat_until="2030-01-22",
        ),
    )

    assert response.status_code == 201
    mine = (await client.get(f"{BOOKINGS_URL}/me", headers=headers)).json()
    assert [b["starts_at"][:10] for b in mine] == [
        "2030-01-18",
        "2030-01-21",
        "2030-01-22",
    ]


async def test_series_with_a_busy_day_books_nothing(
    client: AsyncClient, session: AsyncSession
):
    chili = await add_room(session, 10301, "Chili")
    await add_room_booking(
        session,
        chili,
        datetime(2030, 1, 22, 9, tzinfo=UTC),
        datetime(2030, 1, 22, 9, 30, tzinfo=UTC),
    )
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json=series_body(recurrence="weekly", repeat_until="2030-01-29"),
    )

    assert response.status_code == 409
    assert response.json()["code"] == "room_already_booked"
    assert "22.01" in response.json()["detail"]
    assert (await client.get(f"{BOOKINGS_URL}/me", headers=headers)).json() == []


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"recurrence": "weekly"}, "repeat_until_required"),
        (
            {"recurrence": "weekly", "repeat_until": "2030-01-14"},
            "invalid_repeat_until",
        ),
        ({"recurrence": "weekly", "repeat_until": "2031-01-15"}, "series_too_long"),
    ],
)
async def test_invalid_series_returns_422(
    client: AsyncClient, session: AsyncSession, fields: dict, code: str
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)

    response = await client.post(
        BOOKINGS_URL, headers=headers, json=series_body(**fields)
    )

    assert response.status_code == 422
    assert response.json()["code"] == code


async def test_cancel_series_cancels_every_meeting(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    headers = await auth_headers(client)
    created = await client.post(
        BOOKINGS_URL,
        headers=headers,
        json=series_body(recurrence="weekly", repeat_until="2030-01-29"),
    )
    series_id = created.json()["series_id"]

    response = await client.patch(
        f"{BOOKINGS_URL}/series/{series_id}/cancel", headers=headers
    )

    assert response.status_code == 200
    assert [b["status"] for b in response.json()] == ["cancelled"] * 3
    assert (await client.get(f"{BOOKINGS_URL}/me", headers=headers)).json() == []


async def test_cancel_someone_elses_series_returns_404(
    client: AsyncClient, session: AsyncSession
):
    await add_room(session, 10301, "Chili")
    owner = await auth_headers(client)
    created = await client.post(
        BOOKINGS_URL,
        headers=owner,
        json=series_body(recurrence="weekly", repeat_until="2030-01-29"),
    )
    stranger = await auth_headers(client)

    response = await client.patch(
        f"{BOOKINGS_URL}/series/{created.json()['series_id']}/cancel",
        headers=stranger,
    )

    assert response.status_code == 404
    assert response.json()["code"] == "series_not_found"


def test_series_keeps_office_time_across_dst():
    # Chisinau moves to summer time on 2030-03-31: 09:00 office time is 07:00Z
    # before it and 06:00Z after it
    starts = series_starts(
        datetime(2030, 3, 26, 7, tzinfo=UTC), "weekly", date(2030, 4, 2)
    )

    assert [start.astimezone(UTC).hour for start in starts] == [7, 6]
