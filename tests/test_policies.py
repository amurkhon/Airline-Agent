"""
Policy documents: splitting, merging of the two rankings, and facts that must match the code.
No database or OpenAI key needed.
Run: python -m unittest tests.test_policies -v
"""
import os
import re
import unittest
from datetime import timedelta

os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["OPENAI_API_KEY"] = "test"

from app.db.index_policies import POLICIES_DIR, load_documents, split_document  # noqa: E402
from app.services.booking_service import REFUND_RULES  # noqa: E402
from app.services.policy_service import merge_ranks  # noqa: E402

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


class MergeTest(unittest.TestCase):
    def test_found_by_both_beats_first_in_one(self):
        self.assertEqual(merge_ranks([1, 2, 3], [4, 2])[0], 2)

    def test_one_empty_ranking_keeps_the_other(self):
        self.assertEqual(merge_ranks([3, 1], []), [3, 1])
        self.assertEqual(merge_ranks([], []), [])


if __name__ == "__main__":
    unittest.main()
