"""Shadow cost accounting from reference model prices."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field

from darijadesk.domain.models import FrozenModel

DEFAULT_PRICING_PATH = Path("config/pricing.yaml")


class ModelPrice(FrozenModel):
    """Reference price in USD per million tokens."""

    input_usd_per_million: float = Field(ge=0)
    output_usd_per_million: float = Field(ge=0)


class Pricing(FrozenModel):
    """Price table keyed by model name, with a default entry."""

    version: int = Field(default=1, ge=1)
    default: ModelPrice
    models: dict[str, ModelPrice] = Field(default_factory=dict)


def load_pricing(path: Path = DEFAULT_PRICING_PATH) -> Pricing:
    """Read and validate the pricing file."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Pricing.model_validate(raw)


class CostCalculator:
    """Compute the shadow cost of one model response."""

    def __init__(self, pricing: Pricing) -> None:
        self._pricing = pricing

    def cost_usd(self, model: str, tokens_in: int, tokens_out: int) -> float:
        """Return the reference cost, rounded to six decimals."""
        price = self._pricing.models.get(model, self._pricing.default)
        micro = tokens_in * price.input_usd_per_million + tokens_out * price.output_usd_per_million
        return round(micro / 1_000_000, 6)
