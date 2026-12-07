import unicodedata
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.database import (
    MeetingRoom,
    MeetingRoomBooking,
    User,
    meeting_room_booking_attendees,
)
from app.services.booking import (
    BookingError,
    BookingRuleError,
    validate_booking_rules,
)
from app.services.holidays import non_working_reason


async def get_rooms_with_status(
    session: AsyncSession, office_id: int, starts_at: datetime, ends_at: datetime
) -> list[tuple[MeetingRoom, bool]]:
    is_busy = exists().where(
        MeetingRoomBooking.room_id == MeetingRoom.id,
        MeetingRoomBooking.status == "confirmed",
        MeetingRoomBooking.starts_at < ends_at,
        MeetingRoomBooking.ends_at > starts_at,
    )
    result = await session.execute(
        select(MeetingRoom, is_busy)
        .where(MeetingRoom.office_id == office_id, MeetingRoom.is_active.is_(True))
        .order_by(MeetingRoom.id)
    )
    return [(room, is_busy) for room, is_busy in result]


def _normalize_name(value: str) -> str:
    """'Cabină 1' и 'cabina 1' это одно и то же: регистр, диакритика и пробелы не важны."""
    decomposed = unicodedata.normalize("NFKD", value.strip().casefold())
    return " ".join(
        "".join(ch for ch in decomposed if not unicodedata.combining(ch)).split()
    )


async def get_room_by_alias(
    session: AsyncSession, alias: str, office_id: int
) -> MeetingRoom:
    """Найти активную переговорную офиса по названию (например «Boiling Room»)."""
    result = await session.scalars(
        select(MeetingRoom).where(
            MeetingRoom.office_id == office_id, MeetingRoom.is_active.is_(True)
        )
    )
    wanted = _normalize_name(alias)
    rooms = [room for room in result if _normalize_name(room.alias) == wanted]
    if not rooms:
        raise BookingError(f"Переговорка {alias} не найдена.", "room_not_found")
    if len(rooms) > 1:
        raise BookingError(
            f"Название {alias} подходит нескольким переговорным.",
            "room_alias_ambiguous",
        )
    return rooms[0]


RECURRENCE_STEPS = {"daily": 1, "weekly": 7, "biweekly": 14}


def series_starts(
    starts_at: datetime, recurrence: str, repeat_until: date | None
) -> list[datetime]:
    """Start times of every meeting in a series, the first one included.

    The meetings keep the office wall-clock time, also across a DST change.
    A daily series skips weekends and public holidays, when the office is closed.
    """
    if recurrence == "none":
        return [starts_at]
    if repeat_until is None:
        raise BookingRuleError(
            "Укажите, до какой даты повторять встречу.", "repeat_until_required"
        )

    office_tz = ZoneInfo(settings.office_timezone)
    first = starts_at.astimezone(office_tz)
    if repeat_until < first.date():
        raise BookingRuleError(
            "Дата окончания повтора раньше первой встречи.", "invalid_repeat_until"
        )
    if repeat_until > first.date() + timedelta(days=settings.meeting_series_max_days):
        raise BookingRuleError(
            f"Встречу можно повторять не дольше {settings.meeting_series_max_days} дней.",
            "series_too_long",
        )

    step = timedelta(days=RECURRENCE_STEPS[recurrence])
    starts = []
    day = first.date()
    while day <= repeat_until:
        if (
            day == first.date()
            or recurrence != "daily"
            or non_working_reason(day) is None
        ):
            starts.append(
                datetime.combine(day, first.timetz().replace(tzinfo=None), office_tz)
            )
        day += step
    return starts


