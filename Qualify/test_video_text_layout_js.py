"""m-25454613: `assets/video-text-layout.js`, the final video's text layout bundled for the
editor's preview (`packages/render/preview/video-text-preview.ts`). Its sources' digest is
checked without Node; `logoBox` against Python's `logo_box` and `textLayout` with a
fixed-advance measure are run by `node`, and skipped where it is not installed."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from qualify_creative.video.logo_layer import logo_box

_ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = _ROOT / "assets" / "video-text-layout.js"
_RENDER = _ROOT / "packages" / "render"
_NODE = shutil.which("node")

needs_node = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def test_the_bundle_was_built_from_the_current_sources() -> None:
    header = _SCRIPT.read_text(encoding="utf-8").splitlines()[:4]
    sources = header[2].removeprefix("// sources: ").split()
    digest = hashlib.sha256()
    for source in sources:
        text = (_RENDER / source).read_text(encoding="utf-8")  # universal newlines: LF
        digest.update(f"{source}\0{text}\0".encode())
    assert header[3] == f"// sha256: {digest.hexdigest()}", (
        "assets/video-text-layout.js is stale: cd packages/render && npm run build:preview"
    )


def _run(body: str) -> object:
    script = (
        f"const lib = require({json.dumps(str(_SCRIPT))});\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    )
    out = subprocess.run(
        [_NODE], input=script, capture_output=True, encoding="utf-8", timeout=30, check=True
    )
    return json.loads(out.stdout)


#: (file width, file height, x, y, width): centre, corners, past the edges, very wide,
#: very tall, the smallest and largest widths the owner can pick, and halves.
_LOGOS = [
    (400, 400, 0.5, 0.5, 0.25),
    (400, 400, 0.0, 0.0, 0.25),
    (400, 400, 1.0, 1.0, 0.25),
    (400, 400, 1.0, 0.0, 0.25),
    (600, 200, 0.02, 0.99, 0.4),
    (4000, 100, 0.5, 0.5, 0.88),
    (100, 4000, 0.3, 0.7, 0.5),
    (333, 777, 0.1234, 0.8765, 0.08),
    (777, 333, 0.6789, 0.2345, 0.88),
    (3, 2, 0.5005, 0.50026, 0.0805),
]


@needs_node
def test_logo_box_is_pythons() -> None:
    cases = [
        {"x": x, "y": y, "width": w, "naturalWidth": fw, "naturalHeight": fh}
        for fw, fh, x, y, w in _LOGOS
    ]
    got = _run(f"return {json.dumps(cases)}.map((c) => lib.logoBox(c));")
    assert [(b["left"], b["top"], b["width"], b["height"]) for b in got] == [
        logo_box((fw, fh), x, y, w) for fw, fh, x, y, w in _LOGOS
    ]


def _layouts(*inputs: dict[str, object]) -> list[dict]:
    base = {
        "text": "Hoy 2x1",
        "place": "bottom",
        "layout": "scrim",
        "size": "medium",
        "bg": "transparent",
        "ink": "#FFFFFF",
        "position": None,
    }
    cases = [{**base, **given} for given in inputs]
    # every character half as wide as the letters are tall
    return _run(
        "const measure = (text, f) => [...text].length * f.size * 0.5;"
        f"return {json.dumps(cases)}.map((c) => lib.textLayout(c, measure));"
    )  # type: ignore[return-value]


def _inside_safe(got: dict) -> bool:
    x0, y0, x1, y1 = got["safe"]
    box = got["box"]
    return (
        box["x"] >= x0 - 0.5
        and box["y"] >= y0 - 0.5
        and box["x"] + box["w"] <= x1 + 0.5
        and box["y"] + box["h"] <= y1 + 0.5
    )


@needs_node
def test_text_layout_short_long_and_emoji() -> None:
    long = "Pan recién horneado todos los días desde las siete de la mañana en el centro"
    short, wrapped, emoji = _layouts({}, {"text": long}, {"text": "Hoy 2x1 🥙🔥"})
    assert [line["text"] for line in short["lines"]] == ["Hoy 2x1"]
    assert short["size"] == 112 and short["lineHeight"] > short["size"]
    assert len(wrapped["lines"]) > 1
    assert " ".join(line["text"] for line in wrapped["lines"]) == long
    assert emoji["lines"][0]["text"] == "Hoy 2x1 🥙🔥"
    assert all(got["ok"] and _inside_safe(got) for got in (short, wrapped, emoji))
    assert short["scrims"] and not short["shades"] and short["backdrop"] is None


@needs_node
def test_text_layout_each_background() -> None:
    band, fill, shadow = _layouts(
        {"layout": "band", "bg": "#112233"},
        {"layout": "brand_fill", "bg": "#CC0000"},
        {"layout": "shadow"},
    )
    assert (band["backdrop"]["x"], band["backdrop"]["w"]) == (0, 1080)
    assert band["backdrop"]["color"] == "#112233"
    assert fill["backdrop"]["color"] == "#CC0000" and fill["backdrop"]["radius"] > 0
    assert fill["backdrop"]["w"] == pytest.approx(fill["box"]["w"] + 96, abs=0.02)
    assert shadow["backdrop"] is None
    assert not (band["scrims"] or fill["scrims"] or shadow["scrims"])


@needs_node
def test_text_layout_each_size() -> None:
    small, medium, large = _layouts({"size": "small"}, {}, {"size": "large"})
    assert small["size"] < medium["size"] < large["size"]


@needs_node
def test_text_layout_moved_and_not() -> None:
    at = {"x": 0.5, "y": 0.4}
    still, moved, band, corner = _layouts(
        {},
        {"position": at},
        {"layout": "band", "position": {"x": 0.1, "y": 0.4}},
        {"position": {"x": 0.0, "y": 0.0}},
    )
    assert moved["box"]["y"] + moved["box"]["h"] / 2 == pytest.approx(0.4 * 1920, abs=0.01)
    assert (moved["size"], moved["box"]["w"]) == (still["size"], still["box"]["w"])
    assert moved["shades"] and not moved["scrims"]
    assert band["box"]["x"] + band["box"]["w"] / 2 == pytest.approx(540, abs=0.01)
    assert (corner["box"]["x"], corner["box"]["y"]) == (64, 270)


@needs_node
def test_a_word_that_does_not_fit_is_refused_with_its_reason() -> None:
    [got] = _layouts({"text": "a" * 60})
    assert got == {"ok": False, "reason": "word_too_wide"}
