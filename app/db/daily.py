"""Keeps the demo alive as time goes by: new flights, gates and the demo booking.

Run as: python -m app.db.daily

Run it at least once a day. It deletes nothing and may run at any time, also twice.
"""

import asyncio
import random
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.db.database import async_session, engine, short_engine
from app.db.seed import GATE_WINDOW, GATES, NUM_DAYS, ROUTES, flight_values, route_active_on
from app.models import Airport, Flight
from app.services.booking_write_service import renew_demo_booking


async def add_missing_flights(db: AsyncSession) -> int:
    """Fill the next NUM_DAYS days of every route. Flights that exist aren't touched, not even their price."""
    timezones = dict((await db.execute(select(Airport.code, Airport.timezone))).all())
    if not timezones:
        raise SystemExit("The database has no airports. Run `python -m app.db.seed` first.")

    now = clock.now()
    flights = []
    for route in ROUTES:
        timezone = ZoneInfo(timezones[route["origin"]])
        today = now.astimezone(timezone).date()
        for day in (today + timedelta(days=n) for n in range(NUM_DAYS)):
            if route_active_on(route, day):
                flights.append(flight_values(route, day, timezone, now))
    flights = [f for f in flights if f["departure_time"] > now]

    # service_date, not the departure: a delay can move a flight past midnight.
    # If two runs add the same flight at once, the second one waits here for the first.
    stmt = insert(Flight).on_conflict_do_nothing(index_elements=["flight_number", "service_date"]).returning(Flight.id)
    return len((await db.execute(stmt, flights)).all())


async def assign_gates(db: AsyncSession) -> int:
    """A gate is known two days before the flight, as in the seed."""
    now = clock.now()
    stmt = select(Flight).where(
        Flight.gate.is_(None), Flight.departure_time > now, Flight.departure_time <= now + GATE_WINDOW
    )
    flights = (await db.execute(stmt)).scalars().all()
    for flight in flights:
        flight.gate = random.choice(GATES)
    return len(flights)


async def run_daily(db: AsyncSession) -> dict:
    """The caller commits."""
    return {
        "flights_added": await add_missing_flights(db),
        "gates_assigned": await assign_gates(db),
        "demo_booking": await renew_demo_booking(db),
    }


async def main() -> None:
    async with async_session() as db:
        result = await run_daily(db)
        await db.commit()
    print(result)
    await engine.dispose()
    await short_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
