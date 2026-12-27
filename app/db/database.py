"""Async SQLAlchemy engine, session factory, and declarative base."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

_OPTIONS = {
    "hide_parameters": True,  # otherwise an error in the log has the names and PNRs of the query
    # A restart of PostgreSQL closes the connections in the pool, and the first request got an error.
    # Now each one is checked before it is used, and replaced if it is closed.
    "pool_pre_ping": True,
}

engine = create_async_engine(settings.DATABASE_URL, **_OPTIONS)

async_session = async_sessionmaker(engine, expire_on_commit=False)

# For a short transaction in the middle of a request that already holds a connection.
# Its own pool: waiting for a second connection from the same pool could deadlock.
short_engine = create_async_engine(settings.DATABASE_URL, pool_size=2, max_overflow=0, **_OPTIONS)

short_session = async_sessionmaker(short_engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session
