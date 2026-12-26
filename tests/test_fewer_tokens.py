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
os.environ["GEMINI_API_KEY"] = "test"

from app.agent import agent  # noqa: E402
from app.agent.prompts import get_system_prompt  # noqa: E402
from tests.fake_openai import calls, says  # noqa: E402

SHORT_FIELDS = {
    "flight_number", "departure_time", "arrival_time", "economy_price", "business_price", "status",
}


def prompt_at(*when: int) -> str:
    with patch("app.clock.now", return_value=datetime(*when, tzinfo=ZoneInfo("Asia/Tashkent"))):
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


    def test_every_weekday_has_its_date(self):
        context = prompt_at(2026, 12, 30, 10, 0).split("## Current Context")[1]  # a Wednesday
        for line in (
            "- This week: 2026-12-28 to 2027-01-03. Next week: 2027-01-04 to 2027-01-10",
            "  - Monday (dushanba, понедельник, 월요일): 2027-01-04. Of next week: 2027-01-04",  # this week's is over
            "  - Wednesday (chorshanba, среда, 수요일): 2026-12-30. Of next week: 2027-01-06",
            "  - Friday (juma, пятница, 금요일): 2027-01-01. Of next week: 2027-01-08",
            "  - Sunday (yakshanba, воскресенье, 일요일): 2027-01-03. Of next week: 2027-01-10",
        ):
            self.assertIn(line + "\n", context)

    def test_dates_without_a_year(self):
        for now, rule in [
            ((2026, 12, 2, 10, 0), "from December 2 to December 31 is in 2026, and one from January 1 to December 1 is in 2027. "
                                   "So December 31 is 2026-12-31"),
            ((2027, 1, 1, 10, 0), "from January 1 to December 31 is in 2027. So December 31 is 2027-12-31"),
        ]:
            self.assertIn(rule, prompt_at(*now).split("## Current Context")[1])

    def test_dates_the_model_miscalculates_are_spelled_out(self):
        for now, tomorrow, day_after, weekend, next_weekend in [
            ((2026, 12, 2, 10, 0), "Thursday 2026-12-03", "Friday 2026-12-04",
             "2026-12-05 to 2026-12-06", "2026-12-12 to 2026-12-13"),
            # On Saturday and Sunday the weekend is the one that is going on, without the day that is over.
            ((2026, 12, 5, 10, 0), "Sunday 2026-12-06", "Monday 2026-12-07",
             "2026-12-05 to 2026-12-06", "2026-12-12 to 2026-12-13"),
            ((2026, 12, 6, 10, 0), "Monday 2026-12-07", "Tuesday 2026-12-08", "2026-12-06", "2026-12-12 to 2026-12-13"),
            ((2026, 12, 31, 10, 0), "Friday 2027-01-01", "Saturday 2027-01-02",
             "2027-01-02 to 2027-01-03", "2027-01-09 to 2027-01-10"),
        ]:
            context = prompt_at(*now).split("## Current Context")[1]
            self.assertIn(f"Tomorrow (ertaga, завтра, 내일): {tomorrow}\n", context)
            self.assertIn(f"The day after tomorrow (indinga, послезавтра, 모레): {day_after}\n", context)
            self.assertIn(f"This weekend (dam olish kunlari, выходные, 주말): {weekend}. Next weekend: {next_weekend}\n", context)


class SearchResultTest(unittest.IsolatedAsyncioTestCase):
    async def search(self, count: int) -> tuple[dict, dict]:
        """Run one search turn; return what the model got and what the UI got."""
        create = AsyncMock(side_effect=[
            calls("search_flights", origin="TAS", destination="ICN", date="2027-01-01"), says("Done"),
        ])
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
        create = AsyncMock(return_value=says("Hi", usage=usage))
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

    async def test_a_running_total_in_every_chunk_is_logged_once(self):
        # Gemini sends the usage so far with every chunk, OpenAI only once at the end.
        def usage(completion: int) -> SimpleNamespace:
            return SimpleNamespace(prompt_tokens=100, completion_tokens=completion, prompt_tokens_details=None)

        stream = says("Hello")
        for i, item in enumerate(stream.chunks, start=1):
            item.usage = usage(i)
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=stream))))
        with patch.object(agent, "client", client), self.assertLogs(agent.logger, "INFO") as logs:
            await agent.run_agent(MagicMock(), "Hello")
        lines = [line for line in logs.output if "prompt_tokens" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn(f"completion_tokens={len(stream.chunks)}", lines[0])

    async def test_missing_cache_details_count_as_zero(self):
        output = await self.log_for(SimpleNamespace(
            prompt_tokens=100, completion_tokens=5, prompt_tokens_details=None,
        ))
        self.assertIn("cached_tokens=0", output)


if __name__ == "__main__":
    unittest.main()
