"""CAPA-ESTILO-001 (m-25042550): the style's layer (`write_style_texts`, one recipe of the
active version) against today's generic layer (`write_layers`), on the same pieces.

It SPENDS MONEY (Claude Sonnet 5.5 and Haiku 5.5). Without `--i-have-spend-authorization` it only
lists the pieces and quotes them. US$1.00 is the cap of ALL the runs together, dev, test and
repeats: `gasto.jsonl` keeps what each one spent, and before every request the piece's meter holds
only what is left. A piece that fails is a failed row and the run goes on; the same command again
runs only what is missing. The verdict's rule and the dev/test split are in README.md, written
before any run: `--split dev` (the default) is the only one to tune with.

    just eval-capa-estilo                                             # quote, free
    just eval-capa-estilo --images <dir>                              # and check the 30 photos
    just eval-capa-estilo --revisor --out <dir> --i-have-spend-authorization
    just eval-capa-estilo --images <dir> --out <dir> --i-have-spend-authorization
    just eval-capa-estilo --split test --images <dir> --out <dir> --i-have-spend-authorization
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import io
import json
import random
import secrets
import statistics
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from PIL import Image
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import SEAL_LIMITS, SlotKind, read_recipe
from qualify_creative.layer_spec import catalog, title_limit
from qualify_creative.layer_spec.text_rules import tokens

from qualify_api import claude_tools
from qualify_api.claude_tools import Attribution, ClaudeToolError, DollarMeter, Meter
from qualify_api.creative.brand_style import ActiveStyle
from qualify_api.creative.image_pipeline.layer import (
    LAYER_BUDGET_USD,
    LAYER_PROMPT_VERSION,
    MAX_IMAGE_BYTES,
    PRODUCT_PROMOTION,
    BusinessFacts,
    CatalogProduct,
    LayerRequest,
    SlideInput,
    write_layers,
)
from qualify_api.creative.image_pipeline.style_check import (
    CHECK_MODEL,
    CHECK_PROMPT_VERSION,
    unsupported,
)
from qualify_api.creative.image_pipeline.style_layer import (
    NO_RECIPE,
    STYLE_PROMPT_VERSION,
    StyleLayerRequest,
    drawable_document,
    offers,
    write_style_texts,
)

HERE = Path(__file__).parent
TENANT, BRAND, PRODUCT_ID = UUID(int=1), UUID(int=2), UUID(int=3)
LAYERS = ("estilo", "generica")
#: [H] one call with its photo; `capa-v3` measured US$0.015 (CAPA-003)
QUOTE_USD = Decimal("0.015")
#: [H] one check of the texts (1,500 tokens in, 500 out); a piece may need two
CHECK_QUOTE_USD = Decimal("0.0004")
#: the least a piece needs to start: one turn at its worst (US$0.0588 over these 30 cases)
WORST_TURN_USD = Decimal("0.06")
#: every run together, ever: not a parameter
TOTAL_USD = Decimal("1.00")
SPENT = HERE / "gasto.jsonl"
MIN_EDGE_PX = 600
_SHORT_WORDS = 3
#: the finished test runs: one per version of the style's prompt (README.md)
TEST_RUNS = HERE / "corridas_test.json"


@dataclass(frozen=True)
class Text:
    """One text as it is drawn (a headline line, a ribbon phrase…) with its slot's lengths."""

    slot: str
    text: str
    ideal: int
    maximum: int


# -- the money ----------------------------------------------------------------------------


class Purse:
    """What every run has spent. A request's worst cost is written down BEFORE it is sent and
    replaced by the real one after, so a run that dies still counts for all it held."""

    def __init__(self, path: Path, total: Decimal) -> None:
        self.path, self.total = path, total

    @property
    def spent(self) -> Decimal:
        held: dict[str, Decimal] = {}
        if self.path.is_file():
            for line in self.path.read_text("utf-8").splitlines():
                entry = json.loads(line)
                held[entry["id"]] = Decimal(entry["usd"])
        return sum(held.values(), Decimal(0))

    @property
    def left(self) -> Decimal:
        return self.total - self.spent

    def write(self, key: str, usd: Decimal, what: str) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            entry = {"id": key, "usd": str(usd), "que": what, "dia": f"{datetime.now(UTC):%F}"}
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    @contextmanager
    def alone(self) -> Iterator[None]:
        """One run at a time: two would each see the same money left."""
        with self.path.open("a", encoding="utf-8") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("another run is spending: wait for it") from None
            yield


