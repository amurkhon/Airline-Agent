import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.booking_service import cancel_booking


def _already_looked_up(messages: list[dict] | None, pnr_code: str) -> bool:
    """Require a get_booking call for this PNR before the user's latest message.

    Cancellation is irreversible, so this is a server-side backstop in case the
    model ever calls cancel_booking without first showing the user the booking
    and getting their confirmation, regardless of what the system prompt says.
    A lookup made after the latest user message doesn't count: the user hasn't
    had a chance to see it and reply yet.
    """
    messages = messages or []
    last_user_index = max(
        (i for i, message in enumerate(messages) if message.get("role") == "user"),
        default=0,  # no user message: nothing precedes it, so nothing counts
    )
    for message in messages[:last_user_index]:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            function = tool_call.get("function", {})
            if function.get("name") != "get_booking":
                continue
            try:
                call_args = json.loads(function.get("arguments", "{}"))
            except json.JSONDecodeError:
                continue
            if call_args.get("pnr_code", "").strip().upper() == pnr_code:
                return True
    return False


async def handle_cancel_booking(db: AsyncSession, args: dict, messages: list[dict] | None = None) -> str:
    pnr_code = args.get("pnr_code", "").strip().upper()

    if not _already_looked_up(messages, pnr_code):
        return json.dumps({
            "error": (
                "The user hasn't confirmed this cancellation yet. Call get_booking if you haven't, "
                "show the details to the user, and wait for their explicit confirmation in a new "
                "message before cancelling."
            ),
        })

    result = await cancel_booking(db, pnr_code)

    return json.dumps(result, default=str)
