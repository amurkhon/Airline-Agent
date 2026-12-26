"""Business logic for querying flight data."""

import re
from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import clock
from app.models import Airport, Flight


def _local_date(flight: Flight):
    """departure_time round-trips through Postgres as UTC, so convert to the
    origin airport's own timezone before reading off the calendar date."""
    return flight.departure_time.astimezone(ZoneInfo(flight.origin_airport.timezone)).date()

FLIGHT_NUMBER_RE = re.compile(r"^([A-Z]+)[\s-]*([0-9]+)$")


def _normalize_flight_number(flight_number: str) -> str:
    cleaned = flight_number.strip().upper()
    match = FLIGHT_NUMBER_RE.match(cleaned)
    if not match:
        return cleaned
    letters, digits = match.groups()
    return f"{letters}-{digits}"


def _local_departure(flight: Flight):
    return flight.departure_time.astimezone(ZoneInfo(flight.origin_airport.timezone))


def _local_arrival(flight: Flight):
    return flight.arrival_time.astimezone(ZoneInfo(flight.destination_airport.timezone))


def flight_search_dict(flight: Flight) -> dict:
    return {
        "flight_number": flight.flight_number,
        "origin": flight.origin,
        "origin_city": flight.origin_airport.city,
        "destination": flight.destination,
        "destination_city": flight.destination_airport.city,
        "departure_time": _local_departure(flight).isoformat(),
        "arrival_time": _local_arrival(flight).isoformat(),
        "aircraft": flight.aircraft,
        "status": flight.current_status,
        "economy_price": float(flight.economy_price) if flight.economy_price is not None else None,
        "business_price": float(flight.business_price) if flight.business_price is not None else None,
        "economy_seats": flight.economy_seats,
        "business_seats": flight.business_seats,
    }


def _flight_status_dict(flight: Flight) -> dict:
    return {
        "flight_number": flight.flight_number,
        "origin": flight.origin,
        "origin_city": flight.origin_airport.city,
        "destination": flight.destination,
        "destination_city": flight.destination_airport.city,
        "departure_time": _local_departure(flight).isoformat(),
        "arrival_time": _local_arrival(flight).isoformat(),
        "status": flight.current_status,
        "gate": flight.gate,
        "aircraft": flight.aircraft,
    }


MAX_SEARCH_RANGE_DAYS = 31


def _parse_search_date(value: str, field: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ValueError(f"Invalid {field} {value!r}: expected YYYY-MM-DD.") from None


async def search_flights(
    db: AsyncSession,
    origin: str,
    destination: str,
    date: str,
    date_to: Optional[str] = None,
) -> list[dict]:
    """Flights on `date`, or on every day from `date` through `date_to` (inclusive).

    Dates are matched against each flight's local departure date at its origin.
    Raises ValueError for a malformed date, a reversed range, or a range longer
    than MAX_SEARCH_RANGE_DAYS, so callers can report the problem instead of
    presenting it as "no flights".
    """
    origin = origin.strip().upper()
    destination = destination.strip().upper()
    start = _parse_search_date(date, "date")
    end = _parse_search_date(date_to, "date_to") if date_to else start
    if end < start:
        raise ValueError(f"date_to ({date_to}) is before date ({date}).")
    if (end - start).days + 1 > MAX_SEARCH_RANGE_DAYS:
        raise ValueError(f"Date range is too long: at most {MAX_SEARCH_RANGE_DAYS} days per search.")

    stmt = (
        select(Flight)
        .where(
            Flight.origin == origin,
            Flight.destination == destination,
            Flight.status != "cancelled",
        )
        .options(selectinload(Flight.origin_airport), selectinload(Flight.destination_airport))
        .order_by(Flight.departure_time)
    )
    result = await db.execute(stmt)
    flights = [f for f in result.scalars().all() if start <= _local_date(f) <= end]
    return [flight_search_dict(f) for f in flights]


async def find_flight(db: AsyncSession, flight_number: str, day: date, lock: bool = False) -> Optional[Flight]:
    """The flight with this number that leaves on `day`, local date at its origin. `lock` is for changing it."""
    stmt = (
        select(Flight)
        .where(Flight.flight_number == _normalize_flight_number(flight_number))
        .options(selectinload(Flight.origin_airport), selectinload(Flight.destination_airport))
    )
    flight = next((f for f in (await db.execute(stmt)).scalars() if _local_date(f) == day), None)
    if flight is None or not lock:
        return flight
    # key_share: don't wait for bookings that only reference the flight.
    locked = stmt.where(Flight.id == flight.id).with_for_update(key_share=True)
    return (await db.execute(locked.execution_options(populate_existing=True))).scalar_one_or_none()


async def get_flight_status(db: AsyncSession, flight_number: str, date: Optional[str] = None) -> Optional[dict]:
    normalized = _normalize_flight_number(flight_number)
    base = (
        select(Flight)
        .where(Flight.flight_number == normalized)
        .options(selectinload(Flight.origin_airport), selectinload(Flight.destination_airport))
    )

    if date is not None:
        try:
            target_date = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            return None
        result = await db.execute(base)
        flight = next((f for f in result.scalars().all() if _local_date(f) == target_date), None)
    else:
        now = clock.now()
        upcoming_stmt = base.where(Flight.departure_time >= now).order_by(Flight.departure_time.asc()).limit(1)
        result = await db.execute(upcoming_stmt)
        flight = result.scalar_one_or_none()
        if flight is None:
            past_stmt = base.where(Flight.departure_time < now).order_by(Flight.departure_time.desc()).limit(1)
            result = await db.execute(past_stmt)
            flight = result.scalar_one_or_none()

    if flight is None:
        return None
    return _flight_status_dict(flight)


async def get_available_airports(db: AsyncSession) -> list[dict]:
    stmt = select(Airport).order_by(Airport.country, Airport.city)
    result = await db.execute(stmt)
    airports = result.scalars().all()
    return [{"code": a.code, "name": a.name, "city": a.city, "country": a.country} for a in airports]


if __name__ == "__main__":
    import asyncio
    from datetime import date, timedelta

    async def test():
        from app.db.database import async_session

        async with async_session() as db:
            search_date = (date.today() + timedelta(days=1)).isoformat()
            flights = await search_flights(db, "TAS", "ICN", search_date)
            print(f"Found {len(flights)} flights")
            for f in flights:
                print(f"  {f['flight_number']}: {f['departure_time']} - ${f['economy_price']}")

            status = await get_flight_status(db, "QS-101")
            print(f"\nFlight status: {status}")

            airports = await get_available_airports(db)
            print(f"\nAirports: {len(airports)}")

    asyncio.run(test())
