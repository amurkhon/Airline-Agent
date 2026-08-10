import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.booking_service import cancel_booking


def _already_looked_up(messages: list[dict] | None, pnr_code: str) -> bool:
    """Require a prior get_booking call for this PNR earlier in the conversation.

    Cancellation is irreversible, so this is a server-side backstop in case the
    model ever calls cancel_booking without first showing the user the booking
    and getting their confirmation, regardless of what the system prompt says.
    """
    if not messages:
        return False
    for message in messages:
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
    try:
        pnr_code = args.get("pnr_code", "").strip().upper()

        if not _already_looked_up(messages, pnr_code):
            return json.dumps({
                "error": (
                    "This booking hasn't been looked up yet in this conversation. Call get_booking "
                    "first, show the details to the user, and get their explicit confirmation before "
                    "cancelling."
                ),
            })

        result = await cancel_booking(db, pnr_code)

        return json.dumps(result, default=str)
    except Exception as e:
        return json.dumps({"error": f"An error occurred: {str(e)}"})
