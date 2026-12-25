"""Text to vectors. Documents and questions must go through the same model:
vectors of two models can't be compared."""

from openai import AsyncOpenAI

from app.config import settings

EMBEDDING_MODEL = "text-embedding-3-small"

client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY, timeout=10)


async def embed(texts: list[str]) -> list[list[float]]:
    """One vector per text, in the same order."""
    response = await client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
