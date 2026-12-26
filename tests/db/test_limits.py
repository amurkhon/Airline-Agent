"""
Limits on requests and tokens, CORS, and what the log says about a request.
Run: python -m unittest tests.db.test_limits -v
"""
import asyncio
import json
import logging
import uuid
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, text

from app.config import settings
from app.db.database import async_session
from app.main import app
from app.models import Flight
from app.services.limit_service import LimitReached, start_chat_request
from tests.db.base import LAST_NAME, PNR, DatabaseTestCase, HangingStream, calls, says
from tests.fake_openai import chunk

SITE = "http://localhost:3000"


def usage(prompt: int, completion: int, cached: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        prompt_tokens=prompt, completion_tokens=completion,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
    )


class LimitsTestCase(DatabaseTestCase):
    def limit(self, **values):
        for name, value in values.items():
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def from_ip(self, ip: str) -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 1)), base_url="http://test")
        self.addAsyncCleanup(client.aclose)
        return client

    async def say(self, client=None, headers=None, path="/api/chat", **body) -> httpx.Response:
        """One message. The model answers if it is asked."""
        self.replies = [says("Hi")]
        return await (client or self.http).post(path, json={"message": "Hello", **body}, headers=headers)

    async def execute(self, sql: str):
        async with async_session() as db:
            result = await db.execute(text(sql))
            await db.commit()
            return result

    async def scalar(self, sql: str):
        return (await self.execute(sql)).scalar_one()


class ChatLimitTest(LimitsTestCase):
    async def test_over_the_session_limit_is_429_and_never_reaches_the_model(self):
        self.limit(CHAT_LIMIT_PER_SESSION=2)
        session_id = (await self.say()).json()["session_id"]
        self.assertEqual((await self.say(session_id=session_id)).status_code, 200)
        asked = len(self.requests)
        for path in ("/api/chat", "/api/chat/stream"):
            response = await self.say(path=path, session_id=session_id)
            self.assertEqual(response.status_code, 429, path)  # not a 200 with an error event
            self.assertIn("try again in", response.json()["detail"])
            self.assertTrue(0 < int(response.headers["retry-after"]) <= 3600)
        self.assertEqual(len(self.requests), asked)
        self.assertEqual((await self.say()).status_code, 200)  # another session

    async def test_over_the_ip_limit_and_an_hour_later(self):
        self.limit(CHAT_LIMIT_PER_IP=2)
        statuses = [(await self.say()).status_code for _ in range(4)]
        self.assertEqual(statuses, [200, 200, 429, 429])
        self.assertEqual((await self.say(self.from_ip("10.0.0.2"))).status_code, 200)
        # Refused requests don't make the wait longer.
        await self.execute("UPDATE request_usage SET created_at = created_at - interval '61 minutes'")
        self.assertEqual((await self.say()).status_code, 200)

    async def test_a_made_up_address_does_not_help(self):
        self.limit(CHAT_LIMIT_PER_IP=1)
        for proxies, header in ((0, "1.1.1.{}"), (1, "1.1.1.{}, 203.0.113.7")):  # a proxy adds the real one at the end
            with self.subTest(proxies=proxies), patch.object(settings, "TRUSTED_PROXIES", proxies):
                statuses = [(await self.say(headers={"X-Forwarded-For": header.format(i)})).status_code for i in range(3)]
                self.assertEqual(statuses, [200, 429, 429])

    async def test_users_behind_one_proxy_have_their_own_limit(self):
        self.limit(CHAT_LIMIT_PER_IP=1, TRUSTED_PROXIES=1)
        for ip in ("203.0.113.7", "203.0.113.8"):
            self.assertEqual((await self.say(headers={"X-Forwarded-For": ip})).status_code, 200)

    async def test_parallel_requests_cannot_pass_the_limit(self):
        self.limit(CHAT_LIMIT_PER_IP=1)
        for i in range(5):  # the first round only opens the connections, one after the other
            requests = [start_chat_request(f"10.0.1.{i}", None) for _ in range(6)]
            results = await asyncio.gather(*requests, return_exceptions=True)
            self.assertEqual(sum(isinstance(r, LimitReached) for r in results), 5)


