"""The only code that changes bookings. Called by the buttons on the site's pages.

Nothing under app/agent may import this module, directly or through another service.
tests/db/test_cancellation.py checks that.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PendingCancellation
from app.services.booking_service import get_cancellation_error, get_refund, load_booking
from app.services.conversation_service import add_messages


class CancellationRefused(Exception):
    """The button press can't be carried out. `detail` is safe to show to the user."""

    def __init__(self, status_code: int, detail: str, refund_amount: Optional[Decimal] = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.refund_amount = refund_amount  # the new amount, when it changed


async def answer_cancellation(
    db: AsyncSession, cancellation_id: uuid.UUID, session_id: uuid.UUID, confirmed: bool, expected_refund: Decimal
) -> None:
    """Carry out "Cancel my booking" or "Keep booking". The caller commits.

    `expected_refund` is what the page showed. It is only compared, never paid out.
    A request that was already answered is left as it is, so a second press shows
    the first result.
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
        return
    if pending.expires_at <= datetime.now(UTC):
        raise CancellationRefused(410, "This request has expired. Please ask the assistant again.")

    if confirmed:
        booking = await load_booking(db, pending.pnr_code, lock=True)
        error = get_cancellation_error(booking)
        if error:
            raise CancellationRefused(409, error)
        refund = get_refund(booking)
        if refund != expected_refund:
            raise CancellationRefused(409, "The refund has changed. Please check the new amount.", refund)

        booking.status = "cancelled"
        booking.cancelled_at = datetime.now(UTC)
        pending.status = "cancelled"
        pending.refund_amount = refund
        outcome = f"Booking {pending.pnr_code} is now cancelled. Refund: {refund} USD."
    else:
        pending.status = "kept"
        outcome = f"The user chose to keep booking {pending.pnr_code}. It was not cancelled."

    # Only the server can write a system message, so the model can trust this one.
    await add_messages(db, session_id, [{"role": "system", "content": f"[Cancellation update] {outcome}"}])
