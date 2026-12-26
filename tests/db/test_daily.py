"""
The daily job: new flights, gates and the demo booking. It deletes nothing and may run twice.
Run: python -m unittest tests.db.test_daily -v
"""
import asyncio
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, update

from app.db.daily import run_daily
from app.db.database import async_session
from app.db.seed import AIRPORTS, NUM_DAYS, ROUTES, route_active_on, seed_if_empty
from app.models import Airport, Booking, Flight
from app.services.booking_write_service import DEMO_PASSENGER, DEMO_PNR
from tests.db.base import PNR, DatabaseTestCase, calls, says

NOW = datetime(2027, 3, 1, 5, 0, tzinfo=UTC)  # 10:00 in Tashkent. New York changes its clocks on March 14.
DEMO_NAME = DEMO_PASSENGER["last_name"]


class DailyTestCase(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with async_session() as db:
            db.add_all([Airport(**a) for a in AIRPORTS if a["code"] not in ("TAS", "ICN")])
            await db.commit()

    async def run_at(self, now: datetime) -> dict:
        with patch("app.clock.now", return_value=now):
            return await self.run_job()

    async def run_job(self) -> dict:
        async with async_session() as db:
            result = await run_daily(db)
            await db.commit()
            return result

    async def rows(self, table: str) -> dict[int, tuple]:
        async with async_session() as db:
            return {row.id: tuple(row) for row in await db.execute(text(f"SELECT * FROM {table}"))}

    async def flights(self, *conditions) -> list[Flight]:
        async with async_session() as db:
            return list((await db.execute(select(Flight).where(*conditions).order_by(Flight.departure_time))).scalars())

    async def execute(self, statement):
        async with async_session() as db:
            await db.execute(statement)
            await db.commit()


class NewFlightsTest(DailyTestCase):
    async def test_every_route_has_its_flights_for_30_days(self):
        await self.run_at(NOW)
        days = [date(2027, 3, 1) + timedelta(days=n) for n in range(NUM_DAYS)]
        expected = Counter({r["flight_number"]: sum(route_active_on(r, d) for d in days) for r in ROUTES})
        for route in ROUTES:  # left before 10:00 in Tashkent on the first day
            left = datetime.combine(days[0], route["departure"], ZoneInfo(self.timezone(route))) <= NOW
            expected[route["flight_number"]] -= left and route_active_on(route, days[0])
        found = Counter(f.flight_number for f in await self.flights(Flight.service_date >= days[0]))
        self.assertEqual(found, expected)

    def timezone(self, route: dict) -> str:
        return next(a["timezone"] for a in AIRPORTS if a["code"] == route["origin"])

    async def test_a_second_run_changes_nothing(self):
        await self.run_at(NOW)
        before = [await self.rows(t) for t in ("flights", "bookings", "passengers")]
        result = await self.run_at(NOW + timedelta(minutes=5))
        self.assertEqual(result, {"flights_added": 0, "gates_assigned": 0, "demo_booking": "unchanged"})
        self.assertEqual([await self.rows(t) for t in ("flights", "bookings", "passengers")], before)

    async def test_later_runs_only_add(self):
        await self.run_at(NOW)
        await self.execute(update(Flight).values(economy_price=999, economy_seats=7, gate="A1"))
        before = await self.rows("flights")
        for days in (1, 5):  # the job didn't run for four days in between
            await self.run_at(NOW + timedelta(days=days))
        after = await self.rows("flights")
        self.assertEqual({i: after[i] for i in before}, before)
        new = await self.flights(Flight.id.not_in(before))
        self.assertEqual({f.service_date for f in new}, {date(2027, 3, 31) + timedelta(days=n) for n in range(5)})

    async def test_a_flight_delayed_past_midnight_is_not_added_again(self):
        await self.run_at(NOW)
        flight = (await self.flights(Flight.flight_number == "QS-101", Flight.service_date == date(2027, 3, 10)))[0]
        await self.execute(update(Flight).where(Flight.id == flight.id).values(
            departure_time=flight.departure_time + timedelta(hours=3), status="delayed",  # 22:00 -> 01:00
        ))
        self.assertEqual((await self.run_at(NOW))["flights_added"], 0)

    async def test_local_times_stay_when_the_clocks_change(self):
        with patch("app.db.seed.DELAY_PROBABILITY", 0):
            await self.run_at(NOW)
        flights = await self.flights(Flight.flight_number == "QS-702")  # from New York
        self.assertEqual({f.departure_time.astimezone(ZoneInfo("America/New_York")).hour for f in flights}, {22})
        self.assertEqual(len({f.departure_time.astimezone(UTC).hour for f in flights}), 2)
        self.assertEqual({f.arrival_time - f.departure_time for f in flights}, {timedelta(hours=12, minutes=30)})

    async def test_gates_two_days_before(self):
        await self.run_at(NOW)
        for now in (NOW, NOW + timedelta(days=3)):
            await self.run_at(now)
            soon = Flight.departure_time <= now + timedelta(hours=48)
            self.assertTrue(all(f.gate for f in await self.flights(Flight.departure_time > now, soon)))
            self.assertFalse(any(f.gate for f in await self.flights(~soon)))

    async def test_an_empty_database_is_an_error(self):
        await self.execute(text("TRUNCATE airports CASCADE"))
        with self.assertRaises(SystemExit):
            await self.run_at(NOW)

    async def test_two_runs_at_the_same_moment(self):
        with patch("app.clock.now", return_value=NOW):  # once: two patches would undo each other
            results = await asyncio.gather(self.run_job(), self.run_job())
        self.assertEqual(sorted(r["demo_booking"] for r in results), ["renewed", "unchanged"])
        self.assertIn(0, [r["flights_added"] for r in results])


class SeedIfEmptyTest(DailyTestCase):
    async def test_it_never_deletes_data(self):
        before = [await self.rows(t) for t in ("flights", "bookings", "passengers")]
        await seed_if_empty()
        self.assertEqual([await self.rows(t) for t in ("flights", "bookings", "passengers")], before)

    async def test_an_empty_database_gets_data(self):
        await self.execute(text("TRUNCATE airports CASCADE"))
        await seed_if_empty()
        self.assertGreater(len(await self.rows("flights")), 300)


class DemoBookingTest(DailyTestCase):
    async def demo(self) -> Booking:
        async with async_session() as db:
            return (await db.execute(select(Booking).where(Booking.pnr_code == DEMO_PNR))).scalar_one()

    async def open(self) -> tuple[str, dict]:
        """A visitor opens it in a new chat, as the README says."""
        lookup = calls("get_booking", pnr_code=DEMO_PNR, last_name=DEMO_NAME)
        chat = (await self.send(f"{DEMO_PNR}, {DEMO_NAME}", lookup, says("Here"))).json()
        return chat["session_id"], chat["tool_results"][0]["data"]

    async def ask_to_cancel(self, session_id: str) -> dict:
        request = calls("request_cancellation", pnr_code=DEMO_PNR)
        return (await self.send("Cancel it", request, says("Ok"), session_id=session_id)).json()["tool_results"][0]["data"]

    async def press_cancel(self, session_id: str, request: dict):
        return await self.http.post(
            f"/api/chat/cancellations/{request['cancel_url'].removeprefix('/cancel/')}/confirm",
            json={"expected_refund": request["refund_amount"]}, headers={"X-Session-ID": session_id},
        )

    async def seats_taken(self) -> int:
        """In economy, on the flights that the job added."""
        async with async_session() as db:
            seats = "CASE WHEN aircraft IN ('Boeing 787-8', 'Boeing 767-300') THEN 150 ELSE 180 END - economy_seats"
            return (await db.execute(text(f"SELECT sum({seats}) FROM flights"))).scalar_one()

    async def test_everyone_can_open_and_cancel_it_and_the_next_run_renews_it(self):
        self.assertEqual((await self.run_job())["demo_booking"], "renewed")
        for _ in range(2):  # two visitors, with a run after each
            session_id, booking = await self.open()
            self.assertEqual((booking["status"], booking["flight"]["flight_number"]), ("confirmed", "QS-101"))
            request = await self.ask_to_cancel(session_id)
            self.assertEqual(request["refund_amount"], 450)  # all of it
            self.assertEqual((await self.press_cancel(session_id, request)).json()["status"], "cancelled")
            self.assertEqual((await self.open())[1]["status"], "cancelled")
            self.assertEqual(await self.seats_taken(), 0)
            self.assertEqual((await self.run_job())["demo_booking"], "renewed")
            self.assertEqual(await self.seats_taken(), 1)
        demo = await self.demo()
        self.assertEqual((demo.status, demo.cancelled_at), ("confirmed", None))
        self.assertEqual(await self.booking_status(), "confirmed")  # the other booking

    async def test_it_moves_before_the_refund_drops(self):
        await self.run_job()
        first, now = await self.demo(), datetime.now(UTC)
        self.assertEqual((await self.run_at(now + timedelta(days=5)))["demo_booking"], "unchanged")
        self.assertEqual((await self.run_at(now + timedelta(days=7)))["demo_booking"], "renewed")
        second = await self.demo()
        self.assertEqual(second.id, first.id)
        self.assertNotEqual(second.flight_id, first.flight_id)
        self.assertEqual(await self.seats_taken(), 1)  # the first flight got its seat back

    async def test_an_open_cancellation_page_does_not_cancel_the_new_flight(self):
        await self.run_job()
        session_id, _ = await self.open()
        request = await self.ask_to_cancel(session_id)
        await self.execute(update(Flight).where(Flight.id == (await self.demo()).flight_id).values(status="cancelled"))
        self.assertEqual((await self.run_job())["demo_booking"], "renewed")
        self.assertEqual((await self.press_cancel(session_id, request)).status_code, 410)
        self.assertEqual((await self.demo()).status, "confirmed")

    async def test_the_name_is_still_needed(self):
        await self.run_job()
        for name in ("Demo", "Valiyev"):
            lookup = calls("get_booking", pnr_code=DEMO_PNR, last_name=name)
            data = (await self.send(f"{DEMO_PNR} {name}", lookup, says("No"))).json()["tool_results"][0]["data"]
            self.assertNotIn("passenger", data)

    async def test_nobody_elses_booking_is_listed_with_it(self):
        await self.run_job()
        session_id, _ = await self.open()
        chat = await self.send("All my bookings", calls("get_passenger_bookings"), says("Ok"), session_id=session_id)
        self.assertIn(DEMO_PNR, chat.text)
        self.assertNotIn(PNR, chat.text)
