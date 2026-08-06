# Placeholder: flight routes. Will expose GET /api/flights for searching/listing flights.

from fastapi import APIRouter

router = APIRouter(prefix="/flights", tags=["flights"])
