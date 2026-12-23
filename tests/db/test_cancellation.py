"""
Cancelling a booking: the model asks, only the button cancels.
Run: python -m unittest tests.db.test_cancellation -v
"""
import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.db.database import async_session
from app.models import Booking, Flight, PendingCancellation
from tests.db.base import LAST_NAME, PNR, DatabaseTestCase, calls, says


class CancellationTest(DatabaseTestCase):
    async def ask(self, **body) -> tuple[str, str]:
        """The user asks to cancel. Returns the session ID and the cancellation ID."""
        chat = await self.look_up_and_cancel(**body)
        return chat["session_id"], chat["tool_results"][1]["data"]["cancellation_id"]

    async def look_up_and_cancel(self, **body) -> dict:
        response = await self.send(
            f"Cancel {PNR}, {LAST_NAME}", calls("get_booking", pnr_code=PNR, last_name=LAST_NAME),
            calls("cancel_booking", pnr_code=PNR.lower()), says("Press"), **body,
        )
        return response.json()

    async def press(self, button: str, session_id: str, cancellation_id: str):
        return await self.http.post(
            f"/api/chat/cancellations/{cancellation_id}/{button}", headers={"X-Session-ID": session_id}
        )

    async def shown_status(self, session_id: str) -> str:
        response = await self.http.get("/api/chat/messages", headers={"X-Session-ID": session_id})
        return response.json()["messages"][1]["tool_results"][1]["data"]["cancellation_status"]

    async def execute(self, statement):
        async with async_session() as db:
            await db.execute(statement)
            await db.commit()

    async def test_model_only_asks(self):
        data = (await self.look_up_and_cancel())["tool_results"][1]["data"]
        self.assertTrue(data["requires_confirmation"])
        self.assertEqual(data["booking"]["pnr_code"], PNR)
        self.assertEqual(await self.booking_status(), "confirmed")
        for_model = json.loads(self.requests[-1][-1]["content"])
        self.assertNotIn("cancellation_id", for_model)
        self.assertIn("NOT cancelled", for_model["note"])

    async def test_confirm_cancels_and_tells_the_model(self):
        session_id, cancellation_id = await self.ask()
        response = await self.press("confirm", session_id, cancellation_id)
        self.assertEqual(response.json(), {"status": "cancelled", "pnr_code": PNR, "refund_amount": 450.0})
        self.assertEqual(await self.booking_status(), "cancelled")
        self.assertEqual(await self.shown_status(session_id), "cancelled")
        await self.send("Is it done?", says("Yes"), session_id=session_id)
        self.assertEqual(self.requests[-1][-2]["role"], "system")
        self.assertIn(f"{PNR} is now cancelled", self.requests[-1][-2]["content"])

    async def test_decline_keeps_the_booking_and_uses_up_the_request(self):
        session_id, cancellation_id = await self.ask()
        self.assertEqual((await self.press("decline", session_id, cancellation_id)).json()["status"], "kept")
        self.assertEqual((await self.press("confirm", session_id, cancellation_id)).status_code, 409)
        self.assertEqual(await self.booking_status(), "confirmed")
        self.assertEqual(await self.shown_status(session_id), "kept")

    async def test_reused_confirmation_is_refused(self):
        ids = await self.ask()
        await self.press("confirm", *ids)
        self.assertEqual((await self.press("confirm", *ids)).status_code, 409)

    async def test_expired_confirmation_is_refused(self):
        session_id, cancellation_id = await self.ask()
        await self.execute(update(PendingCancellation).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        self.assertEqual((await self.press("confirm", session_id, cancellation_id)).status_code, 410)
        self.assertEqual(await self.booking_status(), "confirmed")
        self.assertEqual(await self.shown_status(session_id), "expired")

    async def test_other_or_missing_session_is_refused(self):
        _, cancellation_id = await self.ask()
        other = (await self.send("Hello", says("Hi"))).json()["session_id"]
        self.assertEqual((await self.press("confirm", other, cancellation_id)).status_code, 404)
        self.assertEqual((await self.press("confirm", str(uuid.uuid4()), cancellation_id)).status_code, 404)
        self.assertEqual((await self.http.post(f"/api/chat/cancellations/{cancellation_id}/confirm")).status_code, 422)
        self.assertEqual(await self.booking_status(), "confirmed")

    async def test_two_clicks_at_the_same_moment_cancel_once(self):
        ids = await self.ask()
        responses = await asyncio.gather(*[self.press("confirm", *ids) for _ in range(5)])
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409, 409, 409, 409])

    async def test_two_sessions_at_the_same_moment_cancel_once(self):
        first, second = await self.ask(), await self.ask()
        responses = await asyncio.gather(self.press("confirm", *first), self.press("confirm", *second))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])

    async def test_asking_again_expires_the_older_buttons(self):
        session_id, old = await self.ask()
        _, new = await self.ask(session_id=session_id)
        self.assertEqual((await self.press("confirm", session_id, old)).status_code, 410)
        self.assertEqual((await self.press("confirm", session_id, new)).status_code, 200)

    async def test_flight_that_left_after_asking_is_refused(self):
        ids = await self.ask()
        await self.execute(update(Flight).values(departure_time=datetime.now(UTC) - timedelta(minutes=1)))
        self.assertEqual((await self.press("confirm", *ids)).status_code, 409)
        self.assertEqual(await self.booking_status(), "confirmed")

    async def test_no_buttons_when_the_booking_cannot_be_cancelled(self):
        await self.execute(update(Booking).values(status="cancelled"))
        data = (await self.look_up_and_cancel())["tool_results"][1]["data"]
        self.assertNotIn("cancellation_id", data)
        self.assertEqual(data["error"], "Booking is already cancelled")
