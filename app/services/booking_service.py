"""Business logic for looking up bookings. Changing them is in booking_write_service.py."""

import uuid
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import clock
from app.models import Booking, Flight, Passenger, VerifiedBooking


def _local_departure(flight: Flight):
    return flight.departure_time.astimezone(ZoneInfo(flight.origin_airport.timezone))


def _local_arrival(flight: Flight):
    return flight.arrival_time.astimezone(ZoneInfo(flight.destination_airport.timezone))


def flight_to_dict(flight: Flight) -> dict:
    return {
        "flight_number": flight.flight_number,
        "origin": flight.origin,
        "origin_city": flight.origin_airport.city,
        "destination": flight.destination,
        "destination_city": flight.destination_airport.city,
        "departure_time": _local_departure(flight).isoformat(),
        "arrival_time": _local_arrival(flight).isoformat(),
        "status": flight.current_status,
    }


def passenger_names(booking: Booking) -> list[str]:
    return [f"{p.first_name} {p.last_name}" for p in (booking.passenger, *booking.other_passengers)]


async def load_booking(db: AsyncSession, pnr_code: str, lock: bool = False) -> Optional[Booking]:
    """The booking with its passenger, flight and airports. `lock` is for changing it."""
    stmt = (
        select(Booking)
        .where(Booking.pnr_code == pnr_code)
        .options(
            selectinload(Booking.passenger),
            selectinload(Booking.other_passengers),
            selectinload(Booking.flight).selectinload(Flight.origin_airport),
            selectinload(Booking.flight).selectinload(Flight.destination_airport),
        )
        .execution_options(populate_existing=True)
    )
    if lock:
        # Two confirmations can't both see "confirmed". key_share: don't wait for
        # rows that only reference the booking.
        stmt = stmt.with_for_update(key_share=True)
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_booking(db: AsyncSession, pnr_code: str) -> Optional[dict]:
    booking = await load_booking(db, pnr_code.strip().upper())
    if booking is None:
        return None

    return {
        "pnr_code": booking.pnr_code,
        "status": booking.status,
        "passenger": {
            "first_name": booking.passenger.first_name,
            "last_name": booking.passenger.last_name,
            # email and passport_no deliberately omitted: this dict reaches the
            # browser via /api/chat tool_results, and nothing downstream needs them.
        },
        "other_passengers": passenger_names(booking)[1:],
        "flight": flight_to_dict(booking.flight),
        "fare_class": booking.fare_class,
        "seat_number": booking.seat_number,
        "baggage_kg": booking.baggage_kg,
        "total_price": float(booking.total_price) if booking.total_price is not None else None,
        "booked_at": booking.booked_at.isoformat(),
    }


def get_cancellation_error(booking: Optional[Booking]) -> Optional[str]:
    """Why this booking can't be cancelled, or None if it can."""
    if booking is None:
        return "Booking not found"
    if booking.status == "cancelled":
        return "Booking is already cancelled"
    if booking.flight.departure_time <= clock.now():
        return "Cannot cancel — flight has already departed"
    return None


# (time left before departure, percent refunded per fare class), the longest time first.
# The passenger reads the same table in docs/policies/refunds-and-changes.md: change both together.
REFUND_RULES = (
    (timedelta(hours=72), {"economy": 100, "business": 100}),
    (timedelta(hours=24), {"economy": 50, "business": 80}),
    (timedelta(0), {"economy": 0, "business": 50}),
)


def get_refund(booking: Booking, now: Optional[datetime] = None) -> Decimal:
    """What the passenger gets back for cancelling now. The only place with refund rules."""
    price = booking.total_price or Decimal(0)
    if booking.flight.status == "cancelled":  # by the airline
        return price
    time_left = booking.flight.departure_time - (now or clock.now())
    percent = next((rule[booking.fare_class] for at_least, rule in REFUND_RULES if time_left >= at_least), 0)
    return (price * percent / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _booking_summary(booking: Booking) -> dict:
    return {
        "pnr_code": booking.pnr_code,
        "flight_number": booking.flight.flight_number,
        "origin": booking.flight.origin,
        "destination": booking.flight.destination,
        "departure_time": _local_departure(booking.flight).isoformat(),
        "fare_class": booking.fare_class,
        "status": booking.status,
    }


async def get_verified_passenger_bookings(db: AsyncSession, session_id: uuid.UUID) -> list[dict]:
    """All bookings of the passengers whose PNR and last name were checked in this session."""
    verified_passengers = (
        select(Booking.passenger_id)
        .join(VerifiedBooking, VerifiedBooking.booking_id == Booking.id)
        .where(VerifiedBooking.session_id == session_id)
    )
    stmt = (
        select(Booking)
        .where(Booking.passenger_id.in_(verified_passengers))
        .options(selectinload(Booking.flight).selectinload(Flight.origin_airport))
        .order_by(Booking.booked_at.desc())
    )
    return [_booking_summary(b) for b in (await db.execute(stmt)).scalars()]


async def get_passenger_bookings(
    db: AsyncSession, email: Optional[str] = None, passport_no: Optional[str] = None
) -> Optional[dict]:
    """For the debug route only: it doesn't check who is asking."""
    if not email and not passport_no:
        return None

    conditions = []
    if email:
        conditions.append(func.lower(Passenger.email) == email.strip().lower())
    if passport_no:
        conditions.append(func.upper(Passenger.passport_no) == passport_no.strip().upper())

    result = await db.execute(select(Passenger).where(or_(*conditions)))
    passenger = result.scalars().first()
    if passenger is None:
        return None

    stmt = (
        select(Booking)
        .where(Booking.passenger_id == passenger.id)
        .options(selectinload(Booking.flight).selectinload(Flight.origin_airport))
        .order_by(Booking.booked_at.desc())
    )
    result = await db.execute(stmt)
    bookings = result.scalars().all()

    return {
        "passenger": {
            "first_name": passenger.first_name,
            "last_name": passenger.last_name,
            "email": passenger.email,
        },
        "bookings": [_booking_summary(b) for b in bookings],
    }


if __name__ == "__main__":
    import asyncio

    async def test():
        from sqlalchemy import select as _select

        from app.db.database import async_session

        async with async_session() as db:
            result = await db.execute(_select(Booking.pnr_code).limit(1))
            sample_pnr = result.scalar_one_or_none()
            if sample_pnr is None:
                print("No bookings found — run `python -m app.db.seed` first.")
            else:
                booking = await get_booking(db, sample_pnr)
                print(f"Booking {sample_pnr}: {booking}")

    asyncio.run(test())
