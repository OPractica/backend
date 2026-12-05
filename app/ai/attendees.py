"""Участники встречи по именам из просьбы пользователя.

Модель передаёт имена словами, а людей в базе находит код. Если человек не найден
или под имя подходят несколько, бронь не создаётся: агент переспрашивает.
"""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.database import User
from app.services.booking import BookingError


def _plain(value: str) -> str:
    """'Ștefan  Rusu' и 'stefan rusu' это одно и то же."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(
        "".join(c for c in decomposed if not unicodedata.combining(c)).split()
    )


def _label(user: User) -> str:
    return f"{user.full_name} <{user.email}>"


def _matches(query: str, users: list[User]) -> list[User]:
    """Сначала точная почта или полное имя, затем начала слов имени и почты."""
    wanted = _plain(query)
    exact = [u for u in users if wanted in (_plain(u.email), _plain(u.full_name))]
    if exact:
        return exact
    found = []
    for user in users:
        parts = _plain(user.full_name).split()
        parts += re.split(r"[._-]", _plain(user.email).split("@")[0])
        if all(any(p.startswith(word) for p in parts) for word in wanted.split()):
            found.append(user)
    return found


async def find_attendees(
    session: AsyncSession, names: str, organizer_id: int
) -> list[User]:
    """'Ion Popescu, maria@orange.md' -> пользователи. Организатор в список не входит."""
    queries = [name.strip() for name in re.split(r"[,;]", names) if name.strip()]
    if not queries:
        return []
    users = list(
        await session.scalars(
            select(User).where(User.is_active.is_(True)).order_by(User.full_name)
        )
    )
    attendees: dict[int, User] = {}
    for query in queries:
        found = _matches(query, users)
        if not found:
            raise BookingError(
                f"no colleague matches '{query}'. Nothing was booked.",
                "attendee_not_found",
            )
        if len(found) > 1:
            options = "; ".join(_label(u) for u in found[:5])
            raise BookingError(
                f"'{query}' matches several people: {options}. Nothing was booked.",
                "attendee_ambiguous",
            )
        if found[0].id != organizer_id:
            attendees[found[0].id] = found[0]
    return list(attendees.values())
