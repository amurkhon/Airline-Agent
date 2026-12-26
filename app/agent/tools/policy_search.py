import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.context import ToolContext
from app.services.policy_service import search_policies

# Sits next to the data because the model follows it more reliably there.
# Do not mention the reply language here, see FLIGHTS_SHOWN_NOTE in prompts.py.
POLICY_NOTE = (
    "Answer only with what these sections say and name the section you used. Some of them may be about "
    "something else. If none answers the question, say that you don't have this information. "
    "If a fee is per kilogram, per item or per flight and the user said how many, also give the total."
)
NOTHING_FOUND = (
    "The policy documents say nothing about this. Say that you don't have this information. Do not guess."
)


async def handle_search_policies(db: AsyncSession, args: dict, context: ToolContext) -> str:
    query = (args.get("english_question") or "").strip()
    if not query:
        return json.dumps({"error": "english_question is required: the user's question in English."})

    results = await search_policies(db, query)
    return json.dumps({"results": results, "note": POLICY_NOTE if results else NOTHING_FOUND})
