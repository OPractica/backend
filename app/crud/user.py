from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.database import User
from app.schemas.schemas import UserCreate


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    query = select(User).where(User.email == email.lower())

    result = await session.scalar(query)

    return result


async def create_user(session: AsyncSession, data: UserCreate) -> User:
    user = User(
        email=data.email.lower(),
        password_hash=hash_password(data.password),
        full_name=data.full_name,
    )

    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def get_user_by_id(session: AsyncSession, user_id: int) -> User | None:
    query = select(User).where(User.id == user_id)

    result = await session.scalar(query)

    return result


async def search_users(
    session: AsyncSession, query: str, exclude_user_id: int, limit: int
) -> list[User]:
    """Active users whose name or email contains the query, case ignored."""
    result = await session.scalars(
        select(User)
        .where(
            or_(
                User.full_name.icontains(query, autoescape=True),
                User.email.icontains(query, autoescape=True),
            ),
            User.is_active.is_(True),
            User.id != exclude_user_id,
        )
        .order_by(User.full_name, User.id)
        .limit(limit)
    )
    return list(result)
