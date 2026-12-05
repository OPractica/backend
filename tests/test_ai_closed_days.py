"""Non-working days are recognised by code before the model is asked."""

from datetime import date, datetime

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.ai import graph as ai_graph
from app.ai.agent import build_system_prompt
from app.ai.dates import closed_day

# Saturday; Friday 2026-12-25 and Friday 2027-01-01 are holidays
TODAY = date(2026, 12, 5)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Забронируй место в субботу с 10 до 11", date(2026, 12, 12)),
        ("в воскресенье", date(2026, 12, 6)),
        ("что-нибудь на выходных", date(2026, 12, 12)),
        ("завтра с 10 до 11", date(2026, 12, 6)),
        ("Переговорная 25 декабря", date(2026, 12, 25)),
        ("на 1 января", date(2027, 1, 1)),
        ("место на 25.12", date(2026, 12, 25)),
        ("Rezervă un loc sâmbătă", date(2026, 12, 12)),
        ("vreau un loc duminica", date(2026, 12, 6)),
        ("pe 25 decembrie", date(2026, 12, 25)),
        ("Book a seat on Sunday", date(2026, 12, 6)),
        ("a room for December 25th", date(2026, 12, 25)),
        ("on 2026-12-12 from 10 to 11", date(2026, 12, 12)),
    ],
)
def test_closed_day_found(text, expected):
    assert closed_day(text, TODAY) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Забронируй место в понедельник с 10 до 11",
        "послезавтра с 10 до 11",
        "не в субботу, а в понедельник",
        "в субботу или в понедельник",
        "отмени бронь на 25 декабря",
        "покажи мои брони на 25 декабря",
        "в следующую пятницу",
        "с 10.10 до 11.10 в понедельник",
        "Nu sâmbătă, luni",
        "Cancel my booking on Sunday",
        "at 3 may I have a seat",
        "31 ноября",
        "место у окна",
    ],
)
def test_other_messages_go_to_the_model(text):
    assert closed_day(text, TODAY) is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("text", "answer_part"),
    [
        ("Забронируй место 25 декабря", "это праздничный день"),
        ("Book a seat on Sunday", "it is a weekend"),
        ("Rezervă un loc sâmbătă", "este zi de odihnă"),
    ],
)
async def test_graph_answers_without_the_model(monkeypatch, text, answer_part):
    monkeypatch.setattr(ai_graph, "office_today", lambda: TODAY)

    def agent_for(language):
        raise AssertionError("the model must not be called")

    graph = ai_graph.build_dialog_graph(agent_for, cancel=None)
    state = await graph.ainvoke(
        {"messages": [HumanMessage(text)], "text": text, "language_hint": None}
    )

    assert answer_part in state["answer"]
    assert isinstance(state["messages"][-1], AIMessage)


def test_prompt_lists_closed_days():
    prompt = build_system_prompt(datetime(2026, 12, 5, 12, 0))
    assert "2026-12-12 суббота" in prompt
    assert "2026-12-25 пятница (праздник)" in prompt
    assert "2026-12-07 понедельник;" not in prompt
