"""Text to vectors. Documents and questions must go through the same model:
vectors of two models can't be compared."""

from openai import AsyncOpenAI

from app.config import settings
from app.models.policy import EMBEDDING_DIMENSIONS

EMBEDDING_MODEL = "gemini-embedding-2"

client = AsyncOpenAI(api_key=settings.GEMINI_API_KEY, base_url=settings.GEMINI_BASE_URL, timeout=10)


async def embed(texts: list[str]) -> list[list[float]]:
    """One vector per text, in the same order."""
    response = await client.embeddings.create(model=EMBEDDING_MODEL, input=texts, dimensions=EMBEDDING_DIMENSIONS)
    # Gemini leaves out the index of the first one, which is 0.
    return [item.embedding for item in sorted(response.data, key=lambda item: item.index or 0)]
