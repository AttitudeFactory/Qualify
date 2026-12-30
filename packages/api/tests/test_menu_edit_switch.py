"""`QUALIFY_MENU_MAP_AI`: off unless it says exactly `on`; and the log line of an AI change."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from qualify_api.menu_proposals import (
    MENU_MAP_AI_SWITCH,
    MenuAiOff,
    edit_menu_today,
    log_map_ai_edit,
    menu_map_ai_enabled,
)

TENANT = UUID("c0000000-0000-4000-8000-000025434965")
_ROOT = Path(__file__).resolve().parents[3]


def _untouched(*_args: Any, **_kw: Any) -> Any:
    raise AssertionError("neither the database nor Claude")


@pytest.mark.parametrize("value", [None, "", "off", "1", "true", "yes", "edit", "encendido"])
def test_off_is_refused_before_reading_or_paying(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv("QUALIFY_MENU_MAP", "edit")  # the map's own switch does not count
    monkeypatch.delenv(MENU_MAP_AI_SWITCH, raising=False)
    if value is not None:
        monkeypatch.setenv(MENU_MAP_AI_SWITCH, value)
    assert not menu_map_ai_enabled()
    with pytest.raises(MenuAiOff, match="a mano"):
        edit_menu_today(
            "Quita el horario",
            draft={},
            tenant_id=TENANT,
            brand_id=None,
            menu_id=TENANT,
            client_factory=_untouched,
            repo=SimpleNamespace(get_menu=_untouched),  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("value", ["on", " ON "])
def test_on(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("QUALIFY_MENU_MAP", "off")
    monkeypatch.setenv(MENU_MAP_AI_SWITCH, value)
    assert menu_map_ai_enabled()


@pytest.mark.parametrize("path", [".env.example", "deploy/.env.prod.example", "dev/safe.env"])
def test_the_env_files_have_it_off(path: str) -> None:
    lines = (_ROOT / path).read_text(encoding="utf-8").splitlines()
    assert [x for x in lines if x.startswith(f"{MENU_MAP_AI_SWITCH}=")] == [
        f"{MENU_MAP_AI_SWITCH}=off"
    ]


def test_the_log_line(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        log_map_ai_edit("t-1", actions=3, undone=False)
        log_map_ai_edit("t-1", actions=3, undone=True)
    assert [r.getMessage() for r in caplog.records] == [
        "whatsapp_menu_map_ai_edit tenant=t-1 actions=3 undone=false",
        "whatsapp_menu_map_ai_edit tenant=t-1 actions=3 undone=true",
    ]
