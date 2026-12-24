"""
Chat history stored on the server.
Run: python -m unittest tests.db.test_sessions -v
"""
import asyncio
import uuid

from sqlalchemy import func, select

from app.db.database import async_session
from app.models import ChatSession, Conversation
from app.services.conversation_service import add_messages, load_history
from tests.db.base import LAST_NAME, PNR, DatabaseTestCase, calls, says


class SessionTest(DatabaseTestCase):
    async def row_counts(self) -> tuple[int, int]:
        async with async_session() as db:
            return tuple([
                (await db.execute(select(func.count()).select_from(model))).scalar_one()
                for model in (ChatSession, Conversation)
            ])

    async def visible(self, session_id: str):
        return await self.http.get("/api/chat/messages", headers={"X-Session-ID": session_id})

    async def test_server_creates_the_session_and_remembers_it(self):
        first = (await self.send("My name is Ali", says("Hi Ali"))).json()
        self.assertNotIn("conversation_history", first)
        second = (await self.send("Who am I?", says("Ali"), session_id=first["session_id"])).json()
        self.assertEqual(second["session_id"], first["session_id"])
        self.assertEqual(self.requests[-1][1:], [
            {"role": "user", "content": "My name is Ali"},
            {"role": "assistant", "content": "Hi Ali"},
            {"role": "user", "content": "Who am I?"},
        ])

    async def test_an_id_the_server_did_not_create_is_replaced(self):
        made_up = str(uuid.uuid4())
        response = await self.send("Hello", says("Hi"), session_id=made_up)
        self.assertNotEqual(response.json()["session_id"], made_up)
        self.assertEqual((await self.visible(made_up)).status_code, 404)

    async def test_sessions_do_not_see_each_other(self):
        await self.send("Secret A", says("ok"))
        await self.send("Hello", says("Hi"))
        self.assertNotIn("Secret A", str(self.requests[-1]))

    async def test_tool_messages_go_back_to_openai_unchanged(self):
        first = (await self.send("Show it", calls("get_booking", pnr_code=PNR), says("Here"))).json()
        sent_in_first_turn = self.requests[-1][1:]
        await self.send("Thanks", says("Welcome"), session_id=first["session_id"])
        self.assertEqual(self.requests[-1][1:5], sent_in_first_turn + [{"role": "assistant", "content": "Here"}])
        self.assertEqual([m["role"] for m in sent_in_first_turn], ["user", "assistant", "tool"])

    async def test_failed_turn_stores_nothing(self):
        # Fails after a tool has run and created a pending cancellation.
        response = await self.send("Cancel it", calls("request_cancellation", pnr_code=PNR), RuntimeError("OpenAI is down"))
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("OpenAI is down", response.text)
        self.assertEqual(await self.row_counts(), (0, 0))

    async def test_database_error_in_a_tool_does_not_lose_the_turn(self):
        # PostgreSQL rejects a NUL character, which aborts the transaction.
        response = await self.send("Show it", calls("request_cancellation", pnr_code="A\x00B"), says("Sorry"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await self.row_counts(), (1, 4))

    async def test_thirty_turns_never_start_with_a_tool_message(self):
        session_id = None
        for i in range(30):
            body = {"session_id": session_id} if session_id else {}
            count = 25 if i == 20 else i % 3 + 1  # turn 20 alone is longer than the limit
            response = await self.send(f"Turn {i}", calls("get_booking", count, pnr_code=PNR), says("ok"), **body)
            self.assertEqual(response.status_code, 200)
            session_id = response.json()["session_id"]
        self.assertEqual(len(self.requests), 60)
        for request in self.requests:
            self.assertEqual([m["role"] for m in request[:2]], ["system", "user"])
        self.assertEqual(len((await self.visible(session_id)).json()["messages"]), 60)

    async def test_refresh_returns_what_the_user_saw(self):
        chat = (await self.send(LAST_NAME, calls("get_booking", pnr_code=PNR, last_name=LAST_NAME), says("Here"))).json()
        messages = (await self.visible(chat["session_id"])).json()["messages"]
        self.assertEqual([(m["role"], m["content"]) for m in messages], [("user", LAST_NAME), ("assistant", "Here")])
        self.assertEqual(messages[1]["tool_results"], chat["tool_results"])
        self.assertEqual(messages[0]["tool_results"], [])

    async def test_turns_saved_at_the_same_moment_do_not_mix(self):
        session_id = uuid.UUID((await self.send("Hello", says("Hi"))).json()["session_id"])

        async def save(name: str):
            async with async_session() as db:
                await add_messages(db, session_id, [{"role": "user", "content": name}] * 5)
                await asyncio.sleep(0.05)
                await add_messages(db, session_id, [{"role": "user", "content": name}] * 5)
                await db.commit()

        await asyncio.gather(save("a"), save("b"))
        async with async_session() as db:
            order = "".join(m["content"] for m in (await load_history(db, session_id))[2:])
        self.assertIn(order, ("a" * 10 + "b" * 10, "b" * 10 + "a" * 10))
