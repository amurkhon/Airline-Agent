"""Business logic for chat sessions and their stored messages."""

import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatSession, Conversation
from app.services.cancellation_service import get_cancellation_statuses


async def session_exists(db: AsyncSession, session_id: uuid.UUID) -> bool:
    return await db.get(ChatSession, session_id) is not None


async def get_or_create_session(db: AsyncSession, session_id: Optional[uuid.UUID]) -> uuid.UUID:
    """Return the session's ID, or a new one. An ID the server didn't create is never adopted."""
    if session_id is not None and await session_exists(db, session_id):
        return session_id
    session = ChatSession(id=uuid.uuid4())
    db.add(session)
    await db.flush()
    return session.id


async def load_history(db: AsyncSession, session_id: uuid.UUID) -> list[dict]:
    """All messages of the session in OpenAI format, oldest first."""
    stmt = select(Conversation.message).where(Conversation.session_id == session_id).order_by(Conversation.id)
    return list((await db.execute(stmt)).scalars())


async def add_messages(
    db: AsyncSession, session_id: uuid.UUID, messages: list[dict], tool_results: Optional[list[dict]] = None
) -> None:
    """Append messages to the session. The caller commits.

    The session row is locked so that two turns saved at the same moment can't mix:
    a tool message must directly follow its tool_calls message. FOR NO KEY UPDATE
    (key_share) doesn't wait for inserts that only reference the session.
    """
    await db.execute(select(ChatSession.id).where(ChatSession.id == session_id).with_for_update(key_share=True))
    rows = [Conversation(session_id=session_id, message=message) for message in messages]
    rows[-1].tool_results = tool_results or None
    db.add_all(rows)
    await db.flush()


async def get_visible_messages(db: AsyncSession, session_id: uuid.UUID) -> Optional[list[dict]]:
    """What the user saw in the chat, or None for an unknown session."""
    if not await session_exists(db, session_id):
        return None

    stmt = select(Conversation).where(Conversation.session_id == session_id).order_by(Conversation.id)
    rows = (await db.execute(stmt)).scalars().all()
    statuses = await get_cancellation_statuses(db, session_id)

    visible = []
    for row in rows:
        message = row.message
        if message["role"] not in ("user", "assistant") or message.get("tool_calls"):
            continue
        tool_results = []
        for result in row.tool_results or []:
            data = result["data"]
            # The stored result says "pending"; the user may have decided since.
            if data.get("cancel_url") in statuses:
                data = {**data, "cancellation_status": statuses[data["cancel_url"]]}
            tool_results.append({**result, "data": data})
        visible.append({
            "id": row.id,
            "role": message["role"],
            "content": message["content"],
            "created_at": row.created_at.isoformat(),
            "tool_results": tool_results,
        })
    return visible
