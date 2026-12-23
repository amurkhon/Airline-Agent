"""
Unit tests for cutting a long history before it goes to OpenAI.
Run: python -m unittest tests.test_history -v
"""
import os
import unittest

# app.config requires these at import time. Nothing here connects to either.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["OPENAI_API_KEY"] = "test"

from app.agent.agent import MAX_HISTORY_MESSAGES, _truncate_history  # noqa: E402

USER = {"role": "user", "content": "Hi"}
CALL = {"role": "assistant", "content": None, "tool_calls": []}
TOOL = {"role": "tool", "tool_call_id": "x", "content": "{}"}
REPLY = {"role": "assistant", "content": "Hello"}


class TruncateHistoryTest(unittest.TestCase):
    def test_short_history_is_unchanged(self):
        history = [USER, REPLY] * (MAX_HISTORY_MESSAGES // 2)
        self.assertEqual(_truncate_history(history), history)

    def test_long_history_is_cut_at_a_user_message(self):
        result = _truncate_history([USER, CALL, TOOL, REPLY] * 10 + [USER, REPLY])
        self.assertEqual(result[0], USER)
        self.assertLessEqual(len(result), MAX_HISTORY_MESSAGES)

    def test_a_turn_longer_than_the_limit_is_kept_whole(self):
        last_turn = [USER, CALL] + [TOOL] * (MAX_HISTORY_MESSAGES + 5) + [REPLY]
        self.assertEqual(_truncate_history([USER, REPLY] + last_turn), last_turn)


if __name__ == "__main__":
    unittest.main()
