from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.models.database import Booking, MeetingRoomBooking


def _office_time(moment: datetime) -> datetime:
    office_tz = ZoneInfo(settings.office_timezone)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=office_tz)
    return moment.astimezone(office_tz)


def booking_confirmed_html(booking: Booking, seat_label: str) -> tuple[str, str]:
    # Returns (subject, html) for booking confirmation in EN and RO.
    start = _office_time(booking.starts_at)
    end = _office_time(booking.ends_at)
    subject = f"Booking confirmed: {seat_label}"
    html = f"""\
<h2>Booking Confirmed</h2>
<p><i>Your desk has been successfully booked.</i></p>
<ul>
    <li><b>Desk:</b> {seat_label}</li>
    <li><b>Date:</b> {start:%d.%m.%Y}</li>
    <li><b>Time:</b> {start:%H:%M} - {end:%H:%M}</li>
</ul>
<p>This is an automated email, please do not reply.</p>

<hr style="border: none; border-top: 1px solid #e0e0e0; margin: 20px 0;" />

<h2>Rezervare confirmată</h2>
<p><i>Locul dvs. a fost rezervat cu succes.</i></p>
<ul>
  <li><b>Loc:</b> {seat_label}</li>
  <li><b>Data:</b> {start:%d.%m.%Y}</li>
  <li><b>Ora:</b> {start:%H:%M} - {end:%H:%M}</li>
</ul>
<p>Acesta este un mesaj automat, vă rugăm să nu răspundeți.</p>
"""
    return subject, html


def booking_cancelled_html(booking: Booking, seat_label: str) -> tuple[str, str]:
    # Returns (subject, html) for booking cancellation in EN and RO.
    start = _office_time(booking.starts_at)
    end = _office_time(booking.ends_at)
    subject = f"Booking cancelled: {seat_label}"
    html = f"""\
<h2>Booking Cancelled</h2>
<p><i>Your booking has been cancelled.</i></p>
<ul>
  <li><b>Desk:</b> {seat_label}</li>
  <li><b>Date:</b> {start:%d.%m.%Y}</li>
  <li><b>Time:</b> {start:%H:%M} - {end:%H:%M}</li>
</ul>
<p>This is an automated email, please do not reply.</p>
<hr style="border: none; border-top: 1px solid #e0e0e0; margin: 20px 0;" />
<h2>Rezervare anulată</h2>
<p><i>Rezervarea dvs. a fost anulată.</i></p>
<ul>
  <li><b>Loc:</b> {seat_label}</li>
  <li><b>Data:</b> {start:%d.%m.%Y}</li>
  <li><b>Ora:</b> {start:%H:%M} - {end:%H:%M}</li>
</ul>
<p>Acesta este un mesaj automat, vă rugăm să nu răspundeți.</p>
"""
    return subject, html


def _meeting_common_fields(
    booking: MeetingRoomBooking,
    room_alias: str,
    organizer_name: str,
) -> tuple[str, str, str, str, str]:
    title_part = f"{booking.subject} ({room_alias})" if booking.subject else room_alias
    safe_room = escape(room_alias)
    safe_subject = escape(booking.subject or "-")
    safe_organizer = escape(organizer_name or "-")
    safe_attendees = escape(
        ", ".join(a.full_name or a.email for a in booking.attendees) or "-"
    )
    return title_part, safe_room, safe_subject, safe_organizer, safe_attendees


