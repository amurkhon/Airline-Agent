from app.agent.tools.flight_search import handle_search_flights
from app.agent.tools.flight_status import handle_get_flight_status
from app.agent.tools.booking_lookup import handle_get_booking, handle_get_passenger_bookings
from app.agent.tools.booking_cancel import handle_cancel_booking

TOOL_HANDLERS = {
    "search_flights": handle_search_flights,
    "get_flight_status": handle_get_flight_status,
    "get_booking": handle_get_booking,
    "cancel_booking": handle_cancel_booking,
    "get_passenger_bookings": handle_get_passenger_bookings,
}
