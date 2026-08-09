import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.flight_service import search_flights


async def handle_search_flights(db: AsyncSession, args: dict) -> str:
    try:
        origin = args.get("origin", "")
        destination = args.get("destination", "")
        date = args.get("date", "")

        flights = await search_flights(db, origin, destination, date)

        if not flights:
            return json.dumps({
                "message": f"No flights found from {origin} to {destination} on {date}.",
                "suggestion": "Try a different date or check available routes.",
            })

        return json.dumps({
            "count": len(flights),
            "flights": flights,
        }, default=str)
    except Exception as e:
        return json.dumps({"error": f"An error occurred: {str(e)}"})
