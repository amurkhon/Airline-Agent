"""
Unit tests for the cancel_booking confirmation guard.
Run: python -m unittest tests.test_cancel_guard -v

Needs no server, database or OpenAI key: the booking service is mocked.
"""
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

# app.config requires these at import time. Nothing here connects to either.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["OPENAI_API_KEY"] = "test"

from app.agent.tools.booking_cancel import handle_cancel_booking  # noqa: E402

PNR = "ABC123"


def user(text: str) -> dict:
    return {"role": "user", "content": text}


def assistant_calls(*calls: tuple[str, str]) -> dict:
    """One assistant message making the given (tool name, PNR) calls."""
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": f"{name}-{pnr}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps({"pnr_code": pnr})},
            }
            for name, pnr in calls
        ],
    }


def tool_result(name: str, pnr: str) -> dict:
    return {"role": "tool", "tool_call_id": f"{name}-{pnr}", "content": "{}"}


class CancelGuardTest(unittest.IsolatedAsyncioTestCase):
    async def cancel(self, messages: list[dict]) -> tuple[dict, AsyncMock]:
        with patch(
            "app.agent.tools.booking_cancel.cancel_booking",
            new=AsyncMock(return_value={"status": "cancelled"}),
        ) as service:
            result = await handle_cancel_booking(None, {"pnr_code": PNR}, messages)
        return json.loads(result), service

    async def assert_refused(self, messages: list[dict]) -> None:
        result, service = await self.cancel(messages)
        service.assert_not_awaited()
        self.assertIn("error", result)

    async def test_1_lookup_then_cancel_in_same_turn_is_refused(self):
        await self.assert_refused([
            user(f"Cancel {PNR}"),
            assistant_calls(("get_booking", PNR)),
            tool_result("get_booking", PNR),
            assistant_calls(("cancel_booking", PNR)),
        ])

    async def test_2_both_calls_in_one_assistant_message_is_refused(self):
        await self.assert_refused([
            user(f"Cancel {PNR}"),
            assistant_calls(("get_booking", PNR), ("cancel_booking", PNR)),
            tool_result("get_booking", PNR),
        ])

    async def test_3_lookup_then_user_reply_then_cancel_is_allowed(self):
        result, service = await self.cancel([
            user(f"Cancel {PNR}"),
            assistant_calls(("get_booking", PNR)),
            tool_result("get_booking", PNR),
            {"role": "assistant", "content": "Are you sure?"},
            user("Yes"),
            assistant_calls(("cancel_booking", PNR)),
        ])
        service.assert_awaited_once_with(None, PNR)
        self.assertEqual(result, {"status": "cancelled"})

    async def test_4_lookup_of_different_pnr_is_refused(self):
        await self.assert_refused([
            user("Show me XYZ789"),
            assistant_calls(("get_booking", "XYZ789")),
            tool_result("get_booking", "XYZ789"),
            {"role": "assistant", "content": "Here it is."},
            user(f"Cancel {PNR}"),
            assistant_calls(("cancel_booking", PNR)),
        ])


if __name__ == "__main__":
    unittest.main()
