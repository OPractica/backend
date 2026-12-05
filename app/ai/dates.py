"""Нерабочий день в сообщении пользователя находит код (ru / ro / en).

Ловим только явные упоминания: день недели, «сегодня/завтра», число с месяцем.
Во всех сомнительных случаях возвращаем None, и сообщение разбирает модель.
"""

import re
from datetime import date, timedelta

from app.services.holidays import non_working_reason

# Номер в списке = date.weekday(). Суббота повторно отвечает и за «выходные».
WEEKDAY_PATTERNS = (
    r"понедельник\w{0,2}|luni|monday",
    r"вторник\w{0,2}|mar[țţt]i|tuesday",
    r"сред[ауы]|miercuri|wednesday",
    r"четверг\w{0,2}|joi|thursday",
    r"пятниц\w{1,2}|vineri|friday",
    r"суббот\w{1,2}|выходны(?:е|х)|s[âa]mb[ăa]t[ăa]|weekend|saturday",
    r"воскресень[еяю]|duminic[ăa]|sunday",
)
RELATIVE_PATTERNS = (
    (2, r"послезавтра|poim[âa]ine|day after tomorrow"),
    (1, r"завтра|m[âa]ine|tomorrow"),
    (0, r"сегодня|ast[ăa]zi|azi|today"),
)
# Начала названий месяцев в трёх языках; номер в списке + 1 = месяц
MONTH_PATTERNS = (
    r"январ[ья]|ianuarie|january",
    r"феврал[ья]|februarie|february",
    r"марта?|martie|march",
    r"апрел[ья]|aprilie|april",
    r"ма[йя]|mai|may",
    r"июн[ья]|iunie|june",
    r"июл[ья]|iulie|july",
    r"августа?|august",
    r"сентябр[ья]|septembrie|september",
    r"октябр[ья]|octombrie|october",
    r"ноябр[ья]|noiembrie|november",
    r"декабр[ья]|decembrie|december",
)
# С этими словами смысл другой: отмена, список броней, отрицание
SKIP_WORDS = re.compile(
    r"\b(?:отмен\w*|покаж\w*|мои|не|кроме|anul\w*|arat[ăa]\w*|nu|"
    r"cancel\w*|show|my|not|except)\b"
)
# «следующая пятница» может быть и через неделю: такое оставляем модели
VAGUE_WEEK = re.compile(r"\b(?:следующ\w+|через|viitoare|peste|next|in a week)\b")
# «с 10.10 до 11.10» это время, а не дата
TIME_PREFIX = re.compile(r"(?:\b(?:с|до|from|to|until|at|la|ora|orele|între)|-)\s*$")


def _word(pattern: str) -> str:
    return rf"(?<!\w)(?:{pattern})(?!\w)"


def _calendar_date(today: date, month: int, day: int, year: int | None) -> date | None:
    try:
        found = date(year or today.year, month, day)
        if year is None and found < today:
            found = found.replace(year=today.year + 1)
    except ValueError:  # 31 ноября и подобное
        return None
    return found


def mentioned_dates(text: str, today: date) -> list[date]:
    """Все явно названные даты сообщения."""
    lowered = text.lower()
    found: list[date | None] = []

    for month, names in enumerate(MONTH_PATTERNS, start=1):
        day_first = rf"(?<![\d:.])(\d{{1,2}})(?:-?(?:го|е)|st|nd|rd|th)?\s+(?:of\s+)?(?:{names})(?!\w)"
        month_first = rf"(?<!\w)(?:{names})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])"
        for match in re.finditer(day_first, lowered):
            found.append(_calendar_date(today, month, int(match[1]), None))
        if month != 5:  # «at 3 may I ...» не дата
            for match in re.finditer(month_first, lowered):
                found.append(_calendar_date(today, month, int(match[1]), None))

    for match in re.finditer(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", lowered):
        found.append(_calendar_date(today, int(match[2]), int(match[3]), int(match[1])))
    numeric = r"(?<![\d.:])(\d{1,2})\.(0[1-9]|1[0-2])(?:\.(\d{4}))?(?![\d:])"
    for match in re.finditer(numeric, lowered):
        if not TIME_PREFIX.search(lowered[: match.start()]):
            year = int(match[3]) if match[3] else None
            found.append(_calendar_date(today, int(match[2]), int(match[1]), year))

    # Если названо число с месяцем, оно точнее дня недели («пятница, 25 декабря»)
    if not found:
        for offset, pattern in RELATIVE_PATTERNS:
            if re.search(_word(pattern), lowered):
                found.append(today + timedelta(days=offset))
                lowered = re.sub(_word(pattern), " ", lowered)
        for weekday, pattern in enumerate(WEEKDAY_PATTERNS):
            if re.search(_word(pattern), lowered):
                if weekday < 5 and VAGUE_WEEK.search(lowered):
                    return []
                ahead = (weekday - today.weekday() - 1) % 7 + 1
                found.append(today + timedelta(days=ahead))

    return [day for day in found if day is not None]


def closed_day(text: str, today: date) -> date | None:
    """Нерабочая дата, из-за которой просьбу нельзя выполнить, иначе None.

    Если среди названных дат есть хоть одна рабочая, решает модель.
    """
    if SKIP_WORDS.search(text.lower()):
        return None
    days = mentioned_dates(text, today)
    if not days or any(day < today or non_working_reason(day) is None for day in days):
        return None
    return min(days)
