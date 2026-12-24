import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.context import ToolContext
from app.services.cancellation_service import request_cancellation

# Sits next to the data because the model follows it more reliably there.
# Do not mention the reply language here, see FLIGHTS_SHOWN_NOTE in prompts.py.
NOTHING_CANCELLED_NOTE = (
    "Nothing is cancelled yet. The app shows a card with the button \"Review cancellation\" right below "
    "your reply. Say that you have prepared the cancellation, and ask the user to open the page with the "
    "button, check the details and confirm there. Do NOT write out the details or a link."
)


async def handle_request_cancellation(db: AsyncSession, args: dict, context: ToolContext) -> str:
    """Prepare the cancellation page. Never cancels: only the button on that page does."""
    if context.session_id is None:
        return json.dumps({"error": "Cancelling needs a chat session."})

    result = await request_cancellation(db, context.session_id, args.get("pnr_code") or "")
    if result.get("requires_confirmation"):
        result["note"] = NOTHING_CANCELLED_NOTE

    return json.dumps(result, default=str)
