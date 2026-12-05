from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.database import User

pytestmark = pytest.mark.anyio

SEARCH_URL = "/api/v1/users/search"


async def add_user(
    session: AsyncSession, full_name: str, email: str, is_active: bool = True
) -> User:
    user = User(
        email=email, password_hash="x", full_name=full_name, is_active=is_active
    )
    session.add(user)
    await session.flush()
    return user


async def auth_headers(client: AsyncClient, full_name: str = "Tester") -> dict:
    email = f"{uuid4().hex}@example.com"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "secret-password", "full_name": full_name},
    )
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": "secret-password"}
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_search_by_name_ignores_case(client: AsyncClient, session: AsyncSession):
    tag = uuid4().hex[:8]
    anna = await add_user(session, f"Anna {tag}", f"anna-{tag}@example.com")
    await add_user(session, f"Boris {tag}", f"boris-{tag}@example.com")
    headers = await auth_headers(client)

    response = await client.get(
        SEARCH_URL, params={"q": f"ANNA {tag}"}, headers=headers
    )

    assert response.status_code == 200
    assert response.json() == [
        {"id": anna.id, "email": anna.email, "full_name": anna.full_name}
    ]


async def test_search_by_email(client: AsyncClient, session: AsyncSession):
    tag = uuid4().hex[:8]
    boris = await add_user(session, "Boris", f"boris-{tag}@example.com")
    headers = await auth_headers(client)

    response = await client.get(SEARCH_URL, params={"q": f"-{tag}@"}, headers=headers)

    assert [user["id"] for user in response.json()] == [boris.id]


async def test_search_skips_inactive_users_and_myself(
    client: AsyncClient, session: AsyncSession
):
    tag = uuid4().hex[:8]
    await add_user(session, f"Gone {tag}", f"gone-{tag}@example.com", is_active=False)
    headers = await auth_headers(client, full_name=f"Me {tag}")

    response = await client.get(SEARCH_URL, params={"q": tag}, headers=headers)

    assert response.json() == []


async def test_search_treats_percent_as_text(
    client: AsyncClient, session: AsyncSession
):
    await add_user(session, "Percent", f"{uuid4().hex}@example.com")
    headers = await auth_headers(client)

    response = await client.get(SEARCH_URL, params={"q": "%%"}, headers=headers)

    assert response.json() == []


async def test_search_returns_at_most_ten(client: AsyncClient, session: AsyncSession):
    tag = uuid4().hex[:8]
    for i in range(12):
        await add_user(session, f"Many {tag} {i:02d}", f"many{i}-{tag}@example.com")
    headers = await auth_headers(client)

    response = await client.get(SEARCH_URL, params={"q": tag}, headers=headers)

    assert len(response.json()) == 10


async def test_search_needs_two_characters(client: AsyncClient):
    headers = await auth_headers(client)

    response = await client.get(SEARCH_URL, params={"q": "a"}, headers=headers)

    assert response.status_code == 422


async def test_search_requires_auth(client: AsyncClient):
    response = await client.get(SEARCH_URL, params={"q": "anna"})

    assert response.status_code == 401
