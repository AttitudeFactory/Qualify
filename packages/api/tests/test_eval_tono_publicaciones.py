"""The runner of TONO-PUB-001 (m-25446178), offline: every paid answer is kept, a second run asks
only for what is missing, the labels are frozen whole and the cap covers every run."""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api import claude_tools
from qualify_api.creative import tone_proposal as tp

RUNNER = Path(__file__).parents[1] / "evals" / "tono_publicaciones" / "run.py"


class _Claude:
    """Counts what is paid for; `fails` answers its n-th call with that instead."""

    def __init__(self, fails: dict[int, Any] | None = None) -> None:
        self.calls, self.fails, self.messages = 0, fails or {}, self

    def create(self, **kwargs: Any) -> Any:
        self.calls += 1
        name = kwargs["tools"][0]["name"]
        fields = [field for field, *_ in tp.AXES]
        answer: Any = {"value": 80, "reason": "", "fragment": ""}
        if name == "etiquetar":
            answer = "intermedio"
        content = [SimpleNamespace(type="tool_use", name=name, input=dict.fromkeys(fields, answer))]
        failure = self.fails.get(self.calls)
        if isinstance(failure, BaseException):
            raise failure
        return SimpleNamespace(
            id="m",
            model=kwargs["model"],
            stop_reason="end_turn" if failure == "no tool" else "tool_use",
            usage=SimpleNamespace(input_tokens=1_000, output_tokens=100),
            content=[] if failure == "no tool" else content,
        )


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    spec = importlib.util.spec_from_file_location("tono_publicaciones_runner", RUNNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda _record: None)
    for name in ("LABELS", "PARTIAL", "RESULTS"):
        monkeypatch.setattr(module, name, tmp_path / getattr(module, name).name)
    module.PURSE.path = tmp_path / "libro.jsonl"
    module.PURSE.create()
    return module


def _use(monkeypatch: pytest.MonkeyPatch, claude: _Claude) -> _Claude:
    monkeypatch.setattr(tp, "one_try_client", lambda _key: claude)
    return claude


def test_labels_are_kept_one_by_one_and_frozen_only_when_all_exist(
    run: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, _Claude({3: "no tool", 6: TimeoutError("lost")}))
    with pytest.raises(SystemExit):
        run.label("k")
    assert not run.LABELS.exists()
    assert len(json.loads(run.PARTIAL.read_text("utf-8"))["etiquetas"]) == 4  # 1, 2, 4 and 5
    with pytest.raises(SystemExit, match="label first"):
        run.propose("k", 1)

    again = _use(monkeypatch, _Claude())
    run.label("k")
    assert again.calls == 6 and not run.PARTIAL.exists()
    assert len(json.loads(run.LABELS.read_text("utf-8"))["etiquetas"]) == 10
    with pytest.raises(SystemExit, match="frozen"):
        run.label("k")
    assert again.calls == 6


def test_proposals_resume_where_they_stopped_and_nothing_is_overwritten(
    run: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, _Claude())
    run.label("k")
    _use(monkeypatch, _Claude({2: "no tool", 5: TimeoutError("lost")}))
    with pytest.raises(SystemExit):
        run.propose("k", 1)
    rows = json.loads(run.RESULTS.read_text("utf-8"))["corridas"]
    assert [row["falla"] for row in rows] == [False, True, False, False]

    again = _use(monkeypatch, _Claude())
    run.propose("k", 1)
    assert again.calls == 6
    kept = json.loads(run.RESULTS.read_text("utf-8"))["corridas"]
    assert kept[:4] == rows and len(kept) == 10

    monkeypatch.setattr(tp, "PROMPT_VERSION", "otra")
    before = run.RESULTS.read_bytes()
    with pytest.raises(SystemExit, match="move it aside"):
        run.propose("k", 1)
    assert run.RESULTS.read_bytes() == before and again.calls == 6


def test_the_cap_covers_every_run(run: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    claude = _use(monkeypatch, _Claude())
    assert run.PURSE.total == Decimal("1.00")
    run.PURSE.write("earlier", Decimal("0.999"), "another run")
    with pytest.raises(SystemExit, match="Stopped"):
        run.label("k")
    assert claude.calls == 0
