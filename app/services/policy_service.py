"""Search over the airline's policy documents, by meaning."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PolicyChunk
from app.services.embeddings import EMBEDDING_MODEL, embed

MAX_RESULTS = 5
# Below this cosine similarity a chunk has nothing to do with the question. In the TUNING questions of
# tests/measure_policy_search.py the right section had at least 0.66, and unrelated questions at most 0.55.
# Measure again after changing the model or the documents: every model has its own scale.
MIN_SIMILARITY = 0.60


async def search_policies(db: AsyncSession, query: str) -> list[dict]:
    """The sections that fit the question best, best first. Empty if none is relevant."""
    [vector] = await embed([query])

    similarity = 1 - PolicyChunk.embedding.cosine_distance(vector)
    stmt = (
        select(PolicyChunk)
        .where(PolicyChunk.embedding_model == EMBEDDING_MODEL, similarity >= MIN_SIMILARITY)
        .order_by(similarity.desc())
        .limit(MAX_RESULTS)
    )
    return [
        {"document": chunk.document, "section": chunk.section, "text": chunk.content}
        for chunk in (await db.execute(stmt)).scalars()
    ]
