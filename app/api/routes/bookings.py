# Placeholder: booking routes. Will expose GET /api/bookings for lookup/management of bookings.

from fastapi import APIRouter

router = APIRouter(prefix="/bookings", tags=["bookings"])
