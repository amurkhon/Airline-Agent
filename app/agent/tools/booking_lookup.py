import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.context import ToolContext
from app.services.access_service import (
    TooManyAttempts, check_booking_access, is_name_in_text, is_passport_name, is_verified, mark_verified,
)
from app.services.booking_service import get_booking, get_verified_passenger_bookings

NO_SESSION = {"error": "Bookings need a chat session."}

ASK_FOR_PASSPORT_NAME = {
    "error": (
        "Not looked up. Ask the user to type the passenger's last name exactly as in the passport, "
        "in the letters A-Z. Never convert or correct the name yourself: pass on what the user typed."
    ),
}


# Written out by the model, the name came back in Cyrillic in Russian replies.
# Do not mention the reply language here, see FLIGHTS_SHOWN_NOTE in prompts.py.
BOOKING_SHOWN_NOTE = (
    "The app already shows this booking to the user, right below your reply. Do NOT write its details "
    "or the passenger's name out. Reply in 1-2 short sentences. If the user asked something specific, "
    "answer only that. This is only ONE booking, the passenger may have more: if the user asked for all "
    "bookings, call get_passenger_bookings now, before you reply."
)


def _typed_by_user(last_name: str, context: ToolContext) -> bool:
    """The model must not transliterate, correct or invent a name."""
    return any(is_name_in_text(last_name, text) for text in context.user_messages)


async def handle_get_booking(db: AsyncSession, args: dict, context: ToolContext) -> str:
    if context.session_id is None:
        return json.dumps(NO_SESSION)

    pnr_code = (args.get("pnr_code") or "").strip().upper()
    last_name = args.get("last_name") or ""

    if not await is_verified(db, context.session_id, pnr_code):
        # Neither case touches the bookings, so it reveals nothing and doesn't count as an attempt.
        if not is_passport_name(last_name) or not _typed_by_user(last_name, context):
            return json.dumps(ASK_FOR_PASSPORT_NAME)

        try:
            booking_id = await check_booking_access(context.session_id, context.client_ip, pnr_code, last_name)
        except TooManyAttempts:
            return json.dumps({"error": "Too many failed attempts. The user can try again in an hour."})

        if booking_id is None:
            # The same answer for a wrong PNR and a wrong name: nobody can test which PNRs exist.
            return json.dumps({
                "message": f"Booking not found: {pnr_code}. The PNR or the last name is wrong.",
            })
        await mark_verified(db, context.session_id, booking_id)

    booking = await get_booking(db, pnr_code)
    return json.dumps({**booking, "note": BOOKING_SHOWN_NOTE}, default=str)


async def handle_get_passenger_bookings(db: AsyncSession, args: dict, context: ToolContext) -> str:
    if context.session_id is None:
        return json.dumps(NO_SESSION)

    bookings = await get_verified_passenger_bookings(db, context.session_id)
    if not bookings:
        return json.dumps({
            "error": "No booking is verified in this chat yet. Ask for the PNR and last name of one booking first.",
        })

    return json.dumps({"bookings": bookings}, default=str)
