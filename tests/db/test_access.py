"""
A booking opens only with its PNR and the passenger's last name, once per session.
Run: python -m unittest tests.db.test_access -v
"""
import asyncio
import uuid

import httpx
from sqlalchemy import text, update

from app.db.database import async_session
from app.main import app
from app.models import Passenger
from tests.db.base import LAST_NAME, PNR, DatabaseTestCase, calls, says


class AccessTest(DatabaseTestCase):
    async def look_up(self, typed: str, pnr: str = PNR, last_name: str | None = None, **body) -> tuple[str, dict]:
        """The user types `typed`; the model passes `last_name` on. Returns the session ID and the tool result."""
        arguments = {"pnr_code": pnr, "last_name": typed if last_name is None else last_name}
        chat = (await self.send(f"{pnr} {typed}", calls("get_booking", **arguments), says("ok"), **body)).json()
        return chat["session_id"], chat["tool_results"][0]["data"]

    async def tool(self, name: str, session_id: str | None = None, **arguments) -> dict:
        body = {"session_id": session_id} if session_id else {}
        return (await self.send("Please", calls(name, **arguments), says("ok"), **body)).json()["tool_results"][0]["data"]

    async def scalar(self, sql: str):
        async with async_session() as db:
            return (await db.execute(text(sql))).scalar_one()

    async def execute(self, statement):
        async with async_session() as db:
            await db.execute(statement)
            await db.commit()

    # Who may see a booking

    async def test_pnr_alone_shows_nothing(self):
        self.assertNotIn("passenger", await self.tool("get_booking", pnr_code=PNR))

    async def test_pnr_and_last_name_show_the_booking_without_email(self):
        _, data = await self.look_up(LAST_NAME)
        self.assertEqual(data["pnr_code"], PNR)
        self.assertEqual(data["passenger"], {"first_name": "Ali", "last_name": LAST_NAME})

    async def test_wrong_pnr_and_wrong_name_get_the_same_answer(self):
        _, wrong_name = await self.look_up("Karimov")
        _, wrong_pnr = await self.look_up(LAST_NAME, pnr="NOSUCH")
        self.assertEqual(str(wrong_name).replace(PNR, "?"), str(wrong_pnr).replace("NOSUCH", "?"))

    async def test_email_or_passport_lists_nothing(self):
        self.assertNotIn(PNR, str(await self.tool("get_passenger_bookings", email="ali@example.com")))

    async def test_list_shows_only_what_this_session_verified(self):
        verified, _ = await self.look_up(LAST_NAME)
        self.assertIn(PNR, str(await self.tool("get_passenger_bookings", verified)))
        other = (await self.send("Hello", says("Hi"))).json()["session_id"]
        self.assertNotIn(PNR, str(await self.tool("get_passenger_bookings", other)))

    async def test_only_the_verified_session_can_ask_to_cancel(self):
        verified, _ = await self.look_up(LAST_NAME)
        refused = await self.tool("request_cancellation", pnr_code=PNR)
        self.assertNotIn("cancel_url", refused)
        self.assertEqual(await self.scalar("SELECT count(*) FROM pending_cancellations"), 0)
        # The refusal must not tell whether the PNR exists.
        self.assertEqual(refused, await self.tool("request_cancellation", pnr_code="NOSUCH"))
        self.assertIn("cancel_url", await self.tool("request_cancellation", verified, pnr_code=PNR))

    # The name is always as in the passport

    async def test_case_spaces_and_hyphens_do_not_matter(self):
        await self.execute(update(Passenger).values(last_name="Al-Rashid"))
        for typed in ("al-rashid", "AL RASHID", "AlRashid"):
            self.assertEqual((await self.look_up(typed))[1].get("pnr_code"), PNR, typed)

    async def test_other_scripts_are_not_looked_up_and_not_counted(self):
        session_id, _ = await self.look_up("Валиев")
        for typed in ("발리예프", "Валиев") * 5:
            _, data = await self.look_up(typed, session_id=session_id)
            self.assertIn("passport", data["error"])
        self.assertEqual((await self.look_up(LAST_NAME, session_id=session_id))[1].get("pnr_code"), PNR)

    async def test_name_the_model_transliterated_is_refused_and_not_counted(self):
        session_id, data = await self.look_up("Валиев", last_name=LAST_NAME)
        self.assertIn("passport", data["error"])
        self.assertEqual(await self.scalar("SELECT count(*) FROM failed_lookups"), 0)
        # The name may come from an earlier message of the same session.
        await self.send(f"My name is {LAST_NAME}", says("ok"), session_id=session_id)
        self.assertIn("passenger", await self.tool("get_booking", session_id, pnr_code=PNR, last_name=LAST_NAME))

    async def test_word_the_model_took_for_a_name_is_refused_and_not_counted(self):
        # Seen with the real model: it cut "QO" out of the PNR QS38QO, or sent an empty name.
        for name in ("EST", "T", "", None):
            data = await self.tool("get_booking", pnr_code=PNR, last_name=name)
            self.assertIn("passport", data["error"])
        await self.look_up(f"{PNR} bronim", last_name="EST")
        self.assertEqual(await self.scalar("SELECT count(*) FROM failed_lookups"), 0)

    async def test_suffix_after_the_name_is_fine(self):
        _, data = await self.look_up(f"men {LAST_NAME}man", last_name=LAST_NAME)
        self.assertEqual(data["pnr_code"], PNR)

    # Guessing is limited

    async def test_five_wrong_tries_block_the_session(self):
        session_id, _ = await self.look_up("Wrong")
        for _ in range(4):
            await self.look_up("Wrong", session_id=session_id)
        _, data = await self.look_up(LAST_NAME, session_id=session_id)
        self.assertIn("Too many", data["error"])
        self.assertIn("passenger", (await self.look_up(LAST_NAME))[1])  # another session, same IP

        await self.execute(text("UPDATE failed_lookups SET created_at = created_at - interval '61 minutes'"))
        self.assertIn("passenger", (await self.look_up(LAST_NAME, session_id=session_id))[1])

    async def test_twenty_wrong_tries_block_the_ip(self):
        for _ in range(20):
            await self.look_up("Wrong")
        self.assertIn("Too many", (await self.look_up(LAST_NAME))[1]["error"])
        transport = httpx.ASGITransport(app=app, client=("10.0.0.2", 1))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as self.http:
            self.assertIn("passenger", (await self.look_up(LAST_NAME))[1])

    async def test_verified_booking_stays_open_when_blocked(self):
        session_id, _ = await self.look_up(LAST_NAME)
        for _ in range(6):
            await self.look_up("Wrong", pnr="NOSUCH", session_id=session_id)
        self.assertIn("passenger", (await self.look_up(LAST_NAME, session_id=session_id))[1])

    async def test_a_failed_turn_still_counts(self):
        arguments = {"pnr_code": PNR, "last_name": "Wrong"}
        response = await self.send("Wrong", calls("get_booking", **arguments), RuntimeError("OpenAI is down"))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(await self.scalar("SELECT count(*) FROM failed_lookups"), 1)

    async def test_parallel_guesses_cannot_pass_the_limit(self):
        from app.services.access_service import TooManyAttempts, check_booking_access

        session_id = uuid.uuid4()
        results = await asyncio.gather(
            *[check_booking_access(session_id, "10.0.0.3", PNR, "Wrong") for _ in range(12)], return_exceptions=True
        )
        self.assertEqual(results.count(None), 5)
        self.assertEqual(sum(isinstance(r, TooManyAttempts) for r in results), 7)
