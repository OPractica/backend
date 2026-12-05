from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser
from app.api.openapi import AUTH_RESPONSES
from app.core.db import SessionDep
from app.crud.user import search_users
from app.schemas.schemas import UserSearchResult

router = APIRouter(prefix="/users", tags=["users"])

SEARCH_LIMIT = 10


@router.get(
    "/search",
    response_model=list[UserSearchResult],
    summary="Find colleagues by name or email",
    description=(
        "Active users whose name or email contains `q`, case ignored, at most "
        f"{SEARCH_LIMIT}. The current user is not listed. Used to pick meeting "
        "attendees."
    ),
    responses=AUTH_RESPONSES,
)
async def search(
    session: SessionDep,
    user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=100)],
):
    return await search_users(session, q.strip(), user.id, SEARCH_LIMIT)
