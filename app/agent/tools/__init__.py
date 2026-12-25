from app.agent.tools.flight_search import handle_search_flights
from app.agent.tools.flight_status import handle_get_flight_status
from app.agent.tools.booking_lookup import handle_get_booking, handle_get_passenger_bookings
from app.agent.tools.booking_prepare import handle_prepare_booking
from app.agent.tools.booking_cancel import handle_request_cancellation
from app.agent.tools.policy_search import handle_search_policies

TOOL_HANDLERS = {
    "search_flights": handle_search_flights,
    "get_flight_status": handle_get_flight_status,
    "get_booking": handle_get_booking,
    "prepare_booking": handle_prepare_booking,
    "request_cancellation": handle_request_cancellation,
    "get_passenger_bookings": handle_get_passenger_bookings,
    "search_policies": handle_search_policies,
}
