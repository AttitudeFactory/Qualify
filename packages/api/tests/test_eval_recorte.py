"""The cut-out runners (m-25192168) never spend without the founder's authorization flag."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

EVALS = Path(__file__).resolve().parents[1] / "evals" / "sistema_visual"
FLAG = "--i-have-spend-authorization"


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(EVALS))

    def load(name: str) -> Any:
        spec = importlib.util.spec_from_file_location(name, EVALS / f"{name}.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        return module

    load("recorte002")
    load("recorte003")
    return load


def _boom(*_: object, **__: object) -> None:
    raise AssertionError("a paid path was reached")


def _out(tmp_path: Path) -> Path:
    (tmp_path / "photos").mkdir()
    Image.new("RGB", (32, 32), (200, 120, 40)).save(tmp_path / "photos" / "N01.jpg")
    return tmp_path


@pytest.mark.parametrize("cmd", ["run", "control"])
def test_recorte004_refuses_to_spend_without_the_flag(
    runner: Any,
    cmd: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = runner("recorte004")
    monkeypatch.setattr(module, "load_env", _boom)
    monkeypatch.setattr(module, "generate", _boom)
    out = _out(tmp_path)
    assert module.main([cmd, "--out", str(out), "--env", "x", "--key", "verde"]) == 2
    assert FLAG in capsys.readouterr().err
    assert not (out / "results.json").exists()


def test_recorte004_runs_with_the_flag_and_keys_stays_free(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = runner("recorte004")
    monkeypatch.setattr(module, "load_env", lambda _: {})
    monkeypatch.setattr(module, "generate", lambda *_: {"salta": False})
    out = _out(tmp_path)
    assert module.main(["keys", "--out", str(out)]) == 0
    assert module.main(["run", FLAG, "--out", str(out), "--env", "x"]) == 0
    assert json.loads((out / "results.json").read_text())["N01"]["primero"] == {"salta": False}


@pytest.mark.parametrize("flag", [[], [FLAG]])
@pytest.mark.parametrize(
    ("name", "cmd"), [("recorte002", "seedream"), ("recorte002", "outline"), ("recorte003", "run")]
)
def test_the_historical_paid_commands_are_closed(
    runner: Any,
    name: str,
    cmd: str,
    flag: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = runner(name)
    argv = [cmd, *flag, "--env", "x", "--out", str(tmp_path), "--", "photo.jpg"]
    assert module.main(argv) == 2
    assert "cerrada" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())