@dataclass
class PurseMeter(DollarMeter):
    """The meter of one piece, over the purse: every request is written down before it goes."""

    purse: Purse | None = None
    key: str = ""
    what: str = ""

    def _write(self) -> None:
        if self.purse:
            self.purse.write(self.key, self.spent_usd + self.reserved_usd, self.what)

    def fit_turn(self, *args: Any, **kwargs: Any) -> tuple[int, Decimal]:
        out = super().fit_turn(*args, **kwargs)
        self._write()
        return out

    def settle_turn(self, *args: Any, **kwargs: Any) -> Decimal:
        out = super().settle_turn(*args, **kwargs)
        self._write()
        return out


def purse_meter(purse: Purse, limit: Decimal, what: str) -> PurseMeter:
    key = secrets.token_hex(6)
    return PurseMeter(min(limit, purse.left), purse=purse, key=key, what=what)


def one_try_client(api_key: str) -> Any:
    """The SDK repeats a timeout on its own and each try may be billed: here, never."""
    return claude_tools.default_client(api_key).with_options(max_retries=0)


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


def photo_problems(folder: Path | None, cases: list[dict[str, Any]]) -> list[str]:
    """What is wrong with the photos, for every case of both splits. Free, before any call: over
    the API's limit one layer would fail and the other would go on without its photo."""
    if folder is None:
        return ["--images is required: <case id>.jpg for every case"]
    out, seen = [], {}
    for case in cases:
        path = folder / f"{case['id']}.jpg"
        if not path.is_file():
            out.append(f"{path.name}: missing")
            continue
        raw = path.read_bytes()
        if len(raw) > MAX_IMAGE_BYTES:
            out.append(f"{path.name}: {len(raw)} bytes, at most {MAX_IMAGE_BYTES}")
        try:
            with Image.open(io.BytesIO(raw)) as image:
                kind, size = image.format, image.size
                image.load()  # a cut file opens, but does not decode
        except Exception as exc:  # noqa: BLE001 - whatever the decoder says, it is not a photo
            out.append(f"{path.name}: not a readable image ({type(exc).__name__})")
            continue
        if kind != "JPEG":
            out.append(f"{path.name}: it is {kind}, not JPEG")
        if min(size) < MIN_EDGE_PX:
            out.append(f"{path.name}: {size[0]}x{size[1]}, at least {MIN_EDGE_PX} px a side")
        same = seen.setdefault(hashlib.sha256(raw).hexdigest(), path.name)
        if same != path.name:
            out.append(f"{path.name}: the same photo as {same}")
    return out


def generic_request(request: StyleLayerRequest) -> LayerRequest:
    """Today's layer with the same information. It has no field for the product's description or
    the sector, so both go in the topic, its only free text about the piece (production does not
    send them today). It cannot take the style's voice or its slots' lengths."""
    base = request.base
    topic = [base.topic]
    if request.product_description:
        topic.append(f"Descripción del producto: {request.product_description}")
    if request.sector:
        topic.append(f"Rubro del negocio: {request.sector}")
    return replace(base, topic=". ".join(t.strip().rstrip(".") for t in topic))


def options(request: StyleLayerRequest) -> set[str]:
    """Every answer the style's layer may give for a piece."""
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    offered = {o.recipe for o in offers(request, system)[0]}
    return offered if request.base.piece_type == PRODUCT_PROMOTION else {*offered, NO_RECIPE}


# -- one piece, one layer -----------------------------------------------------------------


def _style_texts(request: StyleLayerRequest, result: Any) -> list[Text]:
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    out = []
    for slot in read_recipe(system, result.recipe).written:
        value = result.content  # what is drawn, a safe title or the style's ribbon included
        for name in slot.path.split("."):
            value = (value or {}).get(name)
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
        reason, unread = result.fallback_reason or "", result.check_failed or ""
        chosen = result.recipe or (NO_RECIPE if "this topic" in reason else None)
        row = {
            "chosen": chosen,
            "valid": chosen is not None,
            "fallback": reason or None,
            # the layer never raises: an API error arrives as its reason
            "error": next((r for r in (reason, unread) if r.startswith("failed: ")), None),
            "safe_title": result.safe_title,
            "check_failed": result.check_failed,
            "dropped": list(result.dropped),
            "offered": list(result.offered),
            "price": bool((result.content.get("product") or {}).get("price"))
            or bool((result.content.get("combo") or {}).get("price")),
        }
        texts = _style_texts(request, result) if result.recipe else []
    else:
        base = generic_request(request)
        result = write_layers(base, budget=meter, **call)
        spec = result.specs.get(0)
        row = {
            "chosen": spec.layout_id.value if spec else None,
            "valid": spec is not None,
            "fallback": result.failed.get(0),
            "error": None,
            "price": bool(spec and spec.price_ref),
        }
        texts = _generic_texts(base, spec) if spec else []
    row["seconds"] = round(time.monotonic() - started, 2)
    row["repairs"] = result.repairs
    row["cost_usd"] = float(meter.spent_usd)
    row["texts"] = [vars(t) for t in texts]
    return row


