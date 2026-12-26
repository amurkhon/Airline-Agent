"""
The status of a flight follows the clock: nobody updates it when the plane leaves.
Run: python -m unittest tests.db.test_flight_status -v
"""
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.db.database import async_session
from app.models import Flight
from app.services.booking_service import get_booking
from app.services.flight_service import get_flight_status, search_flights
from tests.db.base import PNR, DatabaseTestCase


class FlightStatusTest(DatabaseTestCase):
    async def statuses(self, hours_ago: float, stored: str = "scheduled") -> set[str]:
        """What search, status and booking say about the flight of 7 hours that left `hours_ago`."""
        departure = datetime.now(UTC) - timedelta(hours=hours_ago)
        async with async_session() as db:
            await db.execute(update(Flight).values(
                departure_time=departure, arrival_time=departure + timedelta(hours=7), status=stored,
            ))
            await db.commit()
            start, end = [(departure + timedelta(days=d)).date().isoformat() for d in (-1, 1)]
            found = await search_flights(db, "TAS", "ICN", start, end)
            return {
                (await get_flight_status(db, "QS-101"))["status"], (await get_booking(db, PNR))["flight"]["status"],
                *(f["status"] for f in found),
            }

    async def test_a_flight_that_left_is_not_scheduled(self):
        self.assertEqual(await self.statuses(hours_ago=-1), {"scheduled"})
        self.assertEqual(await self.statuses(hours_ago=-1, stored="delayed"), {"delayed"})
        self.assertEqual(await self.statuses(hours_ago=1), {"departed"})
        self.assertEqual(await self.statuses(hours_ago=1, stored="delayed"), {"departed"})
        self.assertEqual(await self.statuses(hours_ago=8), {"arrived"})

    async def test_a_cancelled_flight_never_leaves(self):
        self.assertEqual(await self.statuses(hours_ago=8, stored="cancelled"), {"cancelled"})
