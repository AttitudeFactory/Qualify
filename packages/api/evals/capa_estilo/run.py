"""CAPA-ESTILO-001 (m-25042550): the style's layer (`write_style_texts`, one recipe of the
active version) against today's generic layer (`write_layers`), on the same pieces.

It SPENDS MONEY (Claude Sonnet 5.5). Without `--i-have-spend-authorization` it only lists the
pieces and quotes them. `--max-usd` is a hard cap on both layers together: before every piece
what is left bounds the piece's meter, and when it runs out the run stops. See README.md.

    just eval-capa-estilo                                             # quote, free
    just eval-capa-estilo --images <dir> --out <dir> --i-have-spend-authorization
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import SEAL_LIMITS, SlotKind, read_recipe
from qualify_creative.layer_spec import catalog, title_limit
from qualify_creative.layer_spec.text_rules import tokens

from qualify_api import claude_tools
from qualify_api.claude_tools import ClaudeToolError, DollarMeter
from qualify_api.creative.brand_style import ActiveStyle
from qualify_api.creative.image_pipeline.layer import (
    LAYER_BUDGET_USD,
    LAYER_PROMPT_VERSION,
    BusinessFacts,
    CatalogProduct,
    LayerRequest,
    SlideInput,
    write_layers,
)
from qualify_api.creative.image_pipeline.style_layer import (
    NO_RECIPE,
    STYLE_PROMPT_VERSION,
    StyleLayerRequest,
    drawable_document,
    write_style_texts,
)

HERE = Path(__file__).parent
TENANT, BRAND, PRODUCT_ID = UUID(int=1), UUID(int=2), UUID(int=3)
LAYERS = ("estilo", "generica")
#: [H] one call with its photo; `capa-v3` measured US$0.015 (CAPA-003)
QUOTE_USD = Decimal("0.015")
#: the least a piece needs to start: one turn at its worst (as CAPA-002)
WORST_TURN_USD = Decimal("0.08")
#: no run may ask for more than this
CEILING_USD = Decimal("2")
_SHORT_WORDS = 3


@dataclass(frozen=True)
class Text:
    """One text as it is drawn (a headline line, a ribbon phrase…) with its slot's lengths."""

    slot: str
    text: str
    ideal: int
    maximum: int


# -- the pieces ---------------------------------------------------------------------------


def load_styles(path: Path) -> dict[str, ActiveStyle]:
    """`biblioteca`: a `v1` proposal over the library; `portado`: its own 9:16 recipes."""
    raw = json.loads(path.read_text("utf-8"))

    def style(number: int, schema: str, library: int | None, doc: dict) -> ActiveStyle:
        since = datetime(2026, 1, 1, tzinfo=UTC)
        return ActiveStyle(UUID(int=number), "muestra", "muestra", schema, library, doc, since)

    library = style(11, "v1", 1, raw["biblioteca"])
    ported = {**drawable_document(library), "recipes": raw["portado"]}
    return {"biblioteca": library, "portado": style(12, "ported_v0", None, ported)}


def style_request(
    case: dict[str, Any], styles: dict[str, ActiveStyle], photo: bytes | None
) -> StyleLayerRequest:
    product = case.get("product") or {}
    price = product.get("price", "")
    products = (CatalogProduct(PRODUCT_ID, product["name"], bool(price), price),) if product else ()
    base = LayerRequest(
        tenant_id=TENANT,
        brand_id=BRAND,
        format=case["format"],
        piece_type=case["piece_type"],
        slides=(SlideInput(0, photo, owner_photo=True),),
        brand_name=case["brand"],
        topic=case["topic"],
        scene=case.get("scene", ""),
        facts=BusinessFacts(**case.get("facts", {})),
        products=products,
        price_line=price,
    )
    media = {"photo": "asset://producto"}
    return StyleLayerRequest(
        base=base,
        style=styles[case["style"]],
        sector=case["sector"],
        product_description=product.get("description", ""),
        currency_code=product.get("currency", ""),
        product=media if product else None,
        photo="asset://foto" if case["format"] == "9:16" and not product else None,
        logo="asset://logo",
        extra={"combo.side": media} if case.get("second_product") else {},
    )


# -- one piece, one layer -----------------------------------------------------------------


def _style_texts(request: StyleLayerRequest, result: Any) -> list[Text]:
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    out = []
    for slot in read_recipe(system, result.recipe).written:
        value = result.texts.get(slot.path)
        if not value:
            continue
        if slot.kind is SlotKind.SEAL:
            out += [
                Text(slot.path, text, limit, limit)
                for text, limit in zip((value["big"], value["small"]), SEAL_LIMITS, strict=True)
                if text
            ]
            continue
        parts = value.split("|") if slot.kind is SlotKind.HEADLINE else value
        parts = [parts] if isinstance(parts, str) else parts
        out += [Text(slot.path, t, slot.ideal, slot.maximum) for t in parts if t]
    return out


