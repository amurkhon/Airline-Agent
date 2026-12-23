import json
import logging

from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.agent.prompts import get_system_prompt
from app.agent.schemas import TOOLS
from app.agent.tools import TOOL_HANDLERS

logger = logging.getLogger(__name__)

client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

MODEL = "gpt-4o-mini"
MAX_TOOL_ROUNDS = 5  # safety limit to prevent infinite tool call loops
MAX_HISTORY_MESSAGES = 20  # temporary cap until Phase 3 server-side memory

# Above this many flights the model only gets MODEL_FLIGHT_FIELDS of each one.
MAX_FULL_FLIGHTS = 3
MODEL_FLIGHT_FIELDS = (
    "flight_number", "departure_time", "arrival_time", "economy_price", "business_price", "status",
)


def _truncate_history(history: list[dict]) -> list[dict]:
    """Cap conversation_history so it doesn't grow unbounded across turns.

    Cuts on a user-turn boundary rather than at a fixed offset, so we never
    strand a tool-result message without the assistant tool_calls message
    that precedes it — OpenAI rejects messages lists with that gap.
    """
    if len(history) <= MAX_HISTORY_MESSAGES:
        return history

    trimmed = history[-MAX_HISTORY_MESSAGES:]
    for i, message in enumerate(trimmed):
        if message.get("role") == "user":
            trimmed = trimmed[i:]
            break

    logger.warning(
        "conversation_history exceeded %d messages (had %d) — truncated to %d",
        MAX_HISTORY_MESSAGES, len(history), len(trimmed),
    )
    return trimmed


async def _execute_tool(db: AsyncSession, tool_name: str, raw_arguments: str, messages: list[dict]) -> str:
    """Run one tool call and return its JSON result string.

    Never raises: malformed arguments, unknown tools, and handler failures are
    all returned as {"error": ...} so the model can recover within the loop
    instead of the whole request failing with a 500.
    """
    handler = TOOL_HANDLERS.get(tool_name)
    if handler is None:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})

    try:
        tool_args = json.loads(raw_arguments)
    except json.JSONDecodeError:
        logger.warning("Malformed arguments for tool %s: %r", tool_name, raw_arguments)
        return json.dumps({"error": "Invalid tool arguments: not valid JSON. Please retry the call."})

    try:
        if tool_name == "cancel_booking":
            return await handler(db, tool_args, messages)
        return await handler(db, tool_args)
    except Exception:
        logger.exception("Tool %s failed", tool_name)
        return json.dumps({"error": "Tool execution failed due to an internal error."})


def _shorten_for_model(tool_name: str, data: dict) -> dict:
    """Return the version of a tool result that is sent to the model.

    A long flight list is rendered by the UI from tool_results, so the model
    doesn't need every field of it. Returns a new dict: `data` itself goes to
    the UI and must stay complete.
    """
    flights = data.get("flights", [])
    if tool_name != "search_flights" or len(flights) <= MAX_FULL_FLIGHTS:
        return data
    short_flights = [{field: flight[field] for field in MODEL_FLIGHT_FIELDS} for flight in flights]
    return {**data, "flights": short_flights}


def _log_usage(usage) -> None:
    if usage is None:
        return
    details = usage.prompt_tokens_details
    logger.info(
        "OpenAI usage: prompt_tokens=%d cached_tokens=%d completion_tokens=%d",
        usage.prompt_tokens, (details and details.cached_tokens) or 0, usage.completion_tokens,
    )