class TokenLimitTest(LimitsTestCase):
    async def test_the_daily_limit_stops_everyone_until_the_next_day(self):
        self.limit(DAILY_TOKEN_LIMIT=1000)
        self.assertEqual((await self.send("Hello", says("Hi", usage(900, 100)))).status_code, 200)
        asked = len(self.requests)
        response = await self.say(self.from_ip("10.0.0.2"))
        self.assertEqual(response.status_code, 429)
        self.assertIn("tomorrow", response.json()["detail"])
        self.assertEqual(len(self.requests), asked)
        await self.execute("UPDATE request_usage SET created_at = created_at - interval '25 hours'")
        self.assertEqual((await self.say()).status_code, 200)

    async def saved(self) -> tuple:
        return tuple((await self.execute("SELECT input_tokens, output_tokens FROM request_usage ORDER BY id DESC")).first())

    async def test_every_call_of_a_turn_counts(self):
        lookup = calls("get_booking", pnr_code=PNR, last_name=LAST_NAME)
        lookup.chunks[-1].usage = usage(100, 10)
        await self.send(LAST_NAME, lookup, says("Here", usage(200, 20)))
        self.assertEqual(await self.saved(), (300, 30))

    async def test_a_failed_turn_counts(self):
        lookup = calls("get_booking", pnr_code=PNR, last_name=LAST_NAME)
        lookup.chunks[-1].usage = usage(100, 10)
        self.assertEqual((await self.send(LAST_NAME, lookup, RuntimeError("down"))).status_code, 500)
        self.assertEqual(await self.saved(), (100, 10))

    async def test_a_turn_the_user_left_counts(self):
        # Gemini sends the usage so far with every chunk.
        first = chunk("Hel")
        first.usage = usage(100, 1)
        await self.leave_after("Hel", HangingStream(first))
        self.assertEqual(await self.saved(), (100, 1))


class BookingLimitTest(LimitsTestCase):
    async def book(self, **changes) -> httpx.Response:
        async with async_session() as db:
            departure = (await db.execute(select(Flight.departure_time))).scalar_one()
        return await self.http.post("/api/booking", json={
            "idempotency_key": str(uuid.uuid4()), "flight_number": "QS-101",
            "date": str(departure.astimezone(ZoneInfo("Asia/Tashkent")).date()), "fare_class": "economy",
            "passengers": [{"first_name": "Aziz", "last_name": "Karimov"}], "expected_total": 450, **changes,
        })

    async def test_one_address_cannot_use_up_the_seats(self):
        self.limit(BOOKING_LIMIT_PER_IP=2)
        statuses = [(await self.book()).status_code for _ in range(4)]
        self.assertEqual(statuses, [201, 201, 429, 429])
        self.assertEqual(await self.scalar("SELECT economy_seats FROM flights"), 148)

    async def test_only_a_new_booking_counts(self):
        self.limit(BOOKING_LIMIT_PER_IP=2)
        for _ in range(3):
            self.assertEqual((await self.book(expected_total=1)).status_code, 409)
        key = str(uuid.uuid4())
        for _ in range(3):  # the same click again
            self.assertEqual((await self.book(idempotency_key=key)).status_code, 201)
        self.assertEqual((await self.book()).status_code, 201)
        self.assertEqual((await self.book(idempotency_key=key)).status_code, 201)
        self.assertEqual((await self.book()).status_code, 429)

    async def test_chat_messages_and_bookings_are_counted_apart(self):
        self.limit(BOOKING_LIMIT_PER_IP=1, CHAT_LIMIT_PER_IP=1)
        self.assertEqual((await self.say()).status_code, 200)
        self.assertEqual((await self.book()).status_code, 201)


