"""What one chat turn used: tools, calls to the model, tokens and their price."""

from dataclasses import dataclass, field
from typing import Optional

# USD per million tokens: input, cached input, output. A model that isn't here gets no cost.
# These are the prices of the paid tier: with a free key nothing is charged.
PRICES = {"gemini-3.5-flash-lite": (0.30, 0.03, 2.50)}


def get_cost(model: str, input_tokens: int, cached_tokens: int, output_tokens: int) -> Optional[float]:
    """In USD, without embeddings. `input_tokens` includes the cached ones."""
    price = PRICES.get(model)
    if price is None:
        return None
    return ((input_tokens - cached_tokens) * price[0] + cached_tokens * price[1] + output_tokens * price[2]) / 1_000_000


@dataclass
class TurnUsage:
    """Filled by stream_agent while it runs, so it is right even if the turn fails or the user leaves."""

    model: str = ""
    tools: list[str] = field(default_factory=list)
    model_calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0

    def add(self, usage) -> None:
        """One call to the model. `usage` is None if it ended before the model reported any."""
        self.model_calls += 1
        if usage is not None:
            details = usage.prompt_tokens_details
            self.input_tokens += usage.prompt_tokens
            self.cached_tokens += (details and details.cached_tokens) or 0
            self.output_tokens += usage.completion_tokens

    def log_fields(self) -> dict:
        cost = get_cost(self.model, self.input_tokens, self.cached_tokens, self.output_tokens)
        return {
            "tools": self.tools, "model_calls": self.model_calls, "input_tokens": self.input_tokens,
            "cached_tokens": self.cached_tokens, "output_tokens": self.output_tokens,
            "cost_usd": cost if cost is None else round(cost, 6),
        }
