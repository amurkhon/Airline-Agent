"""The only code that changes bookings. Called by the buttons on the site's pages.

Nothing under app/agent may import this module, directly or through another service.
tests/db/test_cancellation.py checks that.
"""

import secrets
import string
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.models import Booking, BookingPassenger, Flight, Passenger, PendingCancellation
from app.services.access_service import mark_verified
from app.services.booking_offer_service import get_offer_error, get_total_price
from app.services.booking_service import (
    flight_to_dict, get_cancellation_error, get_refund, load_booking, passenger_names,
)
from app.services.conversation_service import add_messages, session_exists
from app.services.flight_service import find_flight
from app.services.limit_service import count_booking

# Anyone may open and cancel this booking: the README names it.
DEMO_PNR = "QSDEMO"
DEMO_PASSENGER = {"first_name": "Timur", "last_name": "Nazarov"}
DEMO_FLIGHT = "QS-101"
DEMO_DAYS_AHEAD = 10
DEMO_MIN_TIME_LEFT = timedelta(days=4)  # 72 hours for the full refund, and a day until the next run


class Refused(Exception):
    """The button press can't be carried out. `detail` and `extra` are safe to show to the user."""

    def __init__(self, status_code: int, detail: str, **extra):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.extra = extra  # e.g. the new amount, when it changed


def _take_seats(flight: Flight, fare_class: str, count: int) -> None:
    """The flight must be locked. A negative count gives seats back."""
    if fare_class == "business":
        flight.business_seats -= count
    else:
        flight.economy_seats -= count


async def _lock_flight(db: AsyncSession, flight_id: int) -> Flight:
    stmt = select(Flight).where(Flight.id == flight_id).with_for_update(key_share=True)
    return (await db.execute(stmt.execution_options(populate_existing=True))).scalar_one()


async def _new_pnr(db: AsyncSession) -> str:
    while True:
        code = "QS" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
        if (await db.execute(select(Booking.id).where(Booking.pnr_code == code))).first() is None:
            return code


async def create_booking(
    db: AsyncSession, *, idempotency_key: uuid.UUID, flight_number: str, day: date, fare_class: str,
    names: list[tuple[str, str]], expected_total: Decimal, session_id: Optional[uuid.UUID],
    client_ip: str,
) -> dict:
    """Carry out "Confirm booking". The caller commits.

    `expected_total` is what the page showed. It is only compared, never charged.
    A repeated request with the same key returns the first booking. Raises LimitReached
    after too many new bookings from one address.
    """
    # The lock makes a second click, or another buyer of the last seat, wait here.
    flight = await find_flight(db, flight_number, day, lock=True)

    stmt = select(Booking.pnr_code).where(Booking.idempotency_key == idempotency_key)
    pnr_code = (await db.execute(stmt)).scalar_one_or_none()
    if pnr_code is None:
        error = get_offer_error(flight, fare_class, len(names))
        if error:
            raise Refused(409, error)
        total = get_total_price(flight, fare_class, len(names))
        if total != expected_total:
            raise Refused(409, "The price has changed. Please check the new total.", total_price=float(total))

        await count_booking(db, client_ip)
        _take_seats(flight, fare_class, len(names))
        # Always new rows. Joining an existing passenger by name would open their other bookings.
        passengers = [Passenger(first_name=first, last_name=last) for first, last in names]
        db.add_all(passengers)
        await db.flush()
        pnr_code = await _new_pnr(db)
        booking = Booking(
            pnr_code=pnr_code, idempotency_key=idempotency_key, passenger_id=passengers[0].id, flight_id=flight.id,
            fare_class=fare_class, baggage_kg=40 if fare_class == "business" else 20, total_price=total,
        )
        db.add(booking)
        await db.flush()
        db.add_all([BookingPassenger(booking_id=booking.id, passenger_id=p.id) for p in passengers[1:]])
        await db.flush()

        if session_id is not None and await session_exists(db, session_id):
            await mark_verified(db, session_id, booking.id)
            await add_messages(db, session_id, [{"role": "system", "content": (
                f"[Booking update] Booking {pnr_code} was made by the user on the booking page: {flight.flight_number}, "
                f"{day}, {len(names)} passenger(s), {fare_class}, {total} USD."
            )}])

    booking = await load_booking(db, pnr_code)
    return {
        "pnr_code": pnr_code,
        "flight": flight_to_dict(booking.flight),
        "fare_class": booking.fare_class,
        "passengers": passenger_names(booking),
        "total_price": float(booking.total_price),
    }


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
        raise Refused(404, "Cancellation request not found")
    if pending.status != "pending":
        return
    if pending.expires_at <= clock.now():
        raise Refused(410, "This request has expired. Please ask the assistant again.")

    if confirmed:
        booking = await load_booking(db, pending.pnr_code, lock=True)
        error = get_cancellation_error(booking)
        if error:
            raise Refused(409, error)
        refund = get_refund(booking)
        if refund != expected_refund:
            raise Refused(409, "The refund has changed. Please check the new amount.", refund_amount=float(refund))

        booking.status = "cancelled"
        booking.cancelled_at = clock.now()
        flight = await _lock_flight(db, booking.flight_id)
        _take_seats(flight, booking.fare_class, -len(passenger_names(booking)))
        pending.status = "cancelled"
        pending.refund_amount = refund
        outcome = f"Booking {pending.pnr_code} is now cancelled. Refund: {refund} USD."
    else:
        pending.status = "kept"
        outcome = f"The user chose to keep booking {pending.pnr_code}. It was not cancelled."

    # Only the server can write a system message, so the model can trust this one (see _merge_system_messages).
    await add_messages(db, session_id, [{"role": "system", "content": f"[Cancellation update] {outcome}"}])


