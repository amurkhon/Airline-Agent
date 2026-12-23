import json
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.cancellation_service import request_cancellation

# Sits next to the data because the model follows it more reliably there.
# Do not mention the reply language here, see FLIGHTS_SHOWN_NOTE in prompts.py.
NOT_CANCELLED_NOTE = (
    "The booking is NOT cancelled. The app shows it right below your reply with the buttons "
    "\"Confirm cancellation\" and \"Keep booking\". Ask the user to check the details and press one. "
    "Do NOT write the booking details out."
)


async def handle_cancel_booking(db: AsyncSession, args: dict, session_id: uuid.UUID | None) -> str:
    """Ask the user to confirm. Never cancels: only the button endpoint does that."""
    if session_id is None:  # quick_chat and the __main__ samples have no session
        return json.dumps({"error": "Cancelling needs a chat session."})

    result = await request_cancellation(db, session_id, args.get("pnr_code", ""))
    if result.get("requires_confirmation"):
        result["note"] = NOT_CANCELLED_NOTE

    return json.dumps(result, default=str)
