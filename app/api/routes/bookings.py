"""Booking routes: GET /api/bookings for lookup/management of bookings.

These REST endpoints are for debugging and testing only — the real user
interaction goes through /api/chat.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.services.booking_service import get_booking, get_passenger_bookings

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.get("")
async def passenger_bookings(
    email: Optional[str] = Query(None),
    passport_no: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Find all bookings for a passenger."""
    if not email and not passport_no:
        return {"error": "Please provide email or passport_no"}
    result = await get_passenger_bookings(db, email=email, passport_no=passport_no)
    if not result:
        return {"error": "Passenger not found"}
    return result


@router.get("/{pnr_code}")
async def booking_lookup(pnr_code: str, db: AsyncSession = Depends(get_db)):
    """Look up a booking by PNR code."""
    result = await get_booking(db, pnr_code)
    if not result:
        return {"error": "Booking not found"}
    return result
