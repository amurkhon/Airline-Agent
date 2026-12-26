"""What a new booking would be and cost. Nothing here writes, so the agent may use it."""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.models import Flight
from app.services.flight_service import find_flight, flight_search_dict, search_flights

FARE_CLASSES = ("economy", "business")
MAX_PASSENGERS = 9


def seats_left(flight: Flight, fare_class: str) -> int:
    return flight.business_seats if fare_class == "business" else flight.economy_seats


def get_total_price(flight: Flight, fare_class: str, passengers: int) -> Decimal:
    """The only place that prices a new booking."""
    return (flight.business_price if fare_class == "business" else flight.economy_price) * passengers


def get_offer_error(flight: Optional[Flight], fare_class: str, passengers: int) -> Optional[str]:
    """Why this can't be booked, or None if it can. Safe to show to the user."""
    if flight is None:
        return "There is no such flight on that date"
    if flight.status not in ("scheduled", "delayed") or flight.departure_time <= clock.now():
        return "This flight can't be booked any more"
    if (flight.business_price if fare_class == "business" else flight.economy_price) is None:
        return "This class isn't sold on this flight"
    left = seats_left(flight, fare_class)
    if left < passengers:
        return f"Not enough seats: {left} left in {fare_class}"
    return None


async def find_bookable_flights(
    db: AsyncSession, day: date, flight_number: Optional[str], origin: Optional[str], destination: Optional[str]
) -> list[dict]:
    """Flights on `day` for the booking page, by flight number or by route."""
    if flight_number:
        flight = await find_flight(db, flight_number, day)
        flights = [flight_search_dict(flight)] if flight else []
    else:
        flights = await search_flights(db, origin, destination, day.isoformat())
    now = clock.now()
    return [
        f for f in flights
        if f["status"] in ("scheduled", "delayed") and datetime.fromisoformat(f["departure_time"]) > now
    ]