def meeting_room_confirmed_html(
    booking: MeetingRoomBooking,
    room_alias: str,
    organizer_name: str = "-",
    is_invite: bool = False,
) -> tuple[str, str]:
    # Returns (subject, html) for meeting room confirmation/invite in EN and RO.
    start = _office_time(booking.starts_at)
    end = _office_time(booking.ends_at)
    title_part, safe_room, safe_subject, safe_organizer, safe_attendees = (
        _meeting_common_fields(booking, room_alias, organizer_name)
    )
    safe_agenda = escape(booking.agenda or "-")
    site_url = settings.frontend_url.strip()
    safe_url = escape(site_url, quote=True)

    if is_invite:
        subject = f"Meeting invitation: {title_part}"
        en_title, en_intro = "Meeting Invitation", "You have been invited to a meeting."
        ro_title, ro_intro = "Invitație la ședință", "Ați fost invitat la o ședință."
    else:
        subject = f"Meeting confirmed: {title_part}"
        en_title = "Meeting Confirmed"
        en_intro = "Your meeting room has been successfully booked."
        ro_title = "Rezervare sală confirmată"
        ro_intro = "Sala de ședințe a fost rezervată cu succes."

    en_link = (
        f'<p><a href="{safe_url}">Open Office Booking</a></p>\n' if safe_url else ""
    )
    ro_link = (
        f'<p><a href="{safe_url}">Deschide Office Booking</a></p>\n' if safe_url else ""
    )

    html = f"""\
<h2>{en_title}</h2>
<p><i>{en_intro}</i></p>
<ul>
  <li><b>Meeting Room:</b> {safe_room}</li>
  <li><b>Subject:</b> {safe_subject}</li>
  <li><b>Organizer:</b> {safe_organizer}</li>
  <li><b>Date:</b> {start:%d.%m.%Y}</li>
  <li><b>Time:</b> {start:%H:%M} - {end:%H:%M}</li>
  <li><b>Attendees:</b> {safe_attendees}</li>
  <li><b>Agenda:</b> {safe_agenda}</li>
</ul>
{en_link}<p>This is an automated email, please do not reply.</p>

<hr style="border: none; border-top: 1px solid #e0e0e0; margin: 20px 0;" />

<h2>{ro_title}</h2>
<p><i>{ro_intro}</i></p>
<ul>
  <li><b>Sală:</b> {safe_room}</li>
  <li><b>Subiect:</b> {safe_subject}</li>
  <li><b>Organizator:</b> {safe_organizer}</li>
  <li><b>Data:</b> {start:%d.%m.%Y}</li>
  <li><b>Ora:</b> {start:%H:%M} - {end:%H:%M}</li>
  <li><b>Participanți:</b> {safe_attendees}</li>
  <li><b>Agendă:</b> {safe_agenda}</li>
</ul>
{ro_link}<p>Acesta este un mesaj automat, vă rugăm să nu răspundeți.</p>
"""
    return subject, html


def meeting_room_cancelled_html(
    booking: MeetingRoomBooking,
    room_alias: str,
    organizer_name: str = "-",
) -> tuple[str, str]:
    # Returns (subject, html) for meeting room cancellation in EN and RO.
    start = _office_time(booking.starts_at)
    end = _office_time(booking.ends_at)
    title_part, safe_room, safe_subject, safe_organizer, safe_attendees = (
        _meeting_common_fields(booking, room_alias, organizer_name)
    )
    subject = f"Meeting cancelled: {title_part}"

    html = f"""\
<h2>Meeting Cancelled</h2>
<p><i>The meeting room booking has been cancelled.</i></p>
<ul>
  <li><b>Meeting Room:</b> {safe_room}</li>
  <li><b>Subject:</b> {safe_subject}</li>
  <li><b>Organizer:</b> {safe_organizer}</li>
  <li><b>Date:</b> {start:%d.%m.%Y}</li>
  <li><b>Time:</b> {start:%H:%M} - {end:%H:%M}</li>
  <li><b>Attendees:</b> {safe_attendees}</li>
</ul>
<p>This is an automated email, please do not reply.</p>

<hr style="border: none; border-top: 1px solid #e0e0e0; margin: 20px 0;" />

<h2>Rezervare sală anulată</h2>
<p><i>Rezervarea sălii de ședințe a fost anulată.</i></p>
<ul>
  <li><b>Sală:</b> {safe_room}</li>
  <li><b>Subiect:</b> {safe_subject}</li>
  <li><b>Organizator:</b> {safe_organizer}</li>
  <li><b>Data:</b> {start:%d.%m.%Y}</li>
  <li><b>Ora:</b> {start:%H:%M} - {end:%H:%M}</li>
  <li><b>Participanți:</b> {safe_attendees}</li>
</ul>
<p>Acesta este un mesaj automat, vă rugăm să nu răspundeți.</p>
"""
    return subject, html
