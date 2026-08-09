import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.booking_service import get_booking, get_passenger_bookings


async def handle_get_booking(db: AsyncSession, args: dict) -> str:
    try:
        pnr_code = args.get("pnr_code", "")

        booking = await get_booking(db, pnr_code)

        if booking is None:
            return json.dumps({
                "message": f"Booking not found: {pnr_code}.",
            })

        return json.dumps(booking, default=str)
    except Exception as e:
        return json.dumps({"error": f"An error occurred: {str(e)}"})


async def handle_get_passenger_bookings(db: AsyncSession, args: dict) -> str:
    try:
        email = args.get("email")
        passport_no = args.get("passport_no")

        if not email and not passport_no:
            return json.dumps({
                "error": "Please provide either an email address or a passport number.",
            })

        result = await get_passenger_bookings(db, email, passport_no)

        if result is None:
            return json.dumps({
                "message": "Passenger not found.",
            })

        return json.dumps(result, default=str)
    except Exception as e:
        return json.dumps({"error": f"An error occurred: {str(e)}"})
