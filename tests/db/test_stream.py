"""
POST /api/chat/stream: events, errors in mid-stream, and a user who leaves.
Run: python -m unittest tests.db.test_stream -v

httpx.ASGITransport collects the whole response, so the tests for leaving call the app directly.
"""
import asyncio
import json
from unittest.mock import AsyncMock, patch

import httpx
from openai import RateLimitError
from sqlalchemy import func, select

from app.agent import agent
from app.api.routes.chat import BUSY
from app.db.database import async_session, engine
from app.main import app
from app.models import ChatSession, Conversation, PendingCancellation
from tests.db.base import LAST_NAME, PNR, DatabaseTestCase, calls, says
from tests.fake_openai import FakeStream, chunk, piece

LOOKUP = {"pnr_code": PNR, "last_name": LAST_NAME}


class HangingStream(FakeStream):
    """Sends its chunks, then never anything else."""

    async def __aiter__(self):
        async for item in super().__aiter__():
            yield item
        await asyncio.Event().wait()


def parse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        name, data = block.split("\n")
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


class StreamTest(DatabaseTestCase):
    async def stream(self, message: str, *replies, **body) -> list[tuple[str, dict]]:
        self.replies = list(replies)
        response = await self.http.post("/api/chat/stream", json={"message": message, **body})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(response.headers["x-accel-buffering"], "no")
        return parse(response.text)

    async def assert_nothing_stored(self):
        async with async_session() as db:
            for model in (ChatSession, Conversation, PendingCancellation):
                self.assertEqual((await db.execute(select(func.count()).select_from(model))).scalar_one(), 0, model)

    async def test_events_come_in_order(self):
        events = await self.stream(LAST_NAME, calls("get_booking", **LOOKUP), says("Here it is"))
        self.assertEqual([name for name, _ in events], ["tool_start", "tool_result", "token", "token", "done"])
        self.assertEqual(events[0][1], {"tool": "get_booking"})
        self.assertEqual(events[1][1]["data"]["pnr_code"], PNR)
        self.assertEqual("".join(data["text"] for name, data in events if name == "token"), "Here it is")
        self.assertEqual(events[-1][1]["response"], "Here it is")

    async def test_both_endpoints_give_and_store_the_same(self):
        script = lambda: (calls("get_booking", **LOOKUP), says("Here\nit is"))  # noqa: E731
        plain = (await self.send(LAST_NAME, *script())).json()
        streamed = (await self.stream(LAST_NAME, *script()))[-1][1]
        stored = []
        for result in (plain, streamed):
            headers = {"X-Session-ID": result.pop("session_id")}
            messages = (await self.http.get("/api/chat/messages", headers=headers)).json()["messages"]
            stored.append([(m["role"], m["content"], m["tool_results"]) for m in messages])
        self.assertEqual(plain, streamed)
        self.assertEqual(stored[0], stored[1])
        self.assertEqual(len(stored[0]), 2)

    async def test_two_tool_calls_split_across_chunks(self):
        # The pieces of the two calls are mixed, and a name is cut in the middle of the JSON.
        split = FakeStream(
            chunk(tool_calls=[piece(0, "a", "get_booking", "")]),
            chunk(tool_calls=[piece(0, arguments='{"pnr_code": "QST')]),
            chunk(tool_calls=[piece(1, "b", "get_flight_status", '{"flight_')]),
            chunk(tool_calls=[piece(0, arguments='EST", "last_name": "Vali'), piece(1, arguments='number": "QS-101"}')]),
            chunk(tool_calls=[piece(0, arguments='yev"}')]),
            chunk(finish_reason="tool_calls"),
        )
        events = await self.stream(LAST_NAME, split, says("Both"))
        results = {data["tool"]: data["data"] for name, data in events if name == "tool_result"}
        self.assertEqual(results["get_booking"]["pnr_code"], PNR)
        self.assertEqual(results["get_flight_status"]["flight_number"], "QS-101")
        sent = self.requests[-1]
        self.assertEqual([c["id"] for c in sent[2]["tool_calls"]], ["a", "b"])
        self.assertEqual([m["tool_call_id"] for m in sent[3:5]], ["a", "b"])

    async def test_tool_calls_as_gemini_sends_them(self):
        # Each call whole in its own chunk, without an index. Only the first has the signature,
        # and Gemini refuses the next request if it doesn't get it back.
        signature = {"google": {"thought_signature": "EqQB"}}
        gemini = FakeStream(
            chunk(tool_calls=[piece(None, "a", "get_booking", json.dumps(LOOKUP), extra_content=signature)]),
            chunk(tool_calls=[piece(None, "b", "get_flight_status", '{"flight_number": "QS-101"}')]),
            chunk(finish_reason="stop"),
        )
        events = await self.stream(LAST_NAME, gemini, says("Both"))
        self.assertEqual([data["tool"] for name, data in events if name == "tool_result"], ["get_booking", "get_flight_status"])
        first, second = self.requests[-1][2]["tool_calls"]
        self.assertEqual((first["id"], first["extra_content"]), ("a", signature))
        self.assertEqual(second["id"], "b")
        self.assertNotIn("extra_content", second)

        # It is stored too: the next turn sends the same messages again.
        await self.stream("Thanks", says("Bye"), session_id=events[-1][1]["session_id"])
        self.assertEqual(self.requests[-1][2]["tool_calls"], [first, second])

    async def test_reached_limit_is_explained(self):
        response = httpx.Response(429, request=httpx.Request("POST", "http://secret-host"))
        limit = RateLimitError("quota of secret-project", response=response, body=None)
        self.assertEqual(await self.stream("Hi", limit), [("error", {"detail": BUSY})])
        plain = await self.send("Hi", limit)
        self.assertEqual((plain.status_code, plain.json()), (429, {"detail": BUSY}))
        await self.assert_nothing_stored()

    async def test_text_before_a_tool_call_is_not_part_of_the_reply(self):
        call = calls("get_booking", **LOOKUP)
        call.chunks = (chunk("One moment"), *call.chunks)
        events = await self.stream(LAST_NAME, call, says("Done"))
        self.assertEqual([name for name, _ in events][:2], ["token", "tool_start"])
        self.assertEqual(events[-1][1]["response"], "Done")

    async def test_error_in_mid_stream_stores_nothing(self):
        # The first case has already created a pending cancellation.
        session_calls = (calls("get_booking", **LOOKUP), calls("request_cancellation", pnr_code=PNR))
        broken = FakeStream(chunk("Your boo"), RuntimeError("secret-host refused"))
        events = await self.stream(LAST_NAME, *session_calls, broken)
        self.assertEqual([name for name, _ in events][-2:], ["token", "error"])
        self.assertTrue(events[3][1]["data"]["cancel_url"])
        self.assertNotIn("secret-host", str(events))
        self.assertTrue(broken.closed)
        await self.assert_nothing_stored()

    async def test_a_reply_cut_without_an_error_is_an_error(self):
        events = await self.stream("Hi", FakeStream(chunk("Hel")))
        self.assertEqual([name for name, _ in events], ["token", "error"])
        await self.assert_nothing_stored()

    async def test_a_failed_save_is_an_error_not_done(self):
        with patch("app.api.routes.chat.add_messages", AsyncMock(side_effect=RuntimeError("db"))):
            events = await self.stream("Hi", says("Hello"))
        self.assertEqual(events[-1][0], "error")
        self.assertNotIn("done", [name for name, _ in events])
        await self.assert_nothing_stored()

    async def leave_after(self, text: str, reply: FakeStream, blocked_send: bool = False):
        """Call the app like a server does, and disconnect once `text` was sent."""
        self.replies = [reply]
        left = asyncio.Event()
        body = [{"type": "http.request", "body": json.dumps({"message": "Hi"}).encode(), "more_body": False}]

        async def receive():
            if body:
                return body.pop()
            await left.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if text.encode() in message.get("body", b""):
                left.set()
                if blocked_send:  # a client that doesn't read
                    await asyncio.Event().wait()

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": "/api/chat/stream", "raw_path": b"/api/chat/stream",
            "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/json")],
            "client": ("10.0.0.1", 1), "server": ("test", 80),
        }
        await asyncio.wait_for(app(scope, receive, send), 5)
        self.assertTrue(left.is_set())

    async def test_leaving_stops_openai_and_stores_nothing(self):
        for blocked_send in (False, True):
            with self.subTest(blocked_send=blocked_send):
                reply = HangingStream(chunk("Hel"))
                await self.leave_after("Hel", reply, blocked_send)
                self.assertTrue(reply.closed)
                # SQLAlchemy gives the connection back in a task of its own, just after the request.
                async with asyncio.timeout(1):
                    while engine.pool.checkedout():
                        await asyncio.sleep(0.01)
                await self.assert_nothing_stored()

    async def test_logs_the_time_to_the_first_token(self):
        with self.assertLogs(agent.logger, "INFO") as logs:
            await self.stream("Hi", says("Hello"))
        self.assertRegex("\n".join(logs.output), r"first_token=\d+\.\d+s total=\d+\.\d+s")
