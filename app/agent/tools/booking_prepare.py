import json
from datetime import date
from urllib.parse import urlencode

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.context import ToolContext
from app.services.booking_offer_service import FARE_CLASSES, MAX_PASSENGERS, get_offer_error, get_total_price
from app.services.booking_service import flight_to_dict
from app.services.flight_service import find_flight

REQUIRED = ("flight_number", "date", "passengers", "fare_class")

# Sits next to the data because the model follows it more reliably there.
# Do not mention the reply language here, see FLIGHTS_SHOWN_NOTE in prompts.py.
NOTHING_BOOKED_NOTE = (
    "Nothing is booked yet. The app shows a card with the button \"Continue to booking\" right below your "
    "reply. Say that you have prepared the booking, and ask the user to open the page with the button, "
    "enter the passenger names, check the details and confirm there. Do NOT write out the details or a link."
)


def _error(message: str, **extra) -> str:
    return json.dumps({"error": message, **extra})


async def handle_prepare_booking(db: AsyncSession, args: dict, context: ToolContext) -> str:
    """Price a trip and link to the booking page. Writes nothing."""
    missing = [name for name in REQUIRED if args.get(name) in (None, "")]
    if missing:
        return _error("Ask the user for what is missing, one short question at a time. Don't guess.", missing=missing)

    fare_class, passengers = args["fare_class"], args["passengers"]
    if fare_class not in FARE_CLASSES:
        return _error("fare_class must be economy or business")
    if type(passengers) is not int or not 1 <= passengers <= MAX_PASSENGERS:
        return _error(f"passengers must be a whole number from 1 to {MAX_PASSENGERS}")
    try:
        day = date.fromisoformat(args["date"])
    except (TypeError, ValueError):
        return _error("date must be YYYY-MM-DD")

    flight = await find_flight(db, str(args["flight_number"]), day)
    error = get_offer_error(flight, fare_class, passengers)
    if error:
        return _error(error)
    for name in ("origin", "destination"):
        if args.get(name) and str(args[name]).strip().upper() != getattr(flight, name):
            return _error(f"{flight.flight_number} has another {name}: {getattr(flight, name)}")

    trip = {
        "flight_number": flight.flight_number, "date": day.isoformat(),
        "passengers": passengers, "fare_class": fare_class,
    }
    return json.dumps({
        "flight": flight_to_dict(flight),
        "passengers": passengers,
        "fare_class": fare_class,
        "total_price": float(get_total_price(flight, fare_class, passengers)),
        "booking_url": f"/booking?{urlencode(trip)}",
        "note": NOTHING_BOOKED_NOTE,
    })
