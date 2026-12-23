"""Cancelling a booking in two steps: the assistant asks, the user's button press decides."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PendingCancellation
from app.services.access_service import is_verified
from app.services.booking_service import cancel_booking, get_booking, get_cancellation_error

CONFIRMATION_LIFETIME = timedelta(minutes=10)


class CancellationRefused(Exception):
    """The button press can't be carried out. `detail` is safe to show to the user."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def request_cancellation(db: AsyncSession, session_id: uuid.UUID, pnr_code: str) -> dict:
    """Create a pending cancellation. Doesn't touch the booking. The caller commits."""
    pnr_code = pnr_code.strip().upper()
    if not await is_verified(db, session_id, pnr_code):
        # The same answer whether or not the PNR exists.
        return {"success": False, "error": "Not checked in this chat yet. Call get_booking with the PNR and last name first."}
    error = await get_cancellation_error(db, pnr_code)
    if error:
        return {"success": False, "error": error}

    now = datetime.now(UTC)
    # Only the newest buttons for a booking stay active.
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
        id=uuid.uuid4(), session_id=session_id, pnr_code=pnr_code, expires_at=now + CONFIRMATION_LIFETIME
    )
    db.add(pending)
    await db.flush()

    return {
        "requires_confirmation": True,
        "cancellation_id": str(pending.id),
        "cancellation_status": "pending",
        "expires_at": pending.expires_at.isoformat(),
        "booking": await get_booking(db, pnr_code),
    }


async def resolve_cancellation(
    db: AsyncSession, cancellation_id: uuid.UUID, session_id: uuid.UUID, confirmed: bool
) -> dict:
    """Carry out the user's button press. The caller commits.

    Raises CancellationRefused when the request belongs to another session, was
    already used, has expired, or the booking can't be cancelled any more.
    """
    # The lock makes a second click wait here and then see the new status.
    stmt = (
        select(PendingCancellation)
        .where(PendingCancellation.id == cancellation_id, PendingCancellation.session_id == session_id)
        .with_for_update()
    )
    pending = (await db.execute(stmt)).scalar_one_or_none()
    if pending is None:
        raise CancellationRefused(404, "Cancellation request not found")
    if pending.status != "pending":
        raise CancellationRefused(409, "This cancellation request was already answered")
    if pending.expires_at <= datetime.now(UTC):
        raise CancellationRefused(410, "This cancellation request has expired. Please ask the assistant again.")

    if not confirmed:
        pending.status = "kept"
        return {"status": "kept", "pnr_code": pending.pnr_code, "refund_amount": None}

    result = await cancel_booking(db, pending.pnr_code)
    if not result["success"]:
        raise CancellationRefused(409, result["error"])
    pending.status = "cancelled"
    return {"status": "cancelled", "pnr_code": pending.pnr_code, "refund_amount": result["refund_amount"]}


async def get_cancellation_statuses(db: AsyncSession, session_id: uuid.UUID) -> dict[str, str]:
    """Current status of each request of the session: pending, cancelled, kept or expired."""
    stmt = select(PendingCancellation).where(PendingCancellation.session_id == session_id)
    now = datetime.now(UTC)
    return {
        str(p.id): "expired" if p.status == "pending" and p.expires_at <= now else p.status
        for p in (await db.execute(stmt)).scalars()
    }
