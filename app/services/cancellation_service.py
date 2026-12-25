"""Preparing a cancellation. Nothing here changes a booking, so the agent may use it."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PendingCancellation
from app.services.access_service import is_verified
from app.services.booking_service import flight_to_dict, get_cancellation_error, get_refund, load_booking, passenger_names

CONFIRMATION_LIFETIME = timedelta(minutes=10)


async def request_cancellation(db: AsyncSession, session_id: uuid.UUID, pnr_code: str) -> dict:
    """Create a pending cancellation and the link to its page. The caller commits."""
    pnr_code = pnr_code.strip().upper()
    if not await is_verified(db, session_id, pnr_code):
        # The same answer whether or not the PNR exists.
        return {"success": False, "error": "Not checked in this chat yet. Call get_booking with the PNR and last name first."}
    booking = await load_booking(db, pnr_code)
    error = get_cancellation_error(booking)
    if error:
        return {"success": False, "error": error}

    now = datetime.now(UTC)
    # Only the newest request for a booking stays active.
    await db.execute(
        update(PendingCancellation)
        .where(
            PendingCancellation.session_id == session_id,
            PendingCancellation.pnr_code == pnr_code,
            PendingCancellation.status == "pending",
            PendingCancellation.expires_at > now,
        )
        .values(expires_at=now)
    )
    pending = PendingCancellation(
        id=uuid.uuid4(), session_id=session_id, pnr_code=pnr_code,
        refund_amount=get_refund(booking), expires_at=now + CONFIRMATION_LIFETIME,
    )
    db.add(pending)
    await db.flush()

    return {
        "requires_confirmation": True,
        "cancellation_status": "pending",
        "flight": flight_to_dict(booking.flight),
        "refund_amount": float(pending.refund_amount),
        "expires_at": pending.expires_at.isoformat(),
        "cancel_url": f"/cancel/{pending.id}",
    }


def _current_status(pending: PendingCancellation) -> str:
    if pending.status == "pending" and pending.expires_at <= datetime.now(UTC):
        return "expired"
    return pending.status


async def get_cancellation(db: AsyncSession, cancellation_id: uuid.UUID, session_id: uuid.UUID) -> Optional[dict]:
    """What the cancellation page shows, or None if the request isn't this session's."""
    stmt = select(PendingCancellation).where(
        PendingCancellation.id == cancellation_id, PendingCancellation.session_id == session_id
    )
    pending = (await db.execute(stmt)).scalar_one_or_none()
    if pending is None:
        return None

    booking = await load_booking(db, pending.pnr_code)
    # Until it is cancelled, show the refund the user would get now, not the one from the chat.
    refund = pending.refund_amount if pending.status == "cancelled" else get_refund(booking)
    return {
        "status": _current_status(pending),
        "flight": flight_to_dict(booking.flight),
        "passengers": passenger_names(booking),
        "refund_amount": float(refund),
        "expires_at": pending.expires_at.isoformat(),
    }


async def get_cancellation_updates(db: AsyncSession, session_id: uuid.UUID) -> dict[str, dict]:
    """What may have changed since the chat showed a request of the session, by its page link."""
    stmt = select(PendingCancellation).where(PendingCancellation.session_id == session_id)
    return {
        f"/cancel/{p.id}": {"cancellation_status": _current_status(p), "refund_amount": float(p.refund_amount)}
        for p in (await db.execute(stmt)).scalars()
    }
