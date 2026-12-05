"""The assistant books a meeting room with a subject and attendees."""

from contextlib import asynccontextmanager

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import tools as ai_tools
from app.ai.confirmation import confirmations_for
from app.ai.pending import PendingCancel
from app.ai.tools import cancel_confirmed, make_tools
from app.models.database import MeetingRoomBooking, User
from tests.test_ai_room_tools import END, START, add_room

pytestmark = pytest.mark.anyio


async def add_person(session: AsyncSession, full_name: str, email: str) -> User:
    person = User(email=email, password_hash="x", full_name=full_name)
    session.add(person)
    await session.flush()
    return person


@pytest.fixture
async def me(session: AsyncSession) -> User:
    return await add_person(session, "Anna Host", "host@meet.test")


@pytest.fixture
async def people(session: AsyncSession) -> None:
    await add_person(session, "Ion Popescu", "ion.popescu@meet.test")
    await add_person(session, "Ștefan Rusu", "stefan.rusu@meet.test")
    await add_person(session, "Maria Ceban", "maria.ceban@meet.test")
    await add_person(session, "Maria Lungu", "maria.lungu@meet.test")


@pytest.fixture
async def mails(monkeypatch) -> list[str]:
    sent = []

    class FakeSender:
        async def send(self, to: str, subject: str, html: str) -> None:
            sent.append(to)

    monkeypatch.setattr(ai_tools, "get_email_sender", FakeSender)
    return sent


@pytest.fixture
async def tools(monkeypatch, session, me, people, mails) -> dict:
    @asynccontextmanager
    async def test_session_local():
        yield session

    monkeypatch.setattr(ai_tools, "SessionLocal", test_session_local)
    await add_room(session, 92001, "Chili", capacity=8)
    await add_room(session, 92002, "Cabină 1", capacity=2)
    return {tool.name: tool for tool in make_tools(me.id)}


async def book(tools, room="Chili", **extra) -> str:
    return await tools["book_meeting_room"].ainvoke(
        {"room": room, "start": START, "end": END, **extra}
    )


async def bookings(session) -> list[MeetingRoomBooking]:
    return list(await session.scalars(select(MeetingRoomBooking)))


async def test_books_with_subject_and_attendees(session, tools, mails):
    result = await book(tools, subject="Sprint review", attendees="Popescu, stefan")

    [booking] = await bookings(session)
    assert booking.subject == "Sprint review"
    assert {a.full_name for a in booking.attendees} == {"Ion Popescu", "Ștefan Rusu"}
    assert "attendees: Ion Popescu, Ștefan Rusu" in result
    assert sorted(mails) == [
        "host@meet.test",
        "ion.popescu@meet.test",
        "stefan.rusu@meet.test",
    ]
    message = ToolMessage(result, tool_call_id="1", name="book_meeting_room")
    [text] = confirmations_for([HumanMessage("x"), message], "ru")
    assert "Тема: Sprint review" in text
    assert "Участники: Ion Popescu, Ștefan Rusu" in text


@pytest.mark.parametrize(
    ("attendees", "expected"),
    [
        ("Maria", "error attendee_ambiguous"),
        ("Vasile", "error attendee_not_found"),
        ("Ion, Vasile", "error attendee_not_found"),
    ],
)
async def test_unclear_attendee_books_nothing(
    session, tools, mails, attendees, expected
):
    result = await book(tools, attendees=attendees)

    assert result.startswith(expected)
    assert await bookings(session) == []
    assert mails == []


async def test_ambiguous_name_lists_the_people(tools):
    result = await book(tools, attendees="Maria")

    assert "Maria Ceban <maria.ceban@meet.test>" in result
    assert "Maria Lungu <maria.lungu@meet.test>" in result


async def test_room_too_small_for_attendees(session, tools):
    result = await book(tools, room="Cabină 1", attendees="Ion, Stefan")

    assert result.startswith("error room_too_small")
    assert await bookings(session) == []


async def test_confirmed_cancel_tells_everyone(session, tools, me, mails):
    await book(tools, attendees="Ion")
    [booking] = await bookings(session)
    mails.clear()

    done = await cancel_confirmed(me.id, [PendingCancel(kind="room", id=booking.id)])

    assert done == [True]
    assert sorted(mails) == ["host@meet.test", "ion.popescu@meet.test"]
