"""E2E-only: the paid models of an image, simulated (m-25192166). `install()` runs in the app the
harness boots (`sitecustomize`) and in the test's own process, so a piece is made by the real
code from the brief to the stored file, and drawn by the real render service. Nothing is paid and
nothing leaves the machine.

The test steers both processes through one JSON file (`QUALIFY_E2E_FAKE_STYLE` names it):
`{"switch": "on" | "off", "texts": "ok" | "down"}` — the brand's visual system, and whether the
model that writes a styled image's texts answers.
"""

from __future__ import annotations

import json
import os
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any

CONTROL_ENV = "QUALIFY_E2E_FAKE_STYLE"
PHOTO = Path(__file__).resolve().parents[3] / "packages/render/public/sample/photo-1.jpg"

_ids = count(1)
_VALUES: dict[str, Any] = {
    "title": {"linea_1": "Silla Nogal", "linea_2": "para leer"},
    "description": "Con asiento ancho y respaldo curvo.",
    "body": "Pasa a verla hoy.",
    "stamp": {"grande": "45", "chico": "cm"},
}
_EMPTY = {"object": {"linea_1": "", "linea_2": "", "grande": "", "chico": ""}, "array": []}


def control() -> dict[str, str]:
    try:
        return json.loads(Path(os.environ[CONTROL_ENV]).read_text())
    except (KeyError, OSError, ValueError):
        return {}


def _message(model: str, tool: str, answer: dict[str, Any]) -> Any:
    usage = SimpleNamespace(
        input_tokens=1_000,
        output_tokens=200,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )
    block = SimpleNamespace(type="tool_use", name=tool, input=answer, id="toolu_1")
    return SimpleNamespace(
        id=f"msg_e2e_{os.getpid()}_{next(_ids)}",
        usage=usage,
        model=model,
        stop_reason="tool_use",
        content=[block],
    )


def _style_texts(tool: dict[str, Any]) -> dict[str, Any]:
    """The first design offered (the product's own when it is there), with its texts."""
    offered = tool["input_schema"]["properties"]["pieza"]
    options = offered.get("anyOf", [offered])
    by_recipe = {o["properties"]["receta"]["const"]: o["properties"] for o in options}
    recipe = "product_hero" if "product_hero" in by_recipe else next(iter(by_recipe))
    piece: dict[str, Any] = {"receta": recipe}
    for name, slot in by_recipe[recipe].items():
        if name == "receta":
            continue
        value = _VALUES.get(name.rsplit("__", 1)[-1])
        if value is None:
            empty = _EMPTY.get(slot["type"], "")
            value = {k: "" for k in slot["properties"]} if slot["type"] == "object" else empty
        piece[name] = value
    return {"foto_con_letras_inventadas": False, "pieza": piece}


def _listed(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The text checker's phrases: what our own rules see is a claim, the rest an invitation."""
    from qualify_api.creative.image_pipeline import style_check
    from qualify_creative.layer_spec.text_rules import tokens

    sent = kwargs["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
    answer = {}
    for slot, text in json.loads(sent).items():
        found, rest = list(style_check.seen_by_rules(text)), [text]
        for claim in found:
            rest = [part for one in rest for part in one.split(claim)]
        answer[slot] = [{"frase": claim, "tipo": "producto"} for claim in found]
        answer[slot] += [{"frase": p, "tipo": style_check.INVITATION} for p in rest if tokens(p)]
    return answer


def _layer(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Today's look: a title and the product's price."""
    import re

    asked = json.dumps(kwargs["messages"], default=str) + json.dumps(kwargs["tools"])
    priced = re.search(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", asked)
    slide = {
        "position": 0,
        "foto": {
            "subject_box": [0.3, 0.4, 0.8, 0.9],
            "logo_in_photo": False,
            "base_has_invented_text": False,
        },
        "layout_id": "plate",
        "anchor": "top_left",
        "container_color": "surface",
        "accent_word": -1,
        "title": "Silla Nogal para leer",
        "subtitle": "",
        "call_phrase": "Pídela por WhatsApp",
        "info_blocks": [],
        "price_product_id": priced.group(0) if priced else "none",
        "highlight_kind": "none",
        "highlight_icon_id": "none",
        "highlight_word": "",
    }
    return {"slides": [slide]}


class FakeAnthropic:
    def __init__(self, **_: Any) -> None:
        self.messages = SimpleNamespace(create=self._create)

    def with_options(self, **_: Any) -> FakeAnthropic:
        return self

    def _create(self, **kwargs: Any) -> Any:
        from qualify_api.creative.image_pipeline import layer, style_check, style_layer

        name = (kwargs.get("tools") or [{"name": ""}])[0]["name"]
        if name == style_layer.STYLE_TOOL and control().get("texts") != "down":
            return _message(kwargs["model"], name, _style_texts(kwargs["tools"][0]))
        if name == style_check.CHECK_TOOL:
            return _message(kwargs["model"], name, _listed(kwargs))
        if name == layer.LAYER_TOOL:
            return _message(kwargs["model"], name, _layer(kwargs))
        raise ConnectionError(f"no simulated answer for {name or 'this call'}")


def _photo(self: Any, request: Any, *, api_key: str) -> Any:  # noqa: ARG001
    from qualify_creative.schemas import GenerationResult, Usage

    return GenerationResult(
        payload={"images": [PHOTO.read_bytes()]},
        model_id=self.model,
        provider="seedream",
        usage=Usage(pieces=1),
    )


def install() -> None:
    import anthropic
    from qualify_api.creative import brand_style_switch, composition

    os.environ.setdefault("QUALIFY_ANTHROPIC_API_KEY", "e2e-placeholder-never-valid")
    os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:9"
    os.environ[composition.ARK_KEY_ENV] = "e2e-placeholder-never-valid"
    os.environ[composition.ARK_BASE_URL_ENV] = "http://127.0.0.1:9"
    os.environ["QUALIFY_IMAGE_LAYER"] = "on"
    anthropic.Anthropic = FakeAnthropic
    composition.SeedreamImageAdapter.generate = _photo
    # the switch itself reads the environment, which another process cannot change
    brand_style_switch._parsed = lambda _raw: control().get("switch") == "on"
