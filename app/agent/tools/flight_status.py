import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.prompts import FLIGHTS_SHOWN_NOTE
from app.agent.tools.context import ToolContext
from app.services.flight_service import get_flight_status


async def handle_get_flight_status(db: AsyncSession, args: dict, context: ToolContext) -> str:
    flight_number = args.get("flight_number", "")
    date = args.get("date")

    status = await get_flight_status(db, flight_number, date)

    if status is None:
        return json.dumps({
            "message": f"Flight not found: {flight_number}.",
        })

    return json.dumps({**status, "note": FLIGHTS_SHOWN_NOTE}, default=str)
