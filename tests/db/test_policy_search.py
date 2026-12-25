"""
Indexing and searching policies in PostgreSQL. Embeddings are faked: words instead of meaning.
How good the real search is, tests/measure_policy_search.py measures.
Run: python -m unittest tests.db.test_policy_search -v
"""
import json
import re
from unittest.mock import AsyncMock, patch
from zlib import crc32

from sqlalchemy import select

from app.agent.tools.policy_search import NOTHING_FOUND
from app.db import index_policies
from app.db.database import async_session
from app.models import PolicyChunk
from app.models.policy import EMBEDDING_DIMENSIONS
from app.services import policy_service
from tests.db.base import DatabaseTestCase, calls, says


async def fake_embed(texts: list[str]) -> list[list[float]]:
    """Texts with common words are similar, texts without any have similarity 0."""
    vectors = []
    for text in texts:
        vector = [0.0] * EMBEDDING_DIMENSIONS
        for word in set(re.findall(r"\w+", text.lower())) or {"no words"}:
            vector[crc32(word.encode()) % EMBEDDING_DIMENSIONS] = 1.0
        vectors.append(vector)
    return vectors


def chunk(section: str, body: str) -> dict:
    return {"source": "a.md", "document": "A", "section": section, "content": f"A: {section}\n\n{body}"}


BAGS, PETS, DESK = chunk("Bags", "suitcase 20 kg"), chunk("Pets", "cat 8 kg"), chunk("Desk", "opens early")


class PolicySearchTest(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.embed = AsyncMock(side_effect=fake_embed)
        for target in (index_policies, policy_service):
            patcher = patch.object(target, "embed", self.embed)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def index(self, *chunks) -> dict:
        async with async_session() as db:
            result = await index_policies.index_chunks(db, list(chunks))
            await db.commit()
        return result

    async def search(self, query: str) -> list[str]:
        async with async_session() as db:
            return [r["section"] for r in await policy_service.search_policies(db, query)]

    async def stored(self) -> dict[str, tuple]:
        async with async_session() as db:
            rows = (await db.execute(select(PolicyChunk))).scalars()
            return {r.section: (r.id, r.content) for r in rows}

    # Indexing

    async def test_second_run_embeds_nothing(self):
        self.assertEqual(await self.index(BAGS, PETS), {"indexed": 2, "unchanged": 0, "deleted": 0})
        before = await self.stored()
        self.embed.reset_mock()
        self.assertEqual(await self.index(BAGS, PETS), {"indexed": 0, "unchanged": 2, "deleted": 0})
        self.embed.assert_not_awaited()
        self.assertEqual(await self.stored(), before)

    async def test_only_changes_are_embedded_and_removed_sections_deleted(self):
        await self.index(BAGS, PETS)
        self.embed.reset_mock()
        changed = chunk("Bags", "suitcase 25 kg")
        self.assertEqual(await self.index(changed, DESK), {"indexed": 2, "unchanged": 0, "deleted": 1})
        self.embed.assert_awaited_once_with([changed["content"], DESK["content"]])
        stored = await self.stored()
        self.assertEqual(stored.keys(), {"Bags", "Desk"})
        self.assertIn("25 kg", stored["Bags"][1])

    async def test_another_model_embeds_everything_again(self):
        await self.index(BAGS)
        with patch.object(index_policies, "EMBEDDING_MODEL", "new-model"):
            self.assertEqual((await self.index(BAGS))["indexed"], 1)
        # Vectors of another model are never compared with the question.
        self.assertEqual(await self.search("suitcase"), [])

    async def test_failed_embedding_keeps_the_old_index(self):
        await self.index(BAGS, PETS)
        before = await self.stored()
        self.embed.side_effect = RuntimeError("OpenAI is down")
        with self.assertRaises(RuntimeError):
            await self.index(DESK)
        self.assertEqual(await self.stored(), before)

    # Searching

    async def test_best_section_first(self):
        await self.index(BAGS, PETS, DESK)
        self.assertEqual((await self.search("suitcase 20 kg"))[0], "Bags")

    async def test_words_find_what_the_vectors_rank_low(self):
        await self.index(BAGS, PETS, DESK)
        [desk] = await fake_embed([DESK["content"]])
        self.embed.side_effect = None
        self.embed.return_value = [desk]  # the vector search is sure that it's about the desk
        with patch.object(policy_service, "MIN_SIMILARITY", 0):
            # Not every word of the question is in the chunk, and "cats" is another form of the word.
            found = await self.search("Are cats allowed on board?")
        self.assertEqual(found[0], "Pets")

    async def test_nothing_relevant_gives_nothing(self):
        await self.index(BAGS, PETS)
        for query in ("quantum physics", "???", "the of and", "' | ! & ("):
            self.assertEqual(await self.search(query), [], query)

    async def test_at_most_five(self):
        await self.index(*[chunk(f"S{i}", "suitcase kg") for i in range(8)])
        self.assertEqual(len(await self.search("A suitcase kg")), 5)

    # In the chat

    async def ask(self, query: str) -> dict:
        response = await self.send("Bagaj?", calls("search_policies", english_question=query), says("Javob"))
        sent = json.loads(self.requests[-1][-1]["content"])
        self.assertEqual(sent, response.json()["tool_results"][0]["data"])
        return sent

    async def test_model_gets_the_text_and_its_source(self):
        await self.index(BAGS)
        data = await self.ask("suitcase kg")
        self.assertEqual(data["results"], [{"document": "A", "section": "Bags", "text": BAGS["content"]}])
        self.assertIn("name the section", data["note"])

    async def test_model_is_told_when_nothing_was_found(self):
        self.assertEqual(await self.ask("suitcase kg"), {"results": [], "note": NOTHING_FOUND})

    async def test_openai_error_does_not_lose_the_turn(self):
        self.embed.side_effect = RuntimeError("secret-host")
        data = await self.ask("suitcase")
        self.assertIn("error", data)
        self.assertNotIn("secret-host", str(data))
