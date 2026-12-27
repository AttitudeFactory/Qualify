"""Startup objects are kept out of later full garbage collections (m-25414577).

`gc.collect` and `gc.freeze` are replaced in every test: freezing the pytest process for real
would outlive the test.
"""

from __future__ import annotations

import asyncio
import gc
import logging
from types import SimpleNamespace

import pytest

from . import Qualify as qualify_module
from . import startup_gc


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    fake_gc = SimpleNamespace(
        collect=lambda: seen.append("collect"),
        freeze=lambda: seen.append("freeze"),
        get_freeze_count=lambda: 630_000,
    )
    monkeypatch.setattr(startup_gc, "gc", fake_gc)
    monkeypatch.setattr(startup_gc, "_frozen", False)
    return seen


def test_collects_then_freezes_only_once(calls: list[str]) -> None:
    assert startup_gc.freeze_startup_objects() == 630_000
    assert startup_gc.freeze_startup_objects() is None
    assert calls == ["collect", "freeze"]


def test_says_how_many_objects_and_how_long(
    calls: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=startup_gc.__name__):
        startup_gc.freeze_startup_objects()
    (record,) = caplog.records
    assert record.levelno == logging.INFO
    assert "630000" in record.getMessage()
    assert " ms" in record.getMessage()


def test_thresholds_and_enablement_are_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    # The real module, with only the two calls that move objects replaced.
    monkeypatch.setattr(gc, "collect", lambda: 0)
    monkeypatch.setattr(gc, "freeze", lambda: None)
    monkeypatch.setattr(startup_gc, "_frozen", False)
    before = (gc.get_threshold(), gc.isenabled())
    startup_gc.freeze_startup_objects()
    assert (gc.get_threshold(), gc.isenabled()) == before


def test_app_lifespan_freezes_last_and_before_serving(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(qualify_module, "freeze_startup_objects", lambda: seen.append("freeze"))
    task = qualify_module.startup_gc_lifespan
    # Reflex enters lifespans in registration order: the last one sees everything before it.
    assert qualify_module.app.get_lifespan_tasks()[-1] is task

    async def run() -> None:
        async with task():
            seen.append("serving")

    asyncio.run(run())
    assert seen == ["freeze", "serving"]
