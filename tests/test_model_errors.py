"""
Unit tests for errors of the model: timeouts, one more try, and what is logged. No database or key.
Run: python -m unittest tests.test_model_errors -v
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError

# app.config requires these at import time. Nothing here connects to either.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["GEMINI_API_KEY"] = "test"

from app.agent import agent  # noqa: E402
from app.api.client_ip import get_client_ip  # noqa: E402
from app.config import settings  # noqa: E402
from tests.fake_openai import FakeStream, calls_raw, chunk, says  # noqa: E402

REQUEST = httpx.Request("POST", "http://model")


def status_error(kind, status: int):
    return kind("error", response=httpx.Response(status, request=REQUEST), body=None)


class RetryTest(unittest.IsolatedAsyncioTestCase):
    async def run_with(self, *replies) -> tuple[AsyncMock, dict | Exception]:
        create = AsyncMock(side_effect=replies)
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with patch.object(agent, "client", client), patch.object(agent, "RETRY_DELAY", 0):
            try:
                return create, await agent.run_agent(MagicMock(), "Hello")
            except Exception as e:
                return create, e

    async def test_one_more_try_when_nothing_was_shown(self):
        for error in (
            APIConnectionError(request=REQUEST), status_error(InternalServerError, 503),
            FakeStream(httpx.ReadError("cut")),
            FakeStream(chunk(finish_reason=None)),  # Gemini: about 1 call in 100 ends without a finish_reason
        ):
            create, result = await self.run_with(error, says("Hi"))
            self.assertEqual((result["response"], create.await_count), ("Hi", 2), error)

    async def test_only_one(self):
        create, error = await self.run_with(*[status_error(InternalServerError, 503) for _ in range(5)])
        self.assertIsInstance(error, InternalServerError)
        self.assertEqual(create.await_count, 2)

    async def test_no_second_try(self):
        for error in (
            status_error(RateLimitError, 429),  # another call makes it worse
            APITimeoutError(request=REQUEST),  # the user has already waited long
            FakeStream(httpx.ReadTimeout("slow")),
            FakeStream(chunk("Hel"), httpx.ReadError("cut")),  # the user would see "HelHello"
        ):
            create, result = await self.run_with(error, says("Hi"))
            self.assertIsInstance(result, Exception)
            self.assertEqual(create.await_count, 1, error)

    def test_the_sdk_does_not_wait_or_try_again_by_itself(self):
        # By default it waits 10 minutes, tries 3 times, and obeys a Retry-After of up to 2 minutes.
        self.assertEqual(agent.client.max_retries, 0)
        self.assertLess(agent.client.timeout.read, 30)  # the UI gives up after 30 seconds

    async def test_broken_arguments_are_not_logged(self):
        with self.assertLogs(agent.logger, "WARNING") as logs:
            await self.run_with(calls_raw("get_booking", '{"pnr_code": "QS4K7X", "last_name": "Karimov"'), says("Hi"))
        self.assertIn("get_booking", str(logs.output))
        self.assertNotIn("QS4K7X", str(logs.output))
        self.assertNotIn("Karimov", str(logs.output))


class ClientIpTest(unittest.TestCase):
    def ip(self, proxies: int, *forwarded: str, connection: str = "10.0.0.1") -> str:
        headers = httpx.Headers([("X-Forwarded-For", value) for value in forwarded])
        headers.getlist = headers.get_list
        with patch.object(settings, "TRUSTED_PROXIES", proxies):
            return get_client_ip(SimpleNamespace(headers=headers, client=SimpleNamespace(host=connection)))

    def test_only_what_our_proxies_wrote_counts(self):
        self.assertEqual(self.ip(0, "1.1.1.1"), "10.0.0.1")
        self.assertEqual(self.ip(1, "1.1.1.1, 2.2.2.2"), "2.2.2.2")
        self.assertEqual(self.ip(2, "1.1.1.1, 2.2.2.2, 3.3.3.3"), "2.2.2.2")
        self.assertEqual(self.ip(1, "1.1.1.1", "2.2.2.2"), "2.2.2.2")  # the header can come twice

    def test_a_header_that_is_too_short_or_no_address_is_ignored(self):
        for forwarded in ((), ("2.2.2.2",), ("x" * 100 + ", 3.3.3.3",)):
            self.assertEqual(self.ip(2, *forwarded), "10.0.0.1")

    def test_ipv6_counts_by_network(self):
        # One home gets a whole /64, so a new address for every request costs nothing.
        self.assertEqual(self.ip(1, "2001:db8:1:2::1"), self.ip(1, "2001:db8:1:2:ffff::9"))
        self.assertNotEqual(self.ip(1, "2001:db8:1:2::1"), self.ip(1, "2001:db8:1:3::1"))
        self.assertEqual(self.ip(1, "::ffff:2.2.2.2"), "2.2.2.2")


if __name__ == "__main__":
    unittest.main()
