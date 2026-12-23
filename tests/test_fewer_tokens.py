"""
Unit tests for prompt caching, short tool results and the token usage log.
Run: python -m unittest tests.test_fewer_tokens -v

Needs no server, database or OpenAI key: the client and flight service are mocked.
"""
import json
import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

# app.config requires these at import time. Nothing here connects to either.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["OPENAI_API_KEY"] = "test"

from app.agent import agent  # noqa: E402
from app.agent.prompts import get_system_prompt  # noqa: E402

SHORT_FIELDS = {
    "flight_number", "departure_time", "arrival_time", "economy_price", "business_price", "status",
}


def prompt_at(*when: int) -> str:
    with patch("app.agent.prompts.datetime") as clock:
        clock.now.return_value = datetime(*when, tzinfo=ZoneInfo("Asia/Tashkent"))
        return get_system_prompt()


def make_flights(count: int) -> list[dict]:
    return [
        {
            "flight_number": "QS-101",
            "origin": "TAS",
            "origin_city": "Tashkent",
            "destination": "ICN",
            "destination_city": "Seoul",
            "departure_time": f"2027-01-{day:02d}T22:00:00+05:00",
            "arrival_time": f"2027-01-{day + 1:02d}T09:30:00+09:00",
            "aircraft": "Boeing 787-8",
            "status": "scheduled",
            "economy_price": 450.0,
            "business_price": 1200.0,
            "economy_seats": 150,
            "business_seats": 30,
        }
        for day in range(1, count + 1)
    ]


def completion(content=None, tool_calls=None, usage=None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def search_call() -> SimpleNamespace:
    arguments = json.dumps({"origin": "TAS", "destination": "ICN", "date": "2027-01-01"})
    return SimpleNamespace(id="call-1", function=SimpleNamespace(name="search_flights", arguments=arguments))


class SystemPromptTest(unittest.TestCase):
    def test_text_before_current_context_never_changes(self):
        first, second = prompt_at(2026, 12, 22, 14, 30, 5), prompt_at(2027, 3, 1, 9, 0, 0)
        first_rules, first_context = first.split("## Current Context")
        second_rules, second_context = second.split("## Current Context")
        self.assertEqual(first_rules, second_rules)
        self.assertNotEqual(first_context, second_context)

    def test_current_context_is_the_last_section(self):
        context = prompt_at(2026, 12, 22, 14, 30, 5).split("## Current Context")[1]
        self.assertNotIn("\n## ", context)

    def test_prompt_is_identical_within_one_minute(self):
        self.assertEqual(prompt_at(2026, 12, 22, 14, 30, 5), prompt_at(2026, 12, 22, 14, 30, 42))


class SearchResultTest(unittest.IsolatedAsyncioTestCase):
    async def search(self, count: int) -> tuple[dict, dict]:
        """Run one search turn; return what the model got and what the UI got."""
        create = AsyncMock(side_effect=[completion(tool_calls=[search_call()]), completion("Done")])
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with (
            patch.object(agent, "client", client),
            patch("app.agent.tools.flight_search.search_flights", new=AsyncMock(return_value=make_flights(count))),
        ):
            result = await agent.run_agent(MagicMock(), "Flights in January?")
        tool_message = next(m for m in result["new_messages"] if m["role"] == "tool")
        return json.loads(tool_message["content"]), result["tool_results"][0]["data"]

    async def test_31_flights_are_short_for_the_model_and_full_for_the_ui(self):
        for_model, for_ui = await self.search(31)
        self.assertEqual(for_model.keys(), {"count", "flights", "note"})
        self.assertEqual(for_model["count"], 31)
        self.assertEqual(len(for_model["flights"]), 31)
        for flight in for_model["flights"]:
            self.assertEqual(flight.keys(), SHORT_FIELDS)
        self.assertEqual(for_ui["flights"], make_flights(31))

    async def test_4_flights_are_short(self):
        for_model, _ = await self.search(4)
        self.assertEqual(for_model["flights"][0].keys(), SHORT_FIELDS)

    async def test_3_flights_stay_full(self):
        for_model, for_ui = await self.search(3)
        self.assertEqual(for_model, for_ui)
        self.assertEqual(for_model["flights"], make_flights(3))

    async def test_no_flights_message_is_unchanged(self):
        for_model, for_ui = await self.search(0)
        self.assertIn("message", for_model)
        self.assertEqual(for_model, for_ui)


class UsageLogTest(unittest.IsolatedAsyncioTestCase):
    async def log_for(self, usage) -> str:
        create = AsyncMock(return_value=completion("Hi", usage=usage))
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with patch.object(agent, "client", client), self.assertLogs(agent.logger, "INFO") as logs:
            await agent.run_agent(MagicMock(), "Hello")
        return "\n".join(logs.output)

    async def test_logs_prompt_cached_and_completion_tokens(self):
        output = await self.log_for(SimpleNamespace(
            prompt_tokens=2500, completion_tokens=40,
            prompt_tokens_details=SimpleNamespace(cached_tokens=2048),
        ))
        for text in ("prompt_tokens=2500", "cached_tokens=2048", "completion_tokens=40"):
            self.assertIn(text, output)

    async def test_missing_cache_details_count_as_zero(self):
        output = await self.log_for(SimpleNamespace(
            prompt_tokens=100, completion_tokens=5, prompt_tokens_details=None,
        ))
        self.assertIn("cached_tokens=0", output)


if __name__ == "__main__":
    unittest.main()
