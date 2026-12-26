"""Async SQLAlchemy engine, session factory, and declarative base."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

# hide_parameters: otherwise an error in the log has the names and PNRs of the query.
engine = create_async_engine(settings.DATABASE_URL, hide_parameters=True)

async_session = async_sessionmaker(engine, expire_on_commit=False)

# For a short transaction in the middle of a request that already holds a connection.
# Its own pool: waiting for a second connection from the same pool could deadlock.
short_engine = create_async_engine(settings.DATABASE_URL, pool_size=2, max_overflow=0, hide_parameters=True)

short_session = async_sessionmaker(short_engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session
