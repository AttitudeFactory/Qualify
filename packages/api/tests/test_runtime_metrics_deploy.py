"""Runtime metrics (m-25398455): on in production for `api` and `reflex` only."""

from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICES = yaml.safe_load(
    (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
)["services"]


def test_switch_is_set_on_api_and_reflex_only() -> None:
    on = {
        name
        for name, service in SERVICES.items()
        if "QUALIFY_RUNTIME_METRICS" in (service.get("environment") or {})
    }
    assert on == {"api", "reflex"}
    assert all(SERVICES[name]["environment"]["QUALIFY_RUNTIME_METRICS"] == "1" for name in on)
