"""Hybrid search over the airline's policy documents."""

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PolicyChunk
from app.services.embeddings import EMBEDDING_MODEL, embed

MAX_RESULTS = 5
CANDIDATES = 20  # taken from each of the two searches
RRF_K = 60  # the usual value: being first in one search isn't worth much more than being third
# Below this cosine similarity a chunk has nothing to do with the question. In the TUNING questions of
# tests/measure_policy_search.py the right section had at least 0.32, and unrelated questions at most 0.16.
# Measure again after changing the model or the documents.
MIN_SIMILARITY = 0.25


def merge_ranks(*rankings: list[int]) -> list[int]:
    """Reciprocal rank fusion. The scores of the two searches can't be compared, their ranks can."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0) + 1 / (RRF_K + rank)
    return sorted(scores, key=scores.get, reverse=True)


async def search_policies(db: AsyncSession, query: str) -> list[dict]:
    """The sections that fit the question best, best first. Empty if none is relevant."""
    [vector] = await embed([query])

    similarity = 1 - PolicyChunk.embedding.cosine_distance(vector)
    relevant = select(PolicyChunk.id).where(
        PolicyChunk.embedding_model == EMBEDDING_MODEL, similarity >= MIN_SIMILARITY
    )
    by_meaning = relevant.order_by(similarity.desc()).limit(CANDIDATES)

    # plainto_tsquery wants every word of the question in the chunk; any word is enough here.
    all_words = cast(func.plainto_tsquery("english", query), Text)
    any_word = cast(func.replace(all_words, "&", "|"), TSQUERY)
    by_words = (
        relevant.where(PolicyChunk.search_vector.bool_op("@@")(any_word))
        .order_by(func.ts_rank(PolicyChunk.search_vector, any_word).desc(), PolicyChunk.id)
        .limit(CANDIDATES)
    )

    rankings = [list((await db.execute(stmt)).scalars()) for stmt in (by_meaning, by_words)]
    best = merge_ranks(*rankings)[:MAX_RESULTS]
    chunks = {c.id: c for c in (await db.execute(select(PolicyChunk).where(PolicyChunk.id.in_(best)))).scalars()}
    return [
        {"document": chunks[i].document, "section": chunks[i].section, "text": chunks[i].content} for i in best
    ]
