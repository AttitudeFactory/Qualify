"""The Reflex backend measures its runtime as `reflex` (m-25398455)."""

from __future__ import annotations

import asyncio
import contextlib

import pytest

from . import Qualify as qualify_module


def test_reflex_lifespan_measures_as_reflex(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    @contextlib.asynccontextmanager
    async def spy(*, service: str):
        seen.append(service)
        yield

    monkeypatch.setattr(qualify_module, "measure_runtime", spy)
    task = qualify_module.runtime_metrics_lifespan
    assert task in qualify_module.app.get_lifespan_tasks()

    async def run() -> None:
        async with task():
            pass

    asyncio.run(run())
    assert seen == ["reflex"]
