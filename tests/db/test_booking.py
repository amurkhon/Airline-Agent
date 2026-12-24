"""
Booking a flight: the model prepares a link, only the button on the page books.
Run: python -m unittest tests.db.test_booking -v
"""
import asyncio
import json
import uuid
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, update

from app.db.database import async_session
from app.models import Flight, Passenger
from tests.db.base import PNR, DatabaseTestCase, calls, says

PEOPLE = [{"first_name": "Aziz", "last_name": "Karimov"}, {"first_name": "Malika", "last_name": "Al-Rashid"}]


class BookingTest(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        async with async_session() as db:
            departure = (await db.execute(select(Flight.departure_time))).scalar_one()
        self.day = str(departure.astimezone(ZoneInfo("Asia/Tashkent")).date())
        self.trip = {"flight_number": "QS-101", "date": self.day, "passengers": 2, "fare_class": "economy"}

    async def prepare(self, **changes) -> dict:
        """The model calls prepare_booking. Returns the whole chat response."""
        arguments = {k: v for k, v in {**self.trip, **changes}.items() if v is not None}
        return (await self.send("Book it", calls("prepare_booking", **arguments), says("Ready"))).json()

    async def prepared(self, **changes) -> dict:
        return (await self.prepare(**changes))["tool_results"][0]["data"]

    async def book(self, session_id: str | None = None, **changes):
        body = {
            "idempotency_key": str(uuid.uuid4()), "flight_number": "QS-101", "date": self.day,
            "fare_class": "economy", "passengers": PEOPLE, "expected_total": 900, **changes,
        }
        return await self.http.post(
            "/api/booking", json=body, headers={"X-Session-ID": session_id} if session_id else {}
        )

    async def execute(self, statement):
        async with async_session() as db:
            await db.execute(statement)
            await db.commit()

    async def scalar(self, sql: str):
        async with async_session() as db:
            return (await db.execute(text(sql))).scalar_one()

    async def everything(self) -> dict:
        names = ("bookings", "booking_passengers", "passengers", "flights", "pending_cancellations", "verified_bookings")
        async with async_session() as db:
            return {n: (await db.execute(text(f"SELECT * FROM {n} ORDER BY 1"))).all() for n in names}

    # The tool

    async def test_tool_returns_a_link_and_the_price_from_the_database(self):
        chat = await self.prepare()
        data = chat["tool_results"][0]["data"]
        self.assertEqual((data["total_price"], data["passengers"], data["fare_class"]), (900, 2, "economy"))
        url = urlsplit(data["booking_url"])
        self.assertEqual(url.path, "/booking")
        self.assertEqual(parse_qs(url.query), {k: [str(v)] for k, v in self.trip.items()})
        for_model = json.loads(self.requests[-1][-1]["content"])
        self.assertNotIn("booking_url", for_model)
        self.assertIn("Nothing is booked", for_model["note"])

    async def test_tool_changes_no_table(self):
        before = await self.everything()
        await self.prepare()
        self.assertEqual(await self.everything(), before)

    async def test_missing_details_give_no_link(self):
        for name in ("flight_number", "date", "passengers", "fare_class"):
            data = await self.prepared(**{name: None})
            self.assertNotIn("booking_url", data)
            self.assertEqual(data["missing"], [name])

    async def test_impossible_trips_give_no_link(self):
        for changes in (
            {"date": "2020-01-01"}, {"date": "tomorrow"}, {"flight_number": "QS-999"}, {"passengers": 0},
            {"passengers": 10}, {"passengers": "many"}, {"fare_class": "first"}, {"origin": "DXB"}, {"destination": "DXB"},
        ):
            data = await self.prepared(**changes)
            self.assertNotIn("booking_url", data, changes)
            self.assertIn("error", data, changes)

    async def test_full_or_cancelled_flight_gives_no_link(self):
        await self.execute(update(Flight).values(economy_seats=1))
        self.assertIn("error", await self.prepared())
        await self.execute(update(Flight).values(economy_seats=9, status="cancelled"))
        self.assertIn("error", await self.prepared())

    # The page

    async def test_page_finds_the_flight_by_number_or_by_route(self):
        for params in ({"flight_number": "QS-101"}, {"origin": "TAS", "destination": "ICN"}):
            response = await self.http.get("/api/booking/flights", params={**params, "date": self.day})
            self.assertEqual([f["flight_number"] for f in response.json()["flights"]], ["QS-101"])
            self.assertEqual(response.json()["flights"][0]["economy_price"], 450)
        self.assertEqual((await self.http.get("/api/booking/flights", params={"date": self.day})).status_code, 422)
        bad_date = {"flight_number": "QS-101", "date": "x"}
        self.assertEqual((await self.http.get("/api/booking/flights", params=bad_date)).status_code, 422)
        self.assertEqual(len((await self.http.get("/api/booking/airports")).json()["airports"]), 2)

    async def test_page_hides_flights_that_cannot_be_booked(self):
        await self.execute(update(Flight).values(status="cancelled"))
        response = await self.http.get("/api/booking/flights", params={"flight_number": "QS-101", "date": self.day})
        self.assertEqual(response.json()["flights"], [])

    # The final button

    async def test_confirm_books_for_everyone_and_takes_the_seats(self):
        response = await self.book()
        self.assertEqual(response.status_code, 201)
        booking = response.json()
        self.assertRegex(booking["pnr_code"], r"^QS[A-Z0-9]{4}$")
        self.assertEqual(booking["passengers"], ["Aziz Karimov", "Malika Al-Rashid"])
        self.assertEqual(booking["total_price"], 900)
        self.assertEqual(await self.scalar("SELECT economy_seats FROM flights"), 148)

    async def test_result_goes_to_the_chat_and_the_session_may_see_the_booking(self):
        session_id = (await self.prepare())["session_id"]
        pnr = (await self.book(session_id)).json()["pnr_code"]
        lookup = await self.send("Show it", calls("get_booking", pnr_code=pnr), says("Here"), session_id=session_id)
        self.assertIn(f"{pnr} was made", str(self.requests[-1]))
        data = lookup.json()["tool_results"][0]["data"]
        self.assertEqual((data["pnr_code"], data["other_passengers"]), (pnr, ["Malika Al-Rashid"]))

    async def test_any_passenger_opens_it_and_nobody_else(self):
        pnr = (await self.book()).json()["pnr_code"]
        for name, found in (("Karimov", True), ("Al-Rashid", True), ("Valiyev", False)):
            chat = (await self.send(name, calls("get_booking", pnr_code=pnr, last_name=name), says("ok"))).json()
            self.assertEqual("passenger" in chat["tool_results"][0]["data"], found, name)

    async def test_same_name_never_joins_an_existing_passenger(self):
        # Otherwise booking as "Ali Valiyev" would list the real Ali Valiyev's bookings.
        session_id = (await self.send("Hello", says("Hi"))).json()["session_id"]
        await self.book(session_id, passengers=[{"first_name": "Ali", "last_name": "Valiyev"}], expected_total=450)
        chat = await self.send("All my bookings", calls("get_passenger_bookings"), says("ok"), session_id=session_id)
        self.assertNotIn(PNR, chat.text)

    async def test_wrong_price_is_refused_and_the_right_one_returned(self):
        response = await self.book(expected_total=1)
        self.assertEqual((response.status_code, response.json()["total_price"]), (409, 900))
        await self.execute(update(Flight).values(economy_price=500))
        self.assertEqual((await self.book()).json()["total_price"], 1000)
        self.assertEqual((await self.book(expected_total=1000)).status_code, 201)

    async def test_two_users_want_the_last_seat(self):
        await self.execute(update(Flight).values(economy_seats=2))
        responses = await asyncio.gather(*[self.book() for _ in range(5)])
        self.assertEqual(sorted(r.status_code for r in responses), [201, 409, 409, 409, 409])
        self.assertEqual(await self.scalar("SELECT economy_seats FROM flights"), 0)

    async def test_double_click_books_once(self):
        key = str(uuid.uuid4())
        responses = await asyncio.gather(*[self.book(idempotency_key=key) for _ in range(5)])
        self.assertEqual(len({r.json()["pnr_code"] for r in responses}), 1)
        self.assertEqual((await self.book(idempotency_key=key)).json(), responses[0].json())
        self.assertEqual(await self.scalar("SELECT count(*) FROM bookings"), 2)  # with the one from the setup
        self.assertEqual(await self.scalar("SELECT economy_seats FROM flights"), 148)

    async def test_names_must_be_as_in_the_passport(self):
        for name in ("Каримов", "박", "", "  ", "K4rimov", "<b>", "-", "A" * 51):
            response = await self.book(passengers=[{"first_name": "Aziz", "last_name": name}], expected_total=450)
            self.assertEqual(response.status_code, 422, name)
        await self.book(passengers=[{"first_name": "Jan", "last_name": " van der Berg "}], expected_total=450)
        async with async_session() as db:
            self.assertIn("van der Berg", (await db.execute(select(Passenger.last_name))).scalars().all())

    async def test_impossible_requests_are_refused(self):
        for changes, status in (
            ({"passengers": []}, 422), ({"passengers": PEOPLE * 5}, 422), ({"fare_class": "first"}, 422),
            ({"flight_number": "QS-999"}, 409), ({"date": "2020-01-01"}, 409),
        ):
            self.assertEqual((await self.book(**changes)).status_code, status, changes)
        self.assertEqual(await self.scalar("SELECT count(*) FROM bookings"), 1)

    async def test_cancelling_gives_the_seats_back(self):
        session_id = (await self.send("Hello", says("Hi"))).json()["session_id"]
        pnr = (await self.book(session_id)).json()["pnr_code"]
        chat = await self.send("Cancel", calls("request_cancellation", pnr_code=pnr), says("ok"), session_id=session_id)
        path = f"/api/chat/cancellations/{chat.json()['tool_results'][0]['data']['cancel_url'].split('/')[-1]}"
        headers = {"X-Session-ID": session_id}
        page = (await self.http.get(path, headers=headers)).json()
        self.assertEqual((page["passengers"], page["refund_amount"]), (["Aziz Karimov", "Malika Al-Rashid"], 900))
        for _ in range(2):
            await self.http.post(f"{path}/confirm", headers=headers, json={"expected_refund": 900})
        self.assertEqual(await self.scalar("SELECT economy_seats FROM flights"), 150)