class CorsTest(LimitsTestCase):
    async def test_only_the_site_may_read_the_answers(self):
        for origin, allowed in ((SITE, SITE), ("https://evil.example", None)):
            response = await self.http.get("/api/booking/airports", headers={"Origin": origin})
            self.assertEqual(response.headers.get("access-control-allow-origin"), allowed)
            asked_first = await self.http.options("/api/chat/stream", headers={
                "Origin": origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-session-id",
            })
            self.assertEqual(asked_first.status_code, 200 if allowed else 400)

    async def test_the_site_can_read_a_429(self):
        self.limit(CHAT_LIMIT_PER_IP=0)
        response = await self.say(headers={"Origin": SITE})
        self.assertEqual((response.status_code, response.headers["access-control-allow-origin"]), (429, SITE))


class RequestLogTest(LimitsTestCase):
    async def logged(self, request) -> tuple[list[dict], str]:
        """The request lines, and everything that was logged."""
        with self.assertLogs(level=logging.INFO) as logs:
            await request
        lines = [json.loads(r.getMessage()) for r in logs.records if r.name == "app.request"]
        return lines, "\n".join(logs.output)

    async def test_one_line_with_tools_tokens_cost_and_time(self):
        lookup = calls("get_booking", pnr_code=PNR, last_name=LAST_NAME)
        lookup.chunks[-1].usage = usage(1000, 100, cached=500)
        [line], _ = await self.logged(self.send(LAST_NAME, lookup, says("Here", usage(1000, 100))))
        self.assertEqual((line["method"], line["path"], line["status"]), ("POST", "/api/chat", 200))
        self.assertEqual((line["tools"], line["model_calls"]), (["get_booking"], 2))
        self.assertEqual((line["input_tokens"], line["cached_tokens"], line["output_tokens"]), (2000, 500, 200))
        self.assertAlmostEqual(line["cost_usd"], (1500 * 0.30 + 500 * 0.03 + 200 * 2.50) / 1e6)
        self.assertGreaterEqual(line["seconds"], 0)
        self.assertTrue(line["request_id"])

    async def test_the_answer_has_the_id_of_its_line(self):
        self.replies = [says("Hi")]
        with self.assertLogs("app.request", logging.INFO) as logs:
            response = await self.http.post("/api/chat/stream", json={"message": "Hi"})
        self.assertEqual(json.loads(logs.records[0].getMessage())["request_id"], response.headers["x-request-id"])

    async def test_no_personal_data(self):
        lookup = calls("get_booking", pnr_code=PNR, last_name=LAST_NAME)
        _, everything = await self.logged(self.send(f"{PNR} {LAST_NAME}", lookup, says("Hi Ali")))
        session_id = str(await self.scalar("SELECT id FROM chat_sessions"))
        for secret in (PNR, LAST_NAME, "Ali", session_id, "127.0.0.1"):
            self.assertNotIn(secret, everything)

    async def test_no_personal_data_in_a_database_error(self):
        # PostgreSQL rejects a NUL character. SQLAlchemy adds the values of the query to its error.
        request = self.send("Cancel it", calls("request_cancellation", pnr_code=f"{PNR}\x00"), says("Sorry"))
        _, everything = await self.logged(request)
        self.assertIn("Tool request_cancellation failed", everything)
        self.assertNotIn(PNR, everything)

    async def test_an_id_in_the_address_is_not_logged(self):
        cancellation = str(uuid.uuid4())
        request = self.http.get(f"/api/chat/cancellations/{cancellation}", headers={"X-Session-ID": str(uuid.uuid4())})
        [line], _ = await self.logged(request)
        self.assertEqual((line["path"], line["status"]), ("/api/chat/cancellations/{cancellation_id}", 404))

    async def test_a_failed_stream_says_so(self):
        # Its status is 200, because that was sent before the error.
        async def request():
            self.replies = [RuntimeError("down")]
            await self.http.post("/api/chat/stream", json={"message": "Hi"})

        [line], _ = await self.logged(request())
        self.assertEqual((line["status"], line["error"]), (200, "RuntimeError"))
