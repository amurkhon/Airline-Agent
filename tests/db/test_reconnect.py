"""
PostgreSQL restarts while the app keeps running, for example after an update of the server.
Run: python -m unittest tests.db.test_reconnect -v
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from tests.db.base import DatabaseTestCase, says


class ReconnectTest(DatabaseTestCase):
    async def close_connections(self) -> int:
        """What a restart does to the connections that wait in the pools. Nobody tells the app."""
        outside = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
        async with outside.connect() as conn:
            closed = await conn.execute(text(
                "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity "  # waits until it is really closed
                "WHERE datname = current_database() AND backend_type = 'client backend' AND pid <> pg_backend_pid()"
            ))
            return sum(closed.scalars())

    async def test_the_first_message_after_a_restart_works(self):
        await self.send("Hello", says("Hi"))  # opens a connection in both pools
        self.assertGreaterEqual(await self.close_connections(), 2)
        self.assertEqual((await self.send("Hello again", says("Hi"))).status_code, 200)
