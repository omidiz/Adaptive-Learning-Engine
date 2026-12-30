from datetime import UTC, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ale.config import Settings, get_settings
from ale.db.models import User
from ale.db.session import get_session

LOCAL_USER = "local"


def get_now() -> datetime:
    return datetime.now(UTC)


def get_timezone(x_timezone: Annotated[str, Header()] = "UTC") -> ZoneInfo:
    """The browser's time zone, which decides when "today" starts."""
    try:
        return ZoneInfo(x_timezone)
    except (KeyError, ValueError, OSError):
        return ZoneInfo("UTC")


SessionDep = Annotated[Session, Depends(get_session)]


def get_user_id(session: SessionDep) -> int:
    """The single local user. Real accounts replace this function."""
    query = select(User.id).where(User.name == LOCAL_USER)
    user_id = session.scalar(query)
    if user_id is None:
        session.execute(insert(User).values(name=LOCAL_USER).on_conflict_do_nothing())
        user_id = session.scalars(query).one()
    return user_id


Now = Annotated[datetime, Depends(get_now)]
Timezone = Annotated[ZoneInfo, Depends(get_timezone)]
UserId = Annotated[int, Depends(get_user_id)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