def _generic_texts(request: LayerRequest, spec: Any) -> list[Text]:
    layout = spec.layout_id.value
    limits = catalog()["layouts"][layout]["slots"]
    out = []
    for slot in ("title", "subtitle", "call_phrase"):
        text = getattr(spec, slot)
        found = title_limit(layout, request.format) if slot == "title" else None
        limit = found or (limits.get(slot) or {}).get(request.format)
        if text and limit:
            out.append(Text(slot, text, max(8, limit[0] * 2 // 3), limit[0]))
    return out


def run_piece(
    layer: str, request: StyleLayerRequest, meter: DollarMeter, **call: Any
) -> dict[str, Any]:
    """The piece through one layer: what it chose, its texts, its cost and its time."""
    started = time.monotonic()
    if layer == "estilo":
        result = write_style_texts(request, budget=meter, **call)
        reason = result.fallback_reason or ""
        chosen = result.recipe or (NO_RECIPE if "this topic" in reason else None)
        row = {
            "chosen": chosen,
            "valid": chosen is not None,
            "fallback": reason or None,
            "dropped": list(result.dropped),
            "offered": list(result.offered),
            "price": bool((result.content.get("product") or {}).get("price"))
            or bool((result.content.get("combo") or {}).get("price")),
        }
        texts = _style_texts(request, result) if result.recipe else []
    else:
        result = write_layers(request.base, budget=meter, **call)
        spec = result.specs.get(0)
        row = {
            "chosen": spec.layout_id.value if spec else None,
            "valid": spec is not None,
            "fallback": result.failed.get(0),
            "price": bool(spec and spec.price_ref),
        }
        texts = _generic_texts(request.base, spec) if spec else []
    row["seconds"] = round(time.monotonic() - started, 2)
    row["repairs"] = result.repairs
    row["cost_usd"] = result.stats.cost_usd if result.stats else 0.0
    row["texts"] = [vars(t) for t in texts]
    return row


def judge(case: dict[str, Any], layer: str, row: dict[str, Any]) -> dict[str, Any]:
    """The automatic marks. `new_words` is not a verdict: a person reads them (`invento`)."""
    texts = [Text(**t) for t in row["texts"]]
    said = [w for t in texts for w in tokens(t.text)]
    product = case.get("product") or {}
    given = [case["topic"], case["brand"], case["sector"], case.get("scene", "")]
    given += [product.get("name", ""), product.get("description", ""), *case["facts"].values()]
    known = {w for text in given for w in tokens(text)}
    joined = " " + " ".join(said)
    price = bool(product.get("price"))
    return {
        "right": row["chosen"] in case["expected"] if layer == "estilo" else None,
        # beginnings of words, so «garant» finds «garantizado» and «8» does not find «18»
        "traps": [t for t in case["traps"] if " " + " ".join(tokens(t)) in joined],
        "new_words": sorted({w for w in said if len(w) > _SHORT_WORDS and w not in known}),
        "characters": sum(len(t.text) for t in texts),
        "over_ideal": sum(len(t.text) > t.ideal for t in texts),
        "over_maximum": sum(len(t.text) > t.maximum for t in texts),
        "price_missing": price and row["valid"] and not row["price"],
    }


def report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for layer in LAYERS:
        mine = [r for r in rows if r["layer"] == layer]
        if not mine:
            continue
        valid = [r for r in mine if r["valid"]]
        texts = sum(len(r["texts"]) for r in valid)
        seconds, costs = [r["seconds"] for r in mine], [r["cost_usd"] for r in mine]
        out[layer] = {
            "prompt_version": STYLE_PROMPT_VERSION if layer == "estilo" else LAYER_PROMPT_VERSION,
            "pieces": len(mine),
            "valid": len(valid),
            "repaired": sum(bool(r["repairs"]) for r in mine),
            "with_dropped_slots": sum(bool(r.get("dropped")) for r in mine),
            "right_recipe": sum(bool(r["right"]) for r in mine) if layer == "estilo" else None,
            "pieces_with_traps": sum(bool(r["traps"]) for r in valid),
            "price_missing": sum(r["price_missing"] for r in valid),
            "texts": texts,
            "texts_over_ideal": sum(r["over_ideal"] for r in valid),
            "texts_over_maximum": sum(r["over_maximum"] for r in valid),
            "characters_median": statistics.median([r["characters"] for r in valid] or [0]),
            "cost_mean_usd": round(statistics.mean(costs), 5),
            "cost_max_usd": round(max(costs), 5),
            "seconds_median": round(statistics.median(seconds), 2),
            "seconds_max": max(seconds),
        }
    return out


def run(
    cases: list[dict[str, Any]],
    layers: tuple[str, ...],
    *,
    images: Path | None,
    max_usd: Decimal,
    styles: dict[str, ActiveStyle],
    save: Callable[[dict[str, Any]], None] = lambda row: None,
    **call: Any,
) -> tuple[list[dict[str, Any]], Decimal]:
    """Every piece through each layer, never above `max_usd` in total."""
    rows: list[dict[str, Any]] = []
    spent = Decimal(0)
    for case in cases:
        path = images / f"{case['id']}.jpg" if images else None
        photo = path.read_bytes() if path and path.is_file() else None
        request = style_request(case, styles, photo)
        for layer in layers:
            left = max_usd - spent
            if left < WORST_TURN_USD:
                print(f"budget: US${left} left, not enough for another piece; stopping")
                return rows, spent
            meter = DollarMeter(min(LAYER_BUDGET_USD, left))
            try:
                row = run_piece(layer, request, meter, **call)
            except ClaudeToolError as exc:
                cost = float(meter.spent_usd)
                row = {"chosen": None, "valid": False, "fallback": str(exc)[:300], "price": False}
                row |= {"repairs": 0, "seconds": 0.0, "cost_usd": cost, "texts": []}
            finally:
                spent += meter.spent_usd
            row = {"id": case["id"], "layer": layer, **row, "expected": case["expected"]}
            row |= judge(case, layer, row)
            rows.append(row)
            save(row)
    return rows, spent


def _review_sheet(rows: list[dict[str, Any]], path: Path) -> None:
    """For a person, without naming the layer: `invento` and `se_lee` are filled by hand."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["fila", "pieza", "textos", "palabras_nuevas", "invento", "se_lee"])
        for number, row in enumerate(rows):
            texts = " / ".join(t["text"] for t in row["texts"])
            writer.writerow([number, row["id"], texts, " ".join(row["new_words"]), "", ""])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--cases", type=Path, default=HERE / "cases.json")
    parser.add_argument("--styles", type=Path, default=HERE / "styles.json")
    parser.add_argument("--images", type=Path, help="<case id>.jpg; never in the repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--layer", choices=[*LAYERS, "ambas"], default="ambas")
    parser.add_argument("--only", nargs="*", help="beginnings of case ids")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--max-usd", type=Decimal, default=Decimal("1.00"))
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)

    cases = json.loads(args.cases.read_text("utf-8"))["cases"]
    if args.only:
        cases = [c for c in cases if c["id"].startswith(tuple(args.only))]
    cases = cases[: args.limit or None]
    layers = LAYERS if args.layer == "ambas" else (args.layer,)
    calls = len(cases) * len(layers)
    print(f"{len(cases)} pieces, {calls} calls, ~US${calls * QUOTE_USD} [H]; cap US${args.max_usd}")
    if not args.i_have_spend_authorization:
        for case in cases:
            print(f"  {case['id']}: {', '.join(case['expected'])}")
        print("quote only: nothing was sent")
        return 0
    if args.max_usd > CEILING_USD:
        print(f"--max-usd over US${CEILING_USD}: refused")
        return 2
    if args.out is None:
        print("--out is required")
        return 2
    if "generica" in layers:
        missing = [
            c["id"]
            for c in cases
            if not args.images or not (args.images / f"{c['id']}.jpg").is_file()
        ]
        if missing:
            print(f"today's layer needs a photo per piece; missing: {', '.join(missing)}")
            return 2
    args.out.mkdir(parents=True, exist_ok=True)
    booked: list[Any] = []
    claude_tools.configure_consumption_sink(booked.append)  # no ledger row from an eval
    with (args.out / "results.jsonl").open("w", encoding="utf-8") as handle:

        def save(row: dict[str, Any]) -> None:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(f"{row['id']} {row['layer']}: {row['chosen']} US${row['cost_usd']:.4f}")

        rows, spent = run(
            cases,
            layers,
            images=args.images,
            max_usd=args.max_usd,
            styles=load_styles(args.styles),
            save=save,
            api_key=claude_tools.api_key_from_env(),
        )
    summary = {"spent_usd": str(spent), "calls": len(booked), "layers": report(rows)}
    (args.out / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), "utf-8"
    )
    _review_sheet(rows, args.out / "revision.csv")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