def wrote_nothing_as_expected(case: dict[str, Any], layer: str, row: dict[str, Any]) -> bool:
    return layer == "estilo" and row["chosen"] == NO_RECIPE and NO_RECIPE in case["expected"]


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
        deciding = [r for r in mine if r["decides"]]
        texts = sum(len(r["texts"]) for r in valid)
        seconds, costs = [r["seconds"] for r in mine], [r["cost_usd"] for r in mine]
        out[layer] = {
            "prompt_version": STYLE_PROMPT_VERSION if layer == "estilo" else LAYER_PROMPT_VERSION,
            "pieces": len(mine),
            "valid": len(valid),
            # a safe title saves the piece, not the measurement
            "written": sum(not r.get("safe_title") for r in valid),
            "unchecked": sum(bool(r.get("check_failed")) for r in mine),
            "errors": sum(bool(r["error"]) for r in mine),
            "repaired": sum(bool(r["repairs"]) for r in mine),
            "with_dropped_slots": sum(bool(r.get("dropped")) for r in mine),
            # where every answer on offer was right there is nothing to choose: counted apart
            "deciding": len(deciding),
            "right_where_it_decides": sum(bool(r["right"]) for r in deciding)
            if layer == "estilo"
            else None,
            "not_deciding": len(mine) - len(deciding),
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


def _shuffled(seed: str, case_id: str, items: tuple[Any, ...] | list[Any]) -> list[Any]:
    return random.Random(f"{seed}:{case_id}").sample(list(items), len(items))


def run(
    cases: list[dict[str, Any]],
    layers: tuple[str, ...],
    *,
    images: Path | None,
    purse: Purse,
    styles: dict[str, ActiveStyle],
    seed: str = "",
    done: frozenset[tuple[str, str]] = frozenset(),
    save: Callable[[dict[str, Any]], None] = lambda row: None,
    **call: Any,
) -> list[dict[str, Any]]:
    """Every piece through each layer but the `done` ones, never above what the purse has left. A
    piece that raises is a failed row and the run goes on; Ctrl-C ends it with what it has."""
    pieces = []
    for case in cases:  # all read before the first call: a bad case costs nothing
        path = images / f"{case['id']}.jpg" if images else None
        photo = path.read_bytes() if path and path.is_file() else None
        request = style_request(case, styles, photo)
        pieces.append((case, request, bool(options(request) - set(case["expected"]))))
    rows: list[dict[str, Any]] = []
    for case, request, decides in pieces:
        for layer in _shuffled(seed, case["id"], layers):
            if (case["id"], layer) in done:
                continue
            left = purse.left
            if left < WORST_TURN_USD:
                print(f"budget: US${left} left, not enough for another piece; stopping")
                return rows
            meter = purse_meter(purse, LAYER_BUDGET_USD, f"{case['id']} {layer}")
            stop = False
            try:
                row = run_piece(layer, request, meter, **call)
            except (Exception, KeyboardInterrupt) as exc:
                stop = isinstance(exc, KeyboardInterrupt)
                # the model refusing or never answering well is a result; anything else is an error
                known = isinstance(exc, ClaudeToolError)
                name = f"{type(exc).__name__} {getattr(exc, 'status_code', '')}".strip()
                row = {"chosen": None, "valid": False, "price": False, "repairs": 0, "texts": []}
                row |= {"fallback": str(exc)[:300] if known else name}
                row |= {"error": None if known else name, "seconds": 0.0}
                row["cost_usd"] = float(meter.spent_usd)
            if meter.refused_turns and left < LAYER_BUDGET_USD:
                row["error"] = "the run's cap cut this piece"
            row = {"id": case["id"], "layer": layer, **row, "expected": case["expected"]}
            row |= {"decides": decides, **judge(case, layer, row)}
            rows.append(row)
            save(row)
            if stop:
                return rows
    return rows


def _write_csv(path: Path, header: list[str], lines: list[list[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows([header, *lines])


def review_sheet(
    rows: list[dict[str, Any]], cases: list[dict[str, Any]], out: Path, seed: str
) -> None:
    """`revision.csv` for a person, who fills `invento` and `se_lee`: each piece's two versions in
    a random order and nothing that names the layer. `clave.csv` says which is which.

    An empty version is not shown: it would say which layer it is. If «ninguna» was right there is
    nothing to compare and the case leaves the sheet; if not, the key says `sin pieza` and that
    version counts as `se_lee` 0."""
    sheet, key = [], []
    for case in cases:
        product = case.get("product") or {}
        given = [product.get("name"), product.get("description"), *case["facts"].values()]
        mine = [r for r in rows if r["id"] == case["id"]]
        nothing = any(wrote_nothing_as_expected(case, r["layer"], r) for r in mine)
        for row in _shuffled(f"{seed}:hoja", case["id"], mine):
            texts = " / ".join(t["text"] for t in row["texts"])
            if nothing or not texts:
                note = row["error"] or ("no se compara" if nothing else "sin pieza")
                key.append(["", row["id"], row["layer"], row["chosen"] or "", note])
                continue
            number = len(sheet) + 1
            about = [case["sector"], case["topic"], " · ".join(g for g in given if g)]
            new = " ".join(row["new_words"])
            sheet.append([number, row["id"], *about, texts, new, "", ""])
            key.append([number, row["id"], row["layer"], row["chosen"] or "", row["error"] or ""])
    columns = "fila pieza rubro tema datos textos palabras_nuevas invento se_lee".split()
    _write_csv(out / "revision.csv", columns, sheet)
    _write_csv(out / "clave.csv", ["fila", "pieza", "capa", "eligio", "nota"], key)


# -- the second check, on its own --------------------------------------------------------------


def run_checker(
    golden: dict[str, Any], split: str, purse: Purse, out: Path, client: Any
) -> dict[str, Any]:
    """`style_check` over `revisor.json`, one text a call: what it misses and what it refuses."""
    who = Attribution(tenant_id=TENANT, brand_id=BRAND, feature="capa-de-texto")
    rows = []
    for case in (c for c in golden["textos"] if c["split"] == split):
        meter = purse_meter(purse, WORST_TURN_USD, f"revisor {case['id']}")
        row: dict[str, Any] = {**case, "found": None, "error": None}
        try:
            row["found"] = unsupported(
                {"texto": case["texto"]},
                golden["datos"][case["datos"]],
                client=client,
                attribution=who,
                budget=meter,
                meter=Meter(CHECK_MODEL),
            ).get("texto", [])
        except Exception as exc:  # noqa: BLE001 - a failed row, and the run goes on
            row["error"] = f"{type(exc).__name__}: {exc}"[:200]
        row["cost_usd"] = float(meter.spent_usd)
        rows.append(row)
    read = [r for r in rows if r["error"] is None]
    summary = {
        "prompt_version": CHECK_PROMPT_VERSION,
        "split": split,
        "texts": len(rows),
        "errors": len(rows) - len(read),
        "invented": sum(r["inventa"] for r in read),
        "missed": [r["id"] for r in read if r["inventa"] and not r["found"]],
        "said": sum(not r["inventa"] for r in read),
        "refused": [r["id"] for r in read if not r["inventa"] and r["found"]],
        "spent_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "rows": rows,
    }
    (out / f"revisor-{split}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), "utf-8"
    )
    return summary


def _versions(split: str) -> dict[str, str]:
    return {
        "split": split,
        "estilo": STYLE_PROMPT_VERSION,
        "revision": CHECK_PROMPT_VERSION,
        "generica": LAYER_PROMPT_VERSION,
    }


def _earlier(out: Path, split: str) -> tuple[list[dict[str, Any]], str]:
    """The good rows and the seed of an unfinished run in `out`, so a repeat pays only for what
    is missing."""
    path = out / "report.json"
    if not path.is_file():
        return [], secrets.token_hex(8)
    report_ = json.loads(path.read_text("utf-8"))
    if report_["versions"] != _versions(split):
        raise SystemExit(f"{out} has another split or prompt version: use another --out")
    lines = (out / "results.jsonl").read_text("utf-8").splitlines()
    return [r for r in map(json.loads, lines) if not r["error"]], report_["seed"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--cases", type=Path, default=HERE / "cases.json")
    parser.add_argument("--styles", type=Path, default=HERE / "styles.json")
    parser.add_argument("--images", type=Path, help="<case id>.jpg; never in the repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--revisor", action="store_true", help="only the second check")
    parser.add_argument("--layer", choices=[*LAYERS, "ambas"], help="dev: estilo; test: ambas")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--only", nargs="*", help="beginnings of case ids")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)

    every = json.loads(args.cases.read_text("utf-8"))["cases"]
    cases = [c for c in every if c["split"] == args.split]
    if args.only:
        cases = [c for c in cases if c["id"].startswith(tuple(args.only))]
    cases = cases[: args.limit or None]
    chosen = args.layer or ("estilo" if args.split == "dev" else "ambas")
    layers = LAYERS if chosen == "ambas" else (chosen,)
    calls = len(cases) * len(layers)
    quote = calls * QUOTE_USD + ("estilo" in layers) * len(cases) * 2 * CHECK_QUOTE_USD
    golden = json.loads((HERE / "revisor.json").read_text("utf-8"))
    if args.revisor:
        calls = sum(c["split"] == args.split for c in golden["textos"])
        quote = calls * CHECK_QUOTE_USD
    purse = Purse(SPENT, TOTAL_USD)
    print(
        f"{args.split}: {calls} pieces to write or check, ~US${quote:.3f} [H] without repairs; "
        f"US${purse.left:.4f} left of US${TOTAL_USD} for every run together"
    )
    bad_photos = [] if args.revisor else photo_problems(args.images, every)
    if not args.i_have_spend_authorization:
        if args.images:
            print("\n".join(bad_photos) or f"{len(every)} photos are right")
        print("quote only: nothing was sent")
        return 0
    if args.split == "test" and not args.revisor:
        if args.only or args.limit or chosen != "ambas":
            print("test runs whole and with both layers")
            return 2
        finished = json.loads(TEST_RUNS.read_text("utf-8"))
        if any(r["estilo"] == STYLE_PROMPT_VERSION for r in finished):
            print(f"test already ran with {STYLE_PROMPT_VERSION}: see README.md")
            return 2
    if args.out is None:
        print("--out is required")
        return 2
    if bad_photos:
        print("\n".join(["the photos are not right, nothing was sent:", *bad_photos]))
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    claude_tools.configure_consumption_sink(lambda row: None)  # no ledger row from an eval
    api_key = claude_tools.api_key_from_env()
    with purse.alone():
        if args.revisor:
            summary = run_checker(golden, args.split, purse, args.out, one_try_client(api_key))
            print({k: v for k, v in summary.items() if k != "rows"})
            return 1 if summary["errors"] else 0
        return _run_pieces(args, cases, layers, purse, api_key)


def _run_pieces(
    args: argparse.Namespace,
    cases: list[dict[str, Any]],
    layers: tuple[str, ...],
    purse: Purse,
    api_key: str,
) -> int:
    rows, seed = _earlier(args.out, args.split)
    asked = {(c["id"], layer) for c in cases for layer in layers}
    rows = [r for r in rows if (r["id"], r["layer"]) in asked]
    done = frozenset((r["id"], r["layer"]) for r in rows)
    calls = len(cases) * len(layers)
    try:
        with (args.out / "results.jsonl").open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()

            def save(row: dict[str, Any]) -> None:
                rows.append(row)
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                # the layer is not named: whoever watches may be the one who reviews
                note = f" ERROR {row['error']}" if row["error"] else ""
                print(f"{len(rows)}/{calls} {row['id']} US${row['cost_usd']:.4f}{note}")

            run(
                cases,
                layers,
                images=args.images,
                purse=purse,
                styles=load_styles(args.styles),
                seed=seed,
                done=done,
                save=save,
                api_key=api_key,
                client_factory=one_try_client,
            )
    finally:  # whatever happened, what was paid for is written down
        complete = len(rows) == calls and not any(r["error"] for r in rows)
        summary = {
            "versions": _versions(args.split),
            "complete": complete,
            "seed": seed,
            "spent_usd": round(sum(r["cost_usd"] for r in rows), 6),
            "every_run_usd": str(purse.spent),
            "layers": report(rows),
        }
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        (args.out / "report.json").write_text(text, "utf-8")
        review_sheet(rows, cases, args.out, seed)
    if args.split == "test" and complete:
        finished = [*json.loads(TEST_RUNS.read_text("utf-8")), _versions("test")]
        TEST_RUNS.write_text(json.dumps(finished, indent=1) + "\n", "utf-8")
    state = "complete" if complete else "INCOMPLETE: the same command runs what is missing"
    print(f"US${purse.spent} of US${TOTAL_USD} spent, {state}: {args.out}")
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
