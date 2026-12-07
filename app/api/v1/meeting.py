from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Query, status

from app.api.deps import CurrentUser
from app.api.errors import APIError
from app.api.openapi import AUTH_RESPONSES, error_response
from app.api.v1.bookings import _send_booking_mail
from app.api.v1.seats import _with_office_tz
from app.core.db import SessionDep
from app.models.database import MeetingRoom
from app.schemas.schemas import (
    MeetingRoomBookingCreate,
    MeetingRoomBookingResponse,
    MeetingRoomWithStatus,
    MyMeetingRoomBooking,
)
from app.services import meeting_room
from app.services.booking import BookingError, BookingRuleError
from app.services.email_templates import (
    meeting_room_cancelled_html,
    meeting_room_confirmed_html,
)

router = APIRouter(prefix="/meeting", tags=["meeting rooms"])

# Parameter names follow the meeting room API guide
OfficeId = Annotated[int, Query(alias="officeId")]
FromDate = Annotated[datetime, Query(alias="fromDate")]
ToDate = Annotated[datetime, Query(alias="toDate")]

INVALID_RANGE = {
    422: error_response(
        "`fromDate` is not earlier than `toDate`, or a parameter is invalid",
        "fromDate must be earlier than toDate",
        "invalid_time_range",
    )
}


async def _rooms(session, office_id: int, from_date: datetime, to_date: datetime):
    starts_at, ends_at = _with_office_tz(from_date), _with_office_tz(to_date)
    if starts_at >= ends_at:
        raise APIError(
            422, "fromDate must be earlier than toDate", "invalid_time_range"
        )
    return await meeting_room.get_rooms_with_status(
        session, office_id, starts_at, ends_at
    )


@router.get(
    "/getMeetingRoomsWithStatusByOfficeId",
    response_model=list[MeetingRoomWithStatus],
    summary="Meeting rooms of an office with their status",
    description="An unknown office returns []. A time without a zone is office time.",
    responses=INVALID_RANGE,
)
async def read_rooms_with_status(
    session: SessionDep, office_id: OfficeId, from_date: FromDate, to_date: ToDate
):
    return [
        MeetingRoomWithStatus(
            room_id=room.id,
            room_email=room.email,
            room_alias=room.alias,
            room_capacity=str(room.capacity),
            room_equipments=room.equipments,
            is_busy=is_busy,
        )
        for room, is_busy in await _rooms(session, office_id, from_date, to_date)
    ]


@router.get(
    "/getBusyMeetingRoomsByOfficeId",
    response_model=list[int],
    summary="Ids of busy meeting rooms of an office",
    description="[] means every room is free.",
    responses=INVALID_RANGE,
)
async def read_busy_rooms(
    session: SessionDep, office_id: OfficeId, from_date: FromDate, to_date: ToDate
):
    rooms = await _rooms(session, office_id, from_date, to_date)
    return [room.id for room, is_busy in rooms if is_busy]


