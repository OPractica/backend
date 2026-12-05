"""Готовые ответы на трёх языках. Критичные факты (место, дата, номер брони) подставляет код."""

from datetime import date, datetime

from app.ai.language import Language

REFUSALS: dict[Language, str] = {
    "ru": "Я помогаю только с бронированием рабочих мест и переговорных. Хотите что-нибудь забронировать?",
    "ro": "Vă pot ajuta doar cu rezervarea locurilor de muncă și a sălilor de ședință. Doriți să rezervați ceva?",
    "en": "I can only help with booking workspaces and meeting rooms. Would you like to book something?",
}


def refusal(language: Language) -> str:
    return REFUSALS[language]


def booking_confirmation(
    language: Language,
    seat: str,
    starts_at: datetime,
    ends_at: datetime,
    booking_id: int,
) -> str:
    day = starts_at.date().isoformat()
    start, end = starts_at.strftime("%H:%M"), ends_at.strftime("%H:%M")
    if language == "ru":
        return f"Место {seat} забронировано на {day} с {start} до {end}. Номер брони: {booking_id}."
    if language == "ro":
        return f"Locul {seat} a fost rezervat pentru {day}, între {start} și {end}. Numărul rezervării: {booking_id}."
    return f"Seat {seat} is booked for {day} from {start} to {end}. Booking number: {booking_id}."


def booking_cancelled(language: Language, booking_id: int) -> str:
    if language == "ru":
        return f"Бронь {booking_id} отменена."
    if language == "ro":
        return f"Rezervarea {booking_id} a fost anulată."
    return f"Booking {booking_id} is cancelled."


def room_confirmation(
    language: Language,
    room: str,
    starts_at: datetime,
    ends_at: datetime,
    booking_id: int,
) -> str:
    day = starts_at.date().isoformat()
    start, end = starts_at.strftime("%H:%M"), ends_at.strftime("%H:%M")
    if language == "ru":
        return f"Переговорная {room} забронирована на {day} с {start} до {end}. Номер брони: {booking_id}."
    if language == "ro":
        return f"{room} a fost rezervată pentru {day}, între {start} și {end}. Numărul rezervării: {booking_id}."
    return f"Meeting room {room} is booked for {day} from {start} to {end}. Booking number: {booking_id}."


def meeting_details(
    language: Language, subject: str | None, attendees: str | None
) -> str:
    """Тема и участники для подтверждения брони переговорной (пустая строка, если нет)."""
    titles = {
        "ru": ("Тема", "Участники"),
        "ro": ("Subiect", "Participanți"),
        "en": ("Subject", "Attendees"),
    }[language]
    return "".join(
        f"\n{title}: {value}"
        for title, value in zip(titles, (subject, attendees), strict=True)
        if value
    )


def room_cancelled(language: Language, booking_id: int) -> str:
    if language == "ru":
        return f"Бронь переговорной {booking_id} отменена."
    if language == "ro":
        return f"Rezervarea sălii {booking_id} a fost anulată."
    return f"Meeting room booking {booking_id} is cancelled."


def cancel_question(
    language: Language,
    seat: str,
    starts_at: datetime,
    ends_at: datetime,
    booking_id: int,
) -> str:
    day = starts_at.date().isoformat()
    start, end = starts_at.strftime("%H:%M"), ends_at.strftime("%H:%M")
    if language == "ru":
        return f"Отменить бронь {booking_id}: место {seat}, {day}, с {start} до {end}?"
    if language == "ro":
        return f"Anulez rezervarea {booking_id}: locul {seat}, {day}, între {start} și {end}?"
    return f"Cancel booking {booking_id}: seat {seat}, {day}, from {start} to {end}?"


def room_cancel_question(
    language: Language,
    room: str,
    starts_at: datetime,
    ends_at: datetime,
    booking_id: int,
) -> str:
    day = starts_at.date().isoformat()
    start, end = starts_at.strftime("%H:%M"), ends_at.strftime("%H:%M")
    if language == "ru":
        return f"Отменить бронь переговорной {booking_id}: {room}, {day}, с {start} до {end}?"
    if language == "ro":
        return f"Anulez rezervarea sălii {booking_id}: {room}, {day}, între {start} și {end}?"
    return f"Cancel meeting room booking {booking_id}: {room}, {day}, from {start} to {end}?"


ANSWER_HINTS: dict[Language, str] = {
    "ru": "Ответьте «да» или «нет».",
    "ro": "Răspundeți „da” sau „nu”.",
    "en": "Please answer “yes” or “no”.",
}
KEPT: dict[Language, str] = {
    "ru": "Хорошо, ничего не отменяю.",
    "ro": "Bine, nu anulez nimic.",
    "en": "OK, nothing was cancelled.",
}
AFTER_CANCEL: dict[Language, str] = {
    "ru": "Если нужно забронировать что-то взамен, напишите, что и на когда.",
    "ro": "Dacă doriți o altă rezervare în loc, scrieți-mi ce și pentru când.",
    "en": "If you want to book something instead, tell me what and when.",
}


def cancel_failed(language: Language, booking_id: int) -> str:
    if language == "ru":
        return (
            f"Не удалось отменить бронь {booking_id}: она не найдена или уже отменена."
        )
    if language == "ro":
        return f"Rezervarea {booking_id} nu a putut fi anulată: nu există sau este deja anulată."
    return f"Booking {booking_id} could not be cancelled: it was not found or is already cancelled."


WEEKDAY_NAMES: dict[Language, tuple[str, ...]] = {
    "ru": ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"),
    "ro": ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}  # fmt: skip


def office_closed(language: Language, day: date, reason: str, next_day: date) -> str:
    names = WEEKDAY_NAMES[language]
    closed = f"{day.isoformat()} ({names[day.weekday()]})"
    opened = f"{next_day.isoformat()} ({names[next_day.weekday()]})"
    holiday = reason == "holiday"
    if language == "ru":
        why = "праздничный день" if holiday else "выходной"
        return f"{closed} офис не работает: это {why}. Ближайший рабочий день после него: {opened}. На какое время забронировать?"
    if language == "ro":
        why = "zi de sărbătoare" if holiday else "zi de odihnă"
        return f"Pe {closed} biroul este închis: este {why}. Următoarea zi lucrătoare: {opened}. Pentru ce oră să rezerv?"
    why = "a public holiday" if holiday else "a weekend"
    return f"The office is closed on {closed}: it is {why}. The next working day is {opened}. What time should I book?"