async def run_agent(db: AsyncSession, user_message: str, conversation_history: list[dict] = None) -> dict:
    """
    Main agent function. Takes a user message and conversation history,
    runs the OpenAI agent loop, returns the assistant's response.

    Args:
        db: Database session for tool execution
        user_message: The user's current message
        conversation_history: Previous messages in OpenAI format [{"role": "...", "content": "..."}]
                              If None, starts a new conversation.

    Returns:
        {
            "response": "The assistant's text response",
            "conversation_history": [...updated messages list...],
            "tool_calls_made": ["search_flights", "get_booking"],  # tools used in this turn
            "tool_results": [{"tool": "search_flights", "data": {...}}, ...]  # raw tool output
        }
    """

    # Build the messages array. System prompt is injected fresh every call so
    # current_datetime stays accurate; it is never persisted in the stored history.
    messages = [{"role": "system", "content": get_system_prompt()}]

    if conversation_history:
        messages.extend(_truncate_history(conversation_history))

    messages.append({"role": "user", "content": user_message})

    tools_used = []
    tool_results_data = []

    # Agent loop — keeps running until we get a text response (no more tool calls)
    for _round_num in range(MAX_TOOL_ROUNDS):

        response = await client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
        )
        _log_usage(response.usage)

        assistant_message = response.choices[0].message

        if assistant_message.tool_calls:
            messages.append({
                "role": "assistant",
                "content": assistant_message.content,  # might be None
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in assistant_message.tool_calls
                ],
            })

            for tool_call in assistant_message.tool_calls:
                tool_name = tool_call.function.name
                # Unique names only: the model may call the same tool many times
                # in one turn (e.g. search_flights once per date), and the UI
                # renders one chip per entry. tool_results keeps every call.
                if tool_name not in tools_used:
                    tools_used.append(tool_name)

                result = await _execute_tool(db, tool_name, tool_call.function.arguments, messages)

                try:
                    parsed_result = json.loads(result)
                    tool_results_data.append({
                        "tool": tool_name,
                        "data": parsed_result,
                    })
                    result = json.dumps(_shorten_for_model(tool_name, parsed_result))
                except json.JSONDecodeError:
                    pass

                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": result,
                })

            # Continue the loop — OpenAI will process the tool results
            continue

        else:
            final_response = assistant_message.content

            messages.append({
                "role": "assistant",
                "content": final_response,
            })

            updated_history = [m for m in messages if m["role"] != "system"]

            return {
                "response": final_response,
                "conversation_history": updated_history,
                "tool_calls_made": tools_used,
                "tool_results": tool_results_data,
            }

    # Safety: if we hit MAX_TOOL_ROUNDS, return what we have
    return {
        "response": "I apologize, but I'm having difficulty processing your request. Could you please try rephrasing it?",
        "conversation_history": [m for m in messages if m["role"] != "system"],
        "tool_calls_made": tools_used,
        "tool_results": tool_results_data,
    }


async def quick_chat(db: AsyncSession, message: str) -> str:
    """Simple one-shot chat — returns just the response text. Good for testing."""
    result = await run_agent(db, message)
    return result["response"]


if __name__ == "__main__":
    import asyncio

    async def test():
        from app.db.database import async_session
        async with async_session() as db:
            # Test 1: Simple greeting
            print("=== Test 1: Greeting ===")
            result = await run_agent(db, "Hello!")
            print(result["response"])
            print(f"Tools used: {result['tool_calls_made']}")

            # Test 2: Flight search
            print("\n=== Test 2: Flight Search ===")
            result = await run_agent(db, "Find me flights from Tashkent to Seoul tomorrow")
            print(result["response"])
            print(f"Tools used: {result['tool_calls_made']}")

            # Test 3: Flight status
            print("\n=== Test 3: Flight Status ===")
            result = await run_agent(db, "What's the status of flight QS-101?")
            print(result["response"])
            print(f"Tools used: {result['tool_calls_made']}")

            # Test 4: Uzbek language
            print("\n=== Test 4: Uzbek ===")
            result = await run_agent(db, "Toshkentdan Dubayga parvozlar bormi?")
            print(result["response"])
            print(f"Tools used: {result['tool_calls_made']}")

            # Test 5: Korean language
            print("\n=== Test 5: Korean ===")
            result = await run_agent(db, "타슈켄트에서 부산으로 가는 항공편 있나요?")
            print(result["response"])
            print(f"Tools used: {result['tool_calls_made']}")

    asyncio.run(test())