@router.post(
    "/bookings",
    response_model=MeetingRoomBookingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Book a meeting room",
    description=(
        "The same office-hours rules as for seat bookings apply. `attendee_ids` are "
        "ids of users who get the confirmation and cancellation emails too.\n\n"
        "With `recurrence` (`daily` on weekdays, `weekly`, `biweekly`) and "
        "`repeat_until` the meeting is booked for every day of the series. A series "
        "is all or nothing: if the room is taken on one of the days, nothing is "
        "booked. The answer is the first meeting, the others share its `series_id`."
    ),
    responses={
        422: error_response(
            "An attendee does not exist or the booking breaks the office-hours rules",
            "Некоторые участники не найдены.",
            "attendee_not_found",
        ),
        409: error_response(
            "The room does not exist or is already booked for this time",
            "Переговорка Orange {kITchen} - Chili уже занята на это время.",
            "room_already_booked",
        ),
        **AUTH_RESPONSES,
    },
)
async def book_room(
    booking_in: MeetingRoomBookingCreate,
    session: SessionDep,
    user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    try:
        bookings = await meeting_room.create_room_booking(
            session,
            user.id,
            booking_in.room_id,
            booking_in.starts_at,
            booking_in.ends_at,
            booking_in.subject,
            booking_in.agenda,
            booking_in.attendee_ids,
            booking_in.recurrence,
            booking_in.repeat_until,
        )
        await session.commit()
    except BookingRuleError as err:
        raise APIError(422, str(err), err.code) from None
    except BookingError as err:
        raise APIError(409, str(err), err.code) from None

    # One email for a whole series, about its first meeting
    booking = bookings[0]
    room = await session.get(MeetingRoom, booking.room_id)
    room_alias = room.alias if room else f"#{booking.room_id}"
    subject, html = meeting_room_confirmed_html(booking, room_alias, user.full_name)
    background_tasks.add_task(_send_booking_mail, user.email, subject, html)
    if booking.attendees:
        inv_subject, inv_html = meeting_room_confirmed_html(
            booking, room_alias, user.full_name, is_invite=True
        )
        for attendee in booking.attendees:
            if attendee.email != user.email:
                background_tasks.add_task(
                    _send_booking_mail, attendee.email, inv_subject, inv_html
                )
    return booking


@router.get(
    "/bookings/me",
    response_model=list[MyMeetingRoomBooking],
    summary="My meeting room bookings",
    description=(
        "Meetings the user booked and meetings they are invited to. Compare "
        "`organizer` with the current user: only the organizer can cancel "
        "or check in."
    ),
    responses=AUTH_RESPONSES,
)
async def read_my_room_bookings(session: SessionDep, user: CurrentUser):
    return await meeting_room.list_user_room_bookings(
        session, user.id, include_invited=True
    )


@router.patch(
    "/bookings/{booking_id}/cancel",
    response_model=MeetingRoomBookingResponse,
    summary="Cancel my meeting room booking",
    responses={
        404: error_response(
            "The booking does not exist, is someone else's or is already cancelled",
            "Бронь 7 не найдена.",
            "booking_not_found",
        ),
        **AUTH_RESPONSES,
    },
)
async def cancel_my_room_booking(
    booking_id: int,
    session: SessionDep,
    user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    try:
        booking = await meeting_room.cancel_room_booking(session, user.id, booking_id)
        await session.commit()
    except BookingError as err:
        raise APIError(404, str(err), err.code) from None

    room = await session.get(MeetingRoom, booking.room_id)
    room_alias = room.alias if room else f"#{booking.room_id}"
    subject, html = meeting_room_cancelled_html(booking, room_alias, user.full_name)
    for email in {user.email, *(a.email for a in booking.attendees)}:
        background_tasks.add_task(_send_booking_mail, email, subject, html)
    return booking


@router.patch(
    "/bookings/series/{series_id}/cancel",
    response_model=list[MeetingRoomBookingResponse],
    summary="Cancel my recurring meeting",
    description=(
        "Cancels every meeting of the series that has not ended yet. Meetings in "
        "the past stay as they are. To cancel one meeting of a series, use "
        "`/bookings/{booking_id}/cancel`."
    ),
    responses={
        404: error_response(
            "The series does not exist, is someone else's or has no meetings left",
            "Серия встреч 5f0c1c1e-8f7a-4b0e-9d0b-2a7c3a6f9e11 не найдена.",
            "series_not_found",
        ),
        **AUTH_RESPONSES,
    },
)
async def cancel_my_room_series(
    series_id: UUID,
    session: SessionDep,
    user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    try:
        bookings = await meeting_room.cancel_room_series(session, user.id, series_id)
        await session.commit()
    except BookingError as err:
        raise APIError(404, str(err), err.code) from None

    # One email for the series, about its next meeting
    booking = bookings[0]
    room = await session.get(MeetingRoom, booking.room_id)
    room_alias = room.alias if room else f"#{booking.room_id}"
    subject, html = meeting_room_cancelled_html(booking, room_alias, user.full_name)
    for email in {user.email, *(a.email for a in booking.attendees)}:
        background_tasks.add_task(_send_booking_mail, email, subject, html)
    return bookings


@router.post(
    "/bookings/{booking_id}/check-in",
    response_model=MeetingRoomBookingResponse,
    summary="Check in to my meeting room booking",
    description=(
        "Confirms that you are in the room. Available from 5 minutes before the "
        "start. A booking nobody checks in to within the check-in window is cancelled."
    ),
    responses={
        404: error_response(
            "The booking does not exist, is someone else's",
            "Бронь 7 не найдена.",
            "booking_not_found",
        ),
        409: error_response(
            "The booking is cancelled, already checked in or its check-in window "
            "has expired",
            "Время регистрации истекло (10 мин.), бронь 7 отменена.",
            "checkin_window_expired",
        ),
        422: error_response(
            "Check-in is not available yet",
            "Регистрация на переговорную пока недоступна.",
            "checkin_not_available_yet",
        ),
        **AUTH_RESPONSES,
    },
)
async def check_in_my_room_booking(
    booking_id: int, session: SessionDep, user: CurrentUser
):
    try:
        booking = await meeting_room.check_in_room_booking(session, user.id, booking_id)
        await session.commit()
    except BookingRuleError as err:
        raise APIError(422, str(err), err.code) from None
    except BookingError as err:
        # An expired booking is cancelled before the error, keep that change
        await session.commit()
        status_code = 404 if err.code == "booking_not_found" else 409
        raise APIError(status_code, str(err), err.code) from None
    return booking
