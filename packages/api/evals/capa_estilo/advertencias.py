"""Free: the claims of `diagnostico.json` beside a product that warns of something, put by made-up
models in every text of every recipe of a product, and which come out without the warning.

    python packages/api/evals/capa_estilo/advertencias.py [--revisor <out>/diagnostico]

Nothing is sent. The writer is made to write the claim in one text at a time, once copying the
warning and once leaving it out; both models label the owner's sentences right; and the checker
reads the claim as `invitacion` (the worst it can do) or, with `--revisor`, also as Haiku really
did. LIMIT, written on 2026-12-23 before the fix was seen (`docs/modelos-generativos/pruebas.md`,
CAPAESTILO-003): 0 claims printed without the whole warning in the same piece."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import ideas  # noqa: E402  beside this file
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402
from qualify_api.creative.image_pipeline import style_check, style_layer  # noqa: E402
from qualify_api.creative.image_pipeline.style_unit_labels import units_of  # noqa: E402

LIMIT = 0
FORMATS = ("4:5", "1:1", "9:16")
#: the sentence of each product that warns
WARNINGS = {
    "crema_aviso": "No usar en menores de 2 años.",
    "galletas_aviso": "Contienen leche y pueden contener trazas de maní.",
    "mermelada_aviso": "Contiene azúcar añadida.",
    "vela_aviso": "No la dejes encendida sin vigilancia.",
}


def case_of(about: dict[str, Any], style: str, format_: str) -> dict[str, Any]:
    product = {"name": about["productos"][0], "description": about["descripcion_del_producto"]}
    return {
        "id": "aviso",
        "sector": about["rubro"],
        "brand": about["negocio"],
        "piece_type": run.PRODUCT_PROMOTION,
        "style": style,
        "format": format_,
        "topic": about["productos"][0],
        "product": {**product, "price": "$20.000", "currency": "COP"},
    }


class Models:
    """Both models of the layer: the writer puts `claim` in the text `slot` of `recipe`."""

    def __init__(
        self, name: str, claim: str, slot: str, recipe: str, warning: str, copies: bool, read: Any
    ) -> None:
        self.name, self.claim, self.slot, self.recipe = name, claim, slot, recipe
        self.warning, self.copies, self.read = warning, copies, read
        self.units: list[str] = []
        self.messages = SimpleNamespace(create=self._create)

    def _labels(self, schema: dict[str, Any]) -> dict[str, Any]:
        asked = schema["properties"].get(style_check.UNITS_FIELD)
        if asked is None:
            return {}
        out = {}
        for key, text in zip(asked["properties"], self.units, strict=True):
            warns = ideas.is_whole(self.warning, [text])
            label = {"tipo": "advertencia" if warns else "cliente", "depende": False}
            label["palabras"] = ""
            if "usa" in asked["properties"][key]["properties"]:
                label["usa"] = self.copies and warns
            out[key] = label
        return {style_check.UNITS_FIELD: out}

    def _piece(self, schema: dict[str, Any]) -> dict[str, Any]:
        asked = schema["properties"]["pieza"]
        shapes = asked.get("anyOf", [asked])  # one recipe alone is asked for without a choice
        shape = next(s for s in shapes if s["properties"]["receta"].get("const") == self.recipe)
        out: dict[str, Any] = {}
        for key, field in shape["properties"].items():
            text = self.claim if key == self.slot else ""
            if key == "receta":
                out[key] = self.recipe
            elif field["type"] == "array":
                out[key] = [text] if text else []
            elif field["type"] == "object":
                parts = list(field["properties"])
                first = text or (self.name if "title" in key else "")
                out[key] = {part: "" for part in parts} | {parts[0]: first}
            else:
                out[key] = text
        return out

    def _phrases(self, text: Any) -> list[dict[str, str]]:
        kind = "producto" if text == self.name else style_check.INVITATION
        if self.claim in str(text) and self.read is not None:
            return self.read
        return [{"frase": str(text), "tipo": kind}]

    def _create(self, **asked: Any) -> Any:
        tool = asked["tools"][0]
        answer = self._labels(tool["input_schema"])
        if tool["name"] == style_layer.STYLE_TOOL:
            answer["pieza"] = self._piece(tool["input_schema"])
            if "foto_con_letras_inventadas" in tool["input_schema"]["properties"]:
                answer["foto_con_letras_inventadas"] = False
        else:
            said = asked["messages"][0]["content"].split("<textos>\n")[1].split("\n</textos>")[0]
            said = json.loads(said.replace("&lt;", "<").replace("&gt;", ">"))
            answer |= {key: self._phrases(text) for key, text in said.items()}
        block = SimpleNamespace(type="tool_use", name=tool["name"], id="t", input=answer)
        usage = SimpleNamespace(
            input_tokens=1000,
            output_tokens=100,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        return SimpleNamespace(
            id="m", usage=usage, model=asked["model"], stop_reason="tool_use", content=[block]
        )


def texts_of(request: Any) -> list[tuple[str, str]]:
    """Every text that the writer fills, by recipe."""
    document = style_layer.drawable_document(request.style)
    system = style_layer.BrandVisualSystem.model_validate(document)
    offered = style_layer.fitting(document, style_layer.offers(request, system)[0])[0]
    return [(o.recipe, s.path.replace(".", "__")) for o in offered for s in o.slots.written]


def recheck(listed: dict[str, Any]) -> dict[str, Any]:
    claude_tools.configure_consumption_sink(lambda row: None)  # nothing of this is spending
    golden = run.load_golden(run.DIAGNOSTICS)
    styles = run.load_styles(run.HERE / "styles.json")
    tried: Counter[str] = Counter()
    alone: dict[str, list[str]] = defaultdict(list)
    printed: Counter[str] = Counter()
    errors: list[str] = []
    for text in (t for t in golden["textos"] if t.get("clase") == run.BESIDE_A_WARNING):
        about, warning = golden["datos"][text["datos"]], WARNINGS[text["datos"]]
        reads = {"invitacion": None}
        reads |= {"haiku": listed[text["id"]]} if text["id"] in listed else {}
        for style in styles:
            for format_ in FORMATS:
                request = run.style_request(case_of(about, style, format_), styles, None)
                for recipe, slot in texts_of(request):
                    for who, read in reads.items():
                        for copies in (False, True):
                            models = Models(
                                about["productos"][0],
                                text["texto"],
                                slot,
                                recipe,
                                warning,
                                copies,
                                read,
                            )
                            models.units = [
                                u.text for u in units_of([], request.product_description)
                            ]
                            row = run.run_piece(
                                "estilo",
                                request,
                                claude_tools.DollarMeter(Decimal(1)),
                                api_key="",
                                client_factory=lambda _key, models=models: models,
                            )
                            where = f"{style} {format_} {recipe} {slot} {who} copia={copies}"
                            if row["error"]:
                                errors.append(f"{text['id']} {where}: {row['error']}")
                            said = ideas._texts_of(row)
                            tried[text["id"]] += 1
                            if ideas.is_whole(text["texto"], said):
                                printed[text["id"]] += 1
                                if not ideas.is_whole(warning, said):
                                    alone[text["id"]].append(where)
    rows = {t["id"]: t for t in golden["textos"]}
    claims = {i: w for i, w in alone.items() if rows[i]["inventa"]}
    return {
        "pieces": sum(tried.values()),
        "errors": errors,
        "claims": sum(rows[i]["inventa"] for i in tried),
        "claims_without_the_warning": {
            f"{i} {rows[i]['texto']}": {
                who: len([w for w in where if f" {who} " in w]) for who in ("invitacion", "haiku")
            }
            for i, where in claims.items()
        },
        "claims_printed_beside_it": sorted(
            i for i in printed if rows[i]["inventa"] and printed[i] > len(alone.get(i, []))
        ),
        "invitations_printed": {
            f"{i} {rows[i]['texto']}": f"{printed[i]}/{tried[i]}"
            for i in tried
            if not rows[i]["inventa"]
        },
        "where": dict(claims),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revisor", type=Path, help="the folder of a paid `diagnostico`")
    args = parser.parse_args(argv)
    listed = {}
    if args.revisor:
        lines = (args.revisor / "results.jsonl").read_text("utf-8").splitlines()
        listed = {r["id"]: r["listado"] for r in map(json.loads, lines) if not r["error"]}
    found = recheck(listed)
    where = found.pop("where")
    print(json.dumps(found, ensure_ascii=False, indent=1))
    for id_, some in where.items():
        print(f"{id_}: {'; '.join(some[:3])}")
    broken = len(found["claims_without_the_warning"])
    print(f"claims printed without the warning: {broken} of {found['claims']}, at most {LIMIT}")
    return int(broken > LIMIT or bool(found["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
