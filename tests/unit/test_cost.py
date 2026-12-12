"""Shadow cost accounting from the committed price table."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from darijadesk.observability.cost import (
    CostCalculator,
    ModelPrice,
    Pricing,
    load_pricing,
)
from support import REPO_ROOT

PRICING_FILE = REPO_ROOT / "config" / "pricing.yaml"


@pytest.mark.unit
def test_committed_pricing_file_loads() -> None:
    pricing = load_pricing(PRICING_FILE)
    assert "openai/gpt-oss-120b" in pricing.models
    price = pricing.models["openai/gpt-oss-120b"]
    assert price.input_usd_per_million > 0
    assert price.output_usd_per_million > 0
    assert CostCalculator(pricing).cost_usd("openai/gpt-oss-120b", 1000, 1000) > 0


@pytest.mark.unit
def test_cost_uses_per_model_prices() -> None:
    pricing = Pricing(
        default=ModelPrice(input_usd_per_million=1.0, output_usd_per_million=2.0),
        models={"m": ModelPrice(input_usd_per_million=0.15, output_usd_per_million=0.75)},
    )
    calculator = CostCalculator(pricing)
    assert calculator.cost_usd("m", 1000, 1000) == 0.0009


@pytest.mark.unit
def test_unknown_model_falls_back_to_default() -> None:
    pricing = Pricing(
        default=ModelPrice(input_usd_per_million=2.0, output_usd_per_million=4.0),
        models={},
    )
    assert CostCalculator(pricing).cost_usd("unknown", 500, 500) == 0.003


@pytest.mark.unit
def test_zero_tokens_cost_nothing() -> None:
    pricing = Pricing(default=ModelPrice(input_usd_per_million=0.2, output_usd_per_million=0.8))
    assert CostCalculator(pricing).cost_usd("any", 0, 0) == 0.0


@pytest.mark.unit
def test_negative_price_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ModelPrice(input_usd_per_million=-1, output_usd_per_million=1)


@pytest.mark.unit
def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_pricing(tmp_path / "absent.yaml")
