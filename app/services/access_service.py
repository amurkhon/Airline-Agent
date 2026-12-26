"""Who may see a booking: the session that gave its PNR and the passenger's last name."""

import re
import uuid
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.db.database import short_session
from app.models import Booking, BookingPassenger, FailedLookup, Passenger, VerifiedBooking

ATTEMPT_WINDOW = timedelta(hours=1)
MAX_FAILURES_PER_SESSION = 5
MAX_FAILURES_PER_IP = 20


class TooManyAttempts(Exception):
    pass


_SEPARATOR = r"[\s\-'’‘ʻʼ`]"


def normalize_name(name: str) -> str:
    """Drop case, spaces, hyphens and apostrophes. The letters themselves are never changed."""
    return re.sub(_SEPARATOR, "", name).casefold()


def is_passport_name(name: str) -> bool:
    """True if the name has only the letters A-Z, as in a passport."""
    return re.fullmatch(r"[a-z]+", normalize_name(name)) is not None


def is_name_in_text(name: str, text: str) -> bool:
    """True if a word of the text starts with this passport name.

    Not anywhere in a word: the model once took "QO" out of the PNR QS38QO. The end
    is open because Uzbek adds suffixes: "Karimovman".
    """
    letters = f"{_SEPARATOR}*".join(normalize_name(name))
    return re.search(rf"(?<!\w){letters}", text.casefold()) is not None


async def check_booking_access(
    session_id: uuid.UUID, client_ip: str, pnr_code: str, last_name: str
) -> Optional[int]:
    """Return the booking's ID if the PNR and last name match, else None.

    Raises TooManyAttempts after too many failures. Uses its own short transaction:
    a failure must count at once, even if the chat turn is rolled back later.
    """
    async with short_session() as db, db.begin():
        # One check at a time per IP and per session, so parallel guesses can't pass the limit.
        await db.execute(select(func.pg_advisory_xact_lock(1, func.hashtext(client_ip))))
        await db.execute(select(func.pg_advisory_xact_lock(2, func.hashtext(str(session_id)))))

        window_start = clock.now() - ATTEMPT_WINDOW
        for condition, limit in (
            (FailedLookup.session_id == session_id, MAX_FAILURES_PER_SESSION),
            (FailedLookup.ip == client_ip, MAX_FAILURES_PER_IP),
        ):
            stmt = select(func.count()).select_from(FailedLookup).where(
                condition, FailedLookup.created_at > window_start
            )
            if (await db.execute(stmt)).scalar_one() >= limit:
                raise TooManyAttempts

        stmt = (
            select(Booking.id, Passenger.last_name)
            .outerjoin(BookingPassenger, BookingPassenger.booking_id == Booking.id)
            .join(Passenger, or_(Passenger.id == Booking.passenger_id, Passenger.id == BookingPassenger.passenger_id))
            .where(Booking.pnr_code == pnr_code)
        )
        # In a group booking the last name of any passenger will do.
        for row in await db.execute(stmt):
            if normalize_name(row.last_name) == normalize_name(last_name):
                return row.id

        await db.execute(delete(FailedLookup).where(FailedLookup.created_at <= window_start))
        db.add(FailedLookup(session_id=session_id, ip=client_ip))
        return None


async def mark_verified(db: AsyncSession, session_id: uuid.UUID, booking_id: int) -> None:
    """Remember the booking for the rest of the session. The caller commits."""
    stmt = insert(VerifiedBooking).values(session_id=session_id, booking_id=booking_id).on_conflict_do_nothing()
    await db.execute(stmt)


async def is_verified(db: AsyncSession, session_id: uuid.UUID, pnr_code: str) -> bool:
    stmt = (
        select(VerifiedBooking.booking_id)
        .join(Booking, VerifiedBooking.booking_id == Booking.id)
        .where(VerifiedBooking.session_id == session_id, Booking.pnr_code == pnr_code)
    )
    return (await db.execute(stmt)).first() is not None