async def create_room_booking(
    session: AsyncSession,
    user_id: int,
    room_id: int,
    starts_at: datetime,
    ends_at: datetime,
    subject: str = "",
    agenda: str | None = None,
    attendee_ids: list[int] | None = None,
    recurrence: str = "none",
    repeat_until: date | None = None,
) -> list[MeetingRoomBooking]:
    """Book a room once or as a series. Returns the bookings, the first one first.

    A series is all or nothing: if one meeting breaks a rule or the room is taken
    for it, nothing is booked.
    """
    duration = ends_at - starts_at
    starts = series_starts(starts_at, recurrence, repeat_until)
    for start in starts:
        validate_booking_rules(start, start + duration)

    room = await session.get(MeetingRoom, room_id)
    if room is None or not room.is_active:
        raise BookingError(
            f"Переговорка {room_id} не найдена или недоступна.", "room_not_found"
        )

    # The organizer is already in the meeting, so they are not an attendee
    wanted_ids = set(attendee_ids or []) - {user_id}
    attendees: list[User] = []
    if wanted_ids:
        result = await session.scalars(
            select(User).where(User.id.in_(wanted_ids), User.is_active.is_(True))
        )
        attendees = list(result)
        if len(attendees) != len(wanted_ids):
            raise BookingRuleError(
                "Некоторые участники не найдены.", "attendee_not_found"
            )

    if len(starts) > 1:
        busy = await _busy_starts(session, room_id, starts, duration)
        if busy:
            office_tz = ZoneInfo(settings.office_timezone)
            days = ", ".join(f"{start.astimezone(office_tz):%d.%m}" for start in busy)
            raise BookingError(
                f"Переговорка {room.alias} уже занята в эти дни: {days}.",
                "room_already_booked",
            )

    series_id = uuid.uuid4() if len(starts) > 1 else None
    bookings = [
        MeetingRoomBooking(
            user_id=user_id,
            room_id=room_id,
            starts_at=start,
            ends_at=start + duration,
            subject=subject,
            agenda=agenda,
            attendees=list(attendees),
            series_id=series_id,
            recurrence=recurrence if series_id else "none",
        )
        for start in starts
    ]
    try:
        # The database constraint rejects an overlapping booking, even a parallel
        # one. The savepoint keeps the session usable after that
        async with session.begin_nested():
            session.add_all(bookings)
    except IntegrityError as err:
        if "excl_meeting_room_bookings_no_overlap" not in str(err.orig):
            raise
        raise BookingError(
            f"Переговорка {room.alias} уже занята на это время.", "room_already_booked"
        ) from None
    return bookings


async def _busy_starts(
    session: AsyncSession, room_id: int, starts: list[datetime], duration: timedelta
) -> list[datetime]:
    """Starts of the series meetings for which the room is already booked."""
    result = await session.scalars(
        select(MeetingRoomBooking).where(
            MeetingRoomBooking.room_id == room_id,
            MeetingRoomBooking.status == "confirmed",
            MeetingRoomBooking.starts_at < starts[-1] + duration,
            MeetingRoomBooking.ends_at > starts[0],
        )
    )
    taken = list(result)
    return [
        start
        for start in starts
        if any(b.starts_at < start + duration and b.ends_at > start for b in taken)
    ]


async def get_cancellable_room_booking(
    session: AsyncSession, user_id: int, booking_id: int
) -> MeetingRoomBooking:
    """The user's active room booking that can be cancelled. Changes nothing."""
    booking = await session.get(MeetingRoomBooking, booking_id)
    # Same answer for someone else's booking and a missing one
    if booking is None or booking.user_id != user_id:
        raise BookingError(f"Бронь {booking_id} не найдена.", "booking_not_found")
    if booking.status != "confirmed":
        raise BookingError(
            f"Бронь {booking_id} уже отменена.", "booking_already_cancelled"
        )
    return booking


async def cancel_room_booking(
    session: AsyncSession, user_id: int, booking_id: int
) -> MeetingRoomBooking:
    booking = await get_cancellable_room_booking(session, user_id, booking_id)
    booking.status = "cancelled"
    await session.flush()
    return booking


async def cancel_room_series(
    session: AsyncSession, user_id: int, series_id: uuid.UUID
) -> list[MeetingRoomBooking]:
    """Cancel the meetings of the user's series that have not ended yet."""
    result = await session.scalars(
        select(MeetingRoomBooking)
        .where(
            MeetingRoomBooking.series_id == series_id,
            MeetingRoomBooking.user_id == user_id,
            MeetingRoomBooking.status == "confirmed",
            MeetingRoomBooking.ends_at > datetime.now(UTC),
        )
        .order_by(MeetingRoomBooking.starts_at)
    )
    bookings = list(result)
    # Same answer for someone else's series, a missing one and a finished one
    if not bookings:
        raise BookingError(f"Серия встреч {series_id} не найдена.", "series_not_found")
    for booking in bookings:
        booking.status = "cancelled"
    await session.flush()
    return bookings


