"""Limits on requests and tokens. A public demo without them is an open wallet."""

import math
import uuid
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.config import settings
from app.db.database import short_session
from app.models import RequestUsage

REQUEST_WINDOW = timedelta(hours=1)
TOKEN_WINDOW = timedelta(days=1)

# First keys of the advisory locks. access_service.py uses 1 and 2.
_IP_LOCK, _SESSION_LOCK = 3, 4


class LimitReached(Exception):
    """Becomes a 429 in app/main.py. `detail` is written for the user."""

    def __init__(self, detail: str, retry_after: int):
        super().__init__(detail)
        self.detail = detail
        self.retry_after = retry_after  # seconds


async def _check_requests(db: AsyncSession, kind: str, condition, limit: int) -> None:
    now = clock.now()
    stmt = select(func.count(), func.min(RequestUsage.created_at)).where(
        RequestUsage.kind == kind, condition, RequestUsage.created_at > now - REQUEST_WINDOW
    )
    count, oldest = (await db.execute(stmt)).one()
    if count >= limit:
        seconds = max(1, math.ceil(((oldest or now) + REQUEST_WINDOW - now).total_seconds()))
        minutes = math.ceil(seconds / 60)
        what = "messages" if kind == "chat" else "bookings"
        raise LimitReached(
            f"You have reached the limit of {what} for this demo. "
            f"Please try again in {minutes} minute{'s' if minutes > 1 else ''}.", seconds,
        )


async def count_booking(db: AsyncSession, ip: str) -> None:
    """Count one new booking, or raise LimitReached. In the caller's transaction: only a booking that is made counts."""
    await db.execute(select(func.pg_advisory_xact_lock(_IP_LOCK, func.hashtext(ip))))
    await _check_requests(db, "booking", RequestUsage.ip == ip, settings.BOOKING_LIMIT_PER_IP)
    db.add(RequestUsage(kind="booking", ip=ip))


async def start_chat_request(ip: str, session_id: Optional[uuid.UUID]) -> int:
    """Count one chat message and return its ID for save_tokens, or raise LimitReached.

    Its own short transaction: a message counts even if the turn fails later. A refused
    one doesn't count, so asking again doesn't make the wait longer.
    """
    async with short_session() as db, db.begin():
        # One at a time per IP and per session, so parallel requests can't pass the limit.
        await db.execute(select(func.pg_advisory_xact_lock(_IP_LOCK, func.hashtext(ip))))
        await _check_requests(db, "chat", RequestUsage.ip == ip, settings.CHAT_LIMIT_PER_IP)
        if session_id is not None:
            await db.execute(select(func.pg_advisory_xact_lock(_SESSION_LOCK, func.hashtext(str(session_id)))))
            await _check_requests(db, "chat", RequestUsage.session_id == session_id, settings.CHAT_LIMIT_PER_SESSION)

        # Not locked: turns that run at the same moment can go over by what they use themselves.
        day_ago = clock.now() - TOKEN_WINDOW
        tokens = func.coalesce(func.sum(RequestUsage.input_tokens + RequestUsage.output_tokens), 0)
        used = (await db.execute(select(tokens).where(RequestUsage.created_at > day_ago))).scalar_one()
        if used >= settings.DAILY_TOKEN_LIMIT:
            raise LimitReached("This demo has reached its limit for today. Please come back tomorrow.", 3600)

        await db.execute(delete(RequestUsage).where(RequestUsage.created_at <= day_ago))
        request = RequestUsage(kind="chat", ip=ip, session_id=session_id)
        db.add(request)
        await db.flush()
        return request.id


async def save_tokens(
    request_id: int, session_id: Optional[uuid.UUID], input_tokens: int, output_tokens: int
) -> None:
    """Store what a turn used. The session of a first message is only known now."""
    async with short_session() as db, db.begin():
        await db.execute(update(RequestUsage).where(RequestUsage.id == request_id).values(
            session_id=session_id, input_tokens=input_tokens, output_tokens=output_tokens,
        ))
