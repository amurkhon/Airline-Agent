import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.prompts import FLIGHTS_SHOWN_NOTE
from app.agent.tools.context import ToolContext
from app.services.flight_service import search_flights


async def handle_search_flights(db: AsyncSession, args: dict, context: ToolContext) -> str:
    origin = args.get("origin", "")
    destination = args.get("destination", "")
    date = args.get("date", "")
    date_to = args.get("date_to") or None

    try:
        flights = await search_flights(db, origin, destination, date, date_to)
    except ValueError as e:
        return json.dumps({"error": str(e)})

    period = f"between {date} and {date_to}" if date_to else f"on {date}"
    if not flights:
        return json.dumps({
            "message": f"No flights found from {origin} to {destination} {period}.",
            "suggestion": "Try a different date or check available routes.",
        })

    return json.dumps({
        "count": len(flights),
        "flights": flights,
        "note": FLIGHTS_SHOWN_NOTE,
    }, default=str)
