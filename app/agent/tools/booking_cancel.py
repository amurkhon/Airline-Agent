import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.booking_service import cancel_booking


async def handle_cancel_booking(db: AsyncSession, args: dict) -> str:
    try:
        pnr_code = args.get("pnr_code", "")

        result = await cancel_booking(db, pnr_code)

        return json.dumps(result, default=str)
    except Exception as e:
        return json.dumps({"error": f"An error occurred: {str(e)}"})