async def renew_demo_booking(db: AsyncSession) -> str:
    """Make the demo booking confirmed again, on a flight in the future. For app/db/daily.py. The caller commits.

    Only if a visitor cancelled it or its flight is near, so it doesn't change under those who look at it.
    """
    # In the order of answer_cancellation (request, booking, flight), or the two could wait for each other.
    requests = (await db.execute(
        select(PendingCancellation)
        .where(PendingCancellation.pnr_code == DEMO_PNR, PendingCancellation.status == "pending")
        .with_for_update()
    )).scalars().all()
    booking = await load_booking(db, DEMO_PNR, lock=True)
    now = clock.now()
    if (
        booking and booking.status == "confirmed" and booking.flight.status != "cancelled"
        and booking.flight.departure_time - now >= DEMO_MIN_TIME_LEFT
    ):
        return "unchanged"

    if booking is None:
        passenger = Passenger(**DEMO_PASSENGER)
        db.add(passenger)
        await db.flush()
        booking = Booking(pnr_code=DEMO_PNR, passenger_id=passenger.id, fare_class="economy", seat_number="12A")
    elif booking.status != "cancelled":  # cancelling has already given the seat back
        _take_seats(await _lock_flight(db, booking.flight_id), booking.fare_class, -1)

    flight = await _find_demo_flight(db)
    _take_seats(flight, booking.fare_class, 1)
    booking.flight_id = flight.id
    booking.status = "confirmed"
    booking.cancelled_at = None
    booking.booked_at = now
    booking.total_price = get_total_price(flight, booking.fare_class, 1)
    db.add(booking)  # only now: the queries above would store a new one without its flight
    for request in requests:  # their pages show the old flight
        request.expires_at = min(request.expires_at, now)
    await db.flush()
    return "renewed"


async def _find_demo_flight(db: AsyncSession) -> Flight:
    """A flight with a free seat, locked. Usually DEMO_DAYS_AHEAD from now."""
    for days in range(DEMO_DAYS_AHEAD, DEMO_DAYS_AHEAD + 10):
        flight = await find_flight(db, DEMO_FLIGHT, (clock.now() + timedelta(days=days)).date(), lock=True)
        if get_offer_error(flight, "economy", 1) is None:
            return flight
    raise RuntimeError(f"No {DEMO_FLIGHT} with a free seat for the demo booking")
