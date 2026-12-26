"""Text to vectors. Documents and questions must go through the same model:
vectors of two models can't be compared."""

import asyncio

from openai import AsyncOpenAI

from app.config import settings
from app.models.policy import EMBEDDING_DIMENSIONS

EMBEDDING_MODEL = "gemini-embedding-2"
TOTAL_TIMEOUT = 20  # seconds, with the second try. The SDK alone would obey a Retry-After of up to 2 minutes.

client = AsyncOpenAI(api_key=settings.GEMINI_API_KEY, base_url=settings.GEMINI_BASE_URL, timeout=10, max_retries=1)


async def embed(texts: list[str]) -> list[list[float]]:
    """One vector per text, in the same order."""
    async with asyncio.timeout(TOTAL_TIMEOUT):
        response = await client.embeddings.create(
            model=EMBEDDING_MODEL, input=texts, dimensions=EMBEDDING_DIMENSIONS
        )
    # Gemini leaves out the index of the first one, which is 0.
    return [item.embedding for item in sorted(response.data, key=lambda item: item.index or 0)]
