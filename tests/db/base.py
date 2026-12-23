"""Shared setup: a migrated, empty database with one booking, and a scripted OpenAI client."""
import copy
import json
import subprocess
import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from sqlalchemy import select, text

from app.agent import agent
from app.db.database import async_session, engine, short_engine
from app.main import app
from app.models import Airport, Booking, Flight, Passenger

PNR = "QSTEST"
LAST_NAME = "Valiyev"
_migrated = False


def says(content: str) -> SimpleNamespace:
    """An OpenAI reply with text."""
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


def calls(name: str, count: int = 1, **arguments) -> SimpleNamespace:
    """An OpenAI reply that calls one tool, `count` times."""
    function = SimpleNamespace(name=name, arguments=json.dumps(arguments))
    tool_calls = [SimpleNamespace(id=f"call-{name}-{i}", function=function) for i in range(count)]
    message = SimpleNamespace(content=None, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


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

        self.replies = []  # what the model answers next; an exception is raised
        self.requests = []  # the messages of every OpenAI call
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self._create)))
        patcher = patch.object(agent, "client", client)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.http.aclose)

    async def _create(self, messages, **_):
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
                flight_number="QS-101", origin="TAS", destination="ICN", departure_time=departure,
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
