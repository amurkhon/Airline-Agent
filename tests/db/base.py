"""Shared setup: a migrated, empty database with one booking, and a scripted OpenAI client."""
import asyncio
import copy
import json
import subprocess
import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, text

from app.agent import agent
from app.config import settings
from app.db.database import async_session, engine, short_engine
from app.main import app
from app.models import Airport, Booking, Flight, Passenger
from tests.fake_openai import FakeStream, calls, says  # noqa: F401 — the tests import them from here

PNR = "QSTEST"
LAST_NAME = "Valiyev"
_migrated = False


class HangingStream(FakeStream):
    """Sends its chunks, then never anything else."""

    async def __aiter__(self):
        async for item in super().__aiter__():
            yield item
        await asyncio.Event().wait()


class DatabaseTestCase(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        global _migrated
        if not _migrated:
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, capture_output=True)
            _migrated = True

    async def asyncSetUp(self):
        # Connections belong to one event loop, and every test has its own.
        self.addAsyncCleanup(engine.dispose)
        self.addAsyncCleanup(short_engine.dispose)
        async with engine.begin() as conn:
            assert conn.engine.url.database.endswith("_test")
            tables = (await conn.execute(text(
                "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
                "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
            ))).scalar_one()
            await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await self._add_booking()

        # Many tests send more messages than one user may. tests/db/test_limits.py sets its own limits.
        for name in ("CHAT_LIMIT_PER_SESSION", "CHAT_LIMIT_PER_IP", "BOOKING_LIMIT_PER_IP", "DAILY_TOKEN_LIMIT"):
            patcher = patch.object(settings, name, 10**9)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.replies = []  # what the model answers next; an exception is raised
        self.requests = []  # the messages of every OpenAI call
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self._create)))
        patcher = patch.object(agent, "client", client)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.http.aclose)

    async def _create(self, messages, **_):
        # Gemini drops the whole system prompt without an error if another system message follows.
        assert [i for i, m in enumerate(messages) if m["role"] == "system"] == [0], "one system message, the first"
        self.requests.append(copy.deepcopy(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def _add_booking(self):
        departure = datetime.now(UTC) + timedelta(days=10)
        async with async_session() as db:
            db.add_all([
                Airport(code="TAS", name="Tashkent", city="Tashkent", country="Uzbekistan", timezone="Asia/Tashkent"),
                Airport(code="ICN", name="Incheon", city="Seoul", country="South Korea", timezone="Asia/Seoul"),
            ])
            await db.flush()
            flight = Flight(
                flight_number="QS-101", origin="TAS", destination="ICN",
                service_date=departure.astimezone(ZoneInfo("Asia/Tashkent")).date(), departure_time=departure,
                arrival_time=departure + timedelta(hours=7), aircraft="Boeing 787-8", status="scheduled",
                economy_price=450, business_price=1200, economy_seats=150, business_seats=30,
            )
            passenger = Passenger(first_name="Ali", last_name=LAST_NAME, email="ali@example.com")
            db.add_all([flight, passenger])
            await db.flush()
            db.add(Booking(
                pnr_code=PNR, passenger_id=passenger.id, flight_id=flight.id,
                fare_class="economy", seat_number="12A", total_price=450,
            ))
            await db.commit()

    async def booking_status(self) -> str:
        async with async_session() as db:
            return (await db.execute(select(Booking.status).where(Booking.pnr_code == PNR))).scalar_one()

    async def send(self, message: str, *replies, **body) -> httpx.Response:
        """POST one chat message; the model answers with `replies`."""
        self.replies = list(replies)
        return await self.http.post("/api/chat", json={"message": message, **body})

    async def leave_after(self, text: str, reply: FakeStream, blocked_send: bool = False):
        """Call the app like a server does, and disconnect once `text` was sent."""
        self.replies = [reply]
        left = asyncio.Event()
        body = [{"type": "http.request", "body": json.dumps({"message": "Hi"}).encode(), "more_body": False}]

        async def receive():
            if body:
                return body.pop()
            await left.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if text.encode() in message.get("body", b""):
                left.set()
                if blocked_send:  # a client that doesn't read
                    await asyncio.Event().wait()

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": "/api/chat/stream", "raw_path": b"/api/chat/stream",
            "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/json")],
            "client": ("10.0.0.1", 1), "server": ("test", 80),
        }
        await asyncio.wait_for(app(scope, receive, send), 5)
        self.assertTrue(left.is_set())
