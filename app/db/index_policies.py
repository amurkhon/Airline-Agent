"""Load docs/policies/*.md into policy_chunks for the search. Needs an OpenAI key.

Run as: python -m app.db.index_policies

Safe to run again: unchanged sections are skipped, changed ones updated, removed ones deleted.
"""

import asyncio
import hashlib
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import async_session, engine
from app.models import PolicyChunk
from app.services.embeddings import EMBEDDING_MODEL, embed

POLICIES_DIR = Path(__file__).resolve().parents[2] / "docs" / "policies"
MAX_CHUNK_CHARS = 2000


def split_document(source: str, text: str) -> list[dict]:
    """One chunk per "## " section, so a table is never cut.

    The text before the first section is only a notice and is left out. Every chunk
    starts with both titles: "8 kg" alone doesn't say whether it is about bags or pets.
    """
    head, *sections = text.split("\n## ")
    document = head.splitlines()[0].removeprefix("# ").strip()
    chunks = []
    for part in sections:
        section, _, body = part.partition("\n")
        section = section.strip()
        content = f"{document}: {section}\n\n{body.strip()}"
        if len(content) > MAX_CHUNK_CHARS:
            raise ValueError(f"{source}: section {section!r} is too long, split it with another heading")
        chunks.append({"source": source, "document": document, "section": section, "content": content})
    return chunks


def load_documents(directory: Path = POLICIES_DIR) -> list[dict]:
    chunks = [c for path in sorted(directory.glob("*.md")) for c in split_document(path.name, path.read_text("utf-8"))]
    if not chunks:
        raise RuntimeError(f"No policy documents in {directory}")  # otherwise everything would be deleted
    return chunks


async def index_chunks(db: AsyncSession, chunks: list[dict]) -> dict[str, int]:
    """Make the table match `chunks`. The caller commits."""
    stored = {(row.source, row.section): row for row in (await db.execute(select(PolicyChunk))).scalars()}

    changed = []
    for chunk in chunks:
        content_hash = hashlib.sha256(chunk["content"].encode()).hexdigest()
        row = stored.pop((chunk["source"], chunk["section"]), None)
        if row is None or (row.content_hash, row.embedding_model) != (content_hash, EMBEDDING_MODEL):
            values = {**chunk, "content_hash": content_hash, "embedding_model": EMBEDDING_MODEL}
            changed.append((row or PolicyChunk(), values))

    if changed:
        vectors = await embed([values["content"] for _, values in changed])
        for (row, values), vector in zip(changed, vectors, strict=True):
            for name, value in values.items():
                setattr(row, name, value)
            row.embedding = vector
            db.add(row)

    for row in stored.values():
        await db.delete(row)
    await db.flush()
    return {"indexed": len(changed), "unchanged": len(chunks) - len(changed), "deleted": len(stored)}


async def main() -> None:
    async with async_session() as db:
        print(await index_chunks(db, load_documents()))
        await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
