"""Every pricing version a Claude caller pins prices the model that caller sends: a missing
row is a `KeyError` ("no price") at runtime, after a paid call where the cost is computed
afterwards. The `claude_tools` sheet itself is pinned by `test_claude_attribution`.
Offline: constants and data files only."""

from __future__ import annotations

from decimal import Decimal

import pytest
from qualify_creative.adapters.anthropic_copy import DEFAULT_MODEL_ID
from qualify_creative.pricing import JsonPricingTable

from qualify_api.creative import angles_ai, composition, parts_ai
from qualify_api.evals import awareness_levels

_UNITS = ("per_mtok_in", "per_mtok_out", "per_mtok_cache_read", "per_mtok_cache_write")

#: The copy model and what a server-side fallback may answer as instead (`response.model`).
_COPY_MODELS = (DEFAULT_MODEL_ID, "claude-opus-5-5", "claude-opus-5", "claude-opus-4-8")


@pytest.mark.parametrize(
    ("version", "model_id"),
    [
        *((composition.PRICING_VERSION, model_id) for model_id in _COPY_MODELS),
        (parts_ai.PRICING_VERSION, parts_ai.PROPOSE_MODEL),
        (awareness_levels.PRICING_VERSION, angles_ai.ANGLES_MODEL),
        (awareness_levels.PRICING_VERSION, awareness_levels.JUDGE_CONFIG.model_id),
    ],
)
def test_the_pinned_version_prices_the_model_its_caller_uses(version: str, model_id: str) -> None:
    table = JsonPricingTable(version)

    for unit in _UNITS:
        assert table.unit_price(model_id=model_id, unit=unit) > Decimal("0")