async def check_in_room_booking(
    session: AsyncSession, user_id: int, booking_id: int
) -> MeetingRoomBooking:
    booking = await session.get(MeetingRoomBooking, booking_id)
    if booking is None or booking.user_id != user_id:
        raise BookingError(f"Бронь {booking_id} не найдена.", "booking_not_found")
    if booking.status != "confirmed":
        raise BookingError(
            f"Бронь {booking_id} уже отменена.", "booking_already_cancelled"
        )
    if booking.is_checked_in:
        raise BookingError(
            f"Присутствие на брони {booking_id} уже подтверждено.",
            "room_already_checked_in",
        )

    office_tz = ZoneInfo(settings.office_timezone)
    now = datetime.now(office_tz)
    start = booking.starts_at.astimezone(office_tz)

    # Available 5 minutes before the start, like seat check-in
    if now < start - timedelta(minutes=5):
        raise BookingRuleError(
            "Регистрация на переговорную пока недоступна.", "checkin_not_available_yet"
        )

    # The booking is cancelled if nobody checks in within the window
    deadline = start + timedelta(minutes=settings.checkin_minutes)
    if now > deadline:
        booking.status = "cancelled"
        await session.flush()
        raise BookingError(
            f"Время регистрации истекло ({settings.checkin_minutes} мин.), "
            f"бронь {booking_id} отменена.",
            "checkin_window_expired",
        )

    booking.is_checked_in = True
    await session.flush()
    return booking


async def auto_cancel_room_checkin(session: AsyncSession) -> list[MeetingRoomBooking]:
    """Cancel room bookings that nobody checked in to within the window."""
    office_tz = ZoneInfo(settings.office_timezone)
    cutoff = datetime.now(office_tz) - timedelta(minutes=settings.checkin_minutes)
    result = await session.scalars(
        select(MeetingRoomBooking).where(
            MeetingRoomBooking.status == "confirmed",
            MeetingRoomBooking.is_checked_in.is_(False),
            MeetingRoomBooking.starts_at <= cutoff,
        )
    )
    expired = list(result)
    for booking in expired:
        booking.status = "cancelled"
    if expired:
        await session.flush()
    return expired


async def cleanup_cancelled_room_bookings(
    session: AsyncSession,
    retention_days: int | None = None,
) -> int:
    """Delete cancelled meeting room bookings older than the retention window."""
    days = (
        retention_days
        if retention_days is not None
        else settings.booking_retention_days
    )
    cutoff = datetime.now(UTC) - timedelta(days=days)
    stmt = delete(MeetingRoomBooking).where(
        MeetingRoomBooking.status == "cancelled",
        MeetingRoomBooking.created_at <= cutoff,
    )
    result = await session.execute(stmt)
    await session.flush()
    return result.rowcount


async def list_user_room_bookings(
    session: AsyncSession, user_id: int, include_invited: bool = False
) -> list[MeetingRoomBooking]:
    """Confirmed bookings that have not ended yet, like seat bookings.

    include_invited adds the meetings where the user is an attendee, with their organizer.
    """
    mine = MeetingRoomBooking.user_id == user_id
    if include_invited:
        invited = exists().where(
            meeting_room_booking_attendees.c.booking_id == MeetingRoomBooking.id,
            meeting_room_booking_attendees.c.user_id == user_id,
        )
        mine = or_(mine, invited)
    stmt = (
        select(MeetingRoomBooking)
        .where(
            mine,
            MeetingRoomBooking.status == "confirmed",
            MeetingRoomBooking.ends_at > datetime.now(UTC),
        )
        .order_by(MeetingRoomBooking.starts_at)
    )
    if include_invited:
        stmt = stmt.options(selectinload(MeetingRoomBooking.organizer))
    result = await session.scalars(stmt)
    return list(result)
