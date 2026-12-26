"""
Policy documents: splitting, embedding, and facts that must match the code.
No database or API key needed.
Run: python -m unittest tests.test_policies -v
"""
import os
import re
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["GEMINI_API_KEY"] = "test"

from app.services import embeddings  # noqa: E402
from app.db.index_policies import POLICIES_DIR, load_documents, split_document  # noqa: E402
from app.services.booking_service import REFUND_RULES  # noqa: E402

DOCUMENT = """# Pets policy

> Notice

## Fees

| Route | Fee |
|---|---|
| All | 80 USD |

After the table.

## Documents
A microchip.
"""


def section(name: str) -> str:
    return next(c["content"] for c in load_documents() if c["section"] == name)


class SplitTest(unittest.TestCase):
    def test_one_chunk_per_section_with_both_titles(self):
        fees, documents = split_document("pets.md", DOCUMENT)
        self.assertEqual((fees["source"], fees["document"], fees["section"]), ("pets.md", "Pets policy", "Fees"))
        self.assertTrue(fees["content"].startswith("Pets policy: Fees\n"))
        self.assertIn("| Route | Fee |\n|---|---|\n| All | 80 USD |\n\nAfter the table.", fees["content"])
        self.assertEqual(documents["content"], "Pets policy: Documents\n\nA microchip.")

    def test_too_long_section_is_refused(self):
        with self.assertRaises(ValueError):
            split_document("x.md", "# X\n\n## Long\n" + "word " * 1000)


class DocumentsTest(unittest.TestCase):
    def test_every_document_is_marked_as_fictional(self):
        paths = list(POLICIES_DIR.glob("*.md"))
        self.assertEqual(len(paths), 7)
        for path in paths:
            self.assertIn("> Fictional document", path.read_text("utf-8"), path.name)

    def test_refund_table_matches_the_code(self):
        rows = re.findall(r"\| (\d+)% \| (\d+)% \|", section("Refund when you cancel a booking"))
        self.assertEqual(
            [(int(e), int(b)) for e, b in rows], [(rule["economy"], rule["business"]) for _, rule in REFUND_RULES]
        )
        self.assertEqual([limit for limit, _ in REFUND_RULES], [timedelta(hours=h) for h in (72, 24, 0)])

    def test_baggage_matches_new_bookings(self):
        # baggage_kg in booking_write_service.create_booking
        self.assertIn("| Economy | 20 kg |", section("Checked baggage allowance"))
        self.assertIn("| Business | 40 kg |", section("Checked baggage allowance"))


class EmbeddingTest(unittest.IsolatedAsyncioTestCase):
    async def embed(self, *indexes) -> list[list[float]]:
        data = [SimpleNamespace(index=index, embedding=[float(i)]) for i, index in enumerate(indexes)]
        create = AsyncMock(return_value=SimpleNamespace(data=data))
        with patch.object(embeddings, "client", SimpleNamespace(embeddings=SimpleNamespace(create=create))):
            return await embeddings.embed(["text"] * len(indexes))

    async def test_vectors_are_in_the_order_of_the_texts(self):
        self.assertEqual(await self.embed(1, 0), [[1.0], [0.0]])

    async def test_gemini_leaves_out_the_index_of_the_first(self):
        self.assertEqual(await self.embed(None, 1, 2), [[0.0], [1.0], [2.0]])


if __name__ == "__main__":
    unittest.main()
