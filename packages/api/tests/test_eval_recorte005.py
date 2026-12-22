"""RECORTE-005's money rules, offline: the cap holds in the vendor's transport and the paid command
refuses without authorization."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import httpx
import pytest
from PIL import Image, ImageDraw

from qualify_api import claude_tools

_EVAL = Path(__file__).resolve().parents[1] / "evals/sistema_visual/recorte005.py"
_ENV = {"QUALIFY_BYTEPLUS_ARK_API_KEY": "x"}


@pytest.fixture
def ev(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # `Product` silences the consumption ledger: registered here so that it is restored.
    monkeypatch.setattr(claude_tools, "_book_consumption", claude_tools._book_consumption)
    spec = importlib.util.spec_from_file_location("recorte005", _EVAL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "recorte005", module)
    spec.loader.exec_module(module)
    return module


def _png(background: tuple[int, int, int], spot: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (200, 200), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 149, 149), fill=(200, 40, 30))
    draw.rectangle((95, 95, 109, 109), fill=spot)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def photo(tmp_path: Path) -> Path:
    path = tmp_path / "T.jpg"
    Image.open(io.BytesIO(_png((240, 240, 240), (200, 40, 30)))).save(path)
    return path


def _seedream(sent: list[str]) -> httpx.MockTransport:
    """Both keys leave key colour inside the product, so the second one is always reached."""

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append("seedream")
        green = "pure green" in request.content.decode()
        image = _png((0, 235, 40), (20, 120, 45)) if green else _png((250, 20, 240), (130, 20, 120))
        data = [{"b64_json": base64.b64encode(image).decode()}]
        return httpx.Response(200, json={"data": data, "usage": {"generated_images": 1}})

    return httpx.MockTransport(answer)


@pytest.mark.parametrize(
    ("cap", "reached"),
    [
        ("0.0449", []),
        ("0.0899", ["seedream"]),
        ("0.09", ["seedream", "seedream"]),
    ],
)
def test_the_cap_is_checked_before_each_request_leaves(
    ev: ModuleType, photo: Path, tmp_path: Path, cap: str, reached: list[str]
) -> None:
    sent: list[str] = []
    spend = ev.Spend(tmp_path / "spend.json", Decimal(cap))
    product = ev.Product(photo, tmp_path, spend, _ENV, seedream=_seedream(sent))
    if len(reached) == 2:
        product.upload()
    else:
        with pytest.raises(ev.CapExceeded):
            product.upload()
    assert sent == reached
    assert spend.total <= spend.cap
    assert len(json.loads(spend.path.read_text()) if spend.path.exists() else []) == len(reached)


def test_a_paid_command_refuses_without_authorization(
    ev: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[Path] = []
    monkeypatch.setattr(ev, "run", lambda out, _env: calls.append(out))
    env = tmp_path / ".env"
    env.write_text("A=b\n")
    args = ["run", "--out", str(tmp_path), "--env", str(env)]
    with pytest.raises(SystemExit) as refused:
        ev.main(args)
    assert refused.value.code == 2 and calls == []
    assert "--i-have-spend-authorization" in capsys.readouterr().err
    ev.main([*args, "--i-have-spend-authorization"])
    assert calls == [tmp_path]
