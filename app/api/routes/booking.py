"""Routes of the booking page. The chat only links to it.

Not to be confused with bookings.py, the debug routes.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.client_ip import get_client_ip
from app.api.dependencies import get_db
from app.services.booking_offer_service import MAX_PASSENGERS, find_bookable_flights
from app.services.booking_write_service import Refused, create_booking
from app.services.flight_service import get_available_airports

router = APIRouter(prefix="/booking", tags=["booking"])


def _passport_letters(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z '\-]*", name):
        raise ValueError("Use the letters A-Z, as in the passport")
    return name


PassportName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50), AfterValidator(_passport_letters)
]


class PassengerName(BaseModel):
    first_name: PassportName
    last_name: PassportName


class NewBooking(BaseModel):
    idempotency_key: UUID = Field(..., description="Random, the same for repeated requests of one booking")
    flight_number: str = Field(..., max_length=10)
    date: date
    fare_class: Literal["economy", "business"]
    passengers: list[PassengerName] = Field(..., min_length=1, max_length=MAX_PASSENGERS)
    expected_total: Decimal = Field(..., description="The price the page showed; refused if it has changed")


class BookingResult(BaseModel):
    pnr_code: str
    flight: dict
    fare_class: str
    passengers: list[str]
    total_price: float


@router.get("/airports")
async def airports(db: AsyncSession = Depends(get_db)):
    return {"airports": await get_available_airports(db)}


@router.get("/flights")
async def flights(
    day: date = Query(..., alias="date"),
    flight_number: Optional[str] = Query(None, max_length=10),
    origin: Optional[str] = Query(None, max_length=3),
    destination: Optional[str] = Query(None, max_length=3),
    db: AsyncSession = Depends(get_db),
):
    """Flights that can be booked on a date, by flight number or by route, with current prices."""
    if not flight_number and not (origin and destination):
        raise HTTPException(status_code=422, detail="Give flight_number, or origin and destination")
    return {"flights": await find_bookable_flights(db, day, flight_number, origin, destination)}


@router.post("", response_model=BookingResult, status_code=201)
async def book(
    booking: NewBooking,
    http_request: Request,
    session_id: Optional[UUID] = Header(None, alias="X-Session-ID"),
    db: AsyncSession = Depends(get_db),
):
    """The "Confirm booking" button. The only place where a booking is created."""
    try:
        result = await create_booking(
            db,
            idempotency_key=booking.idempotency_key,
            flight_number=booking.flight_number,
            day=booking.date,
            fare_class=booking.fare_class,
            names=[(p.first_name, p.last_name) for p in booking.passengers],
            expected_total=booking.expected_total,
            session_id=session_id,
            client_ip=get_client_ip(http_request),
        )
    except Refused as e:
        return JSONResponse(status_code=e.status_code, content={"detail": e.detail, **e.extra})
    await db.commit()
    return result
