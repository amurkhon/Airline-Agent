"""Flight routes: GET /api/flights for searching/listing flights.

These REST endpoints are for debugging and testing only — the real user
interaction goes through /api/chat.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.services.flight_service import get_available_airports, get_flight_status, search_flights

router = APIRouter(prefix="/flights", tags=["flights"])


@router.get("")
async def list_flights(
    origin: Optional[str] = Query(None, description="Origin airport code"),
    destination: Optional[str] = Query(None, description="Destination airport code"),
    date: Optional[str] = Query(None, description="Date in YYYY-MM-DD format (first day when date_to is given)"),
    date_to: Optional[str] = Query(None, description="Optional last day of a date range, YYYY-MM-DD, inclusive"),
    db: AsyncSession = Depends(get_db),
):
    """Search flights — useful for debugging."""
    if not all([origin, destination, date]):
        return {"error": "Please provide origin, destination, and date parameters"}
    try:
        return await search_flights(db, origin, destination, date, date_to)
    except ValueError as e:
        return {"error": str(e)}


@router.get("/status/{flight_number}")
async def flight_status(
    flight_number: str,
    date: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Get flight status — useful for debugging."""
    result = await get_flight_status(db, flight_number, date)
    if not result:
        return {"error": "Flight not found"}
    return result


@router.get("/airports")
async def airports(db: AsyncSession = Depends(get_db)):
    """List all airports."""
    return await get_available_airports(db)
