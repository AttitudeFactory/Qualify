"""DISENOLIBRE-001, arm B of the blind test: Claude designs each Instagram piece as free HTML/CSS,
sees the rendered PNG and fixes it. No person touches a piece.

It SPENDS MONEY (Claude Opus 5.6). Without `--i-have-spend-authorization` it only lists the cases
and the caps. `--budget-usd` is the cap of ALL the runs together, in one ledger outside every
checkout (`qualify_api.evals.ledger`), and no piece may pass US$0.75 of it. A piece is one case in
one `--out` with the same inputs: its cap and its row count only its own calls, so a moved or
renamed `--out` loses that count (the total cap still holds). Every call is priced
at its worst before it is made. One attempt per case: a case with a row in `results.jsonl` is never
done again, and a paid answer saved in `--out` is replayed, not bought again. `--workers` cases
run at a time; a call waits when the others' holds leave it less than it could get alone.

    python packages/api/evals/diseno_libre/run.py --cases <cases.json>             # free
    python packages/api/evals/diseno_libre/run.py --create-ledger                  # once, free
    python packages/api/evals/diseno_libre/run.py --cases <cases.json> --out <dir> \
        --i-have-spend-authorization

The prompts and the checks of the HTML are the product's (`creative/image_pipeline/free_prompt.py`
and `free_page.py`). Here every file goes in as a `data:` URI, a CSP allows nothing else and Chrome
resolves no host. This bench does not run the product's checks of the wording nor measure the
price (`free_checks.py`): a person reads the pieces.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image
from qualify_creative.pricing import JsonPricingTable

from qualify_api import claude_tools
from qualify_api.claude_tools import Attribution, ModelConfig
from qualify_api.creative.image_pipeline.free_page import Page, build_page, read_answer
from qualify_api.creative.image_pipeline.free_prompt import (
    MAX_REVIEWS,
    MAX_TOKENS,
    MIN_TOKENS,
    MODEL,
    PIECE_USD,
    PROMPT_VERSION,
    REVIEW,
    SYSTEM,
    Order,
    Photo,
    first_turn,
    review_turn,
)
from qualify_api.evals.ledger import Purse, one_try_client

HERE = Path(__file__).parent
PRICING_VERSION = "v13"
LEDGER = "diseno_libre"
BUDGET_USD = Decimal("7.50")
MAX_WORKERS = 4
SIZES = {"4x5": (1080, 1350), "9x16": (1080, 1920)}
SAFE = {"4x5": (64, 64, 1016, 1286), "9x16": (64, 270, 1016, 1536)}
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

# -- the HTML ------------------------------------------------------------------------------

_IN_CSS = re.compile(r"url\(\s*(['\"]?|&#x27;|&quot;)asset:([A-Za-z0-9_-]+)\1\s*\)", re.IGNORECASE)
_IN_LINK = re.compile(r"((?:src|href)=\")asset:([A-Za-z0-9_-]+)(\")")


def with_files(page: Page, assets: dict[str, str], faces: str = "") -> str:
    """The checked page as Chrome opens it here: every file a `data:` URI and a CSP that allows
    nothing else. In the product the render service does this (`free_still/document.ts`).
    `assets`: name -> data URI."""
    csp = "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'"
    document = _IN_CSS.sub(lambda m: f"url({assets[m[2]]})", page.html)
    document = _IN_LINK.sub(lambda m: f"{m[1]}{assets[m[2]]}{m[3]}", document)
    return document.replace(
        "<head>",
        f'<head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{csp}">'
        f"<style>{faces}</style>",
        1,
    )


# -- the files -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Brand:
    name: str
    palette: Any
    fonts: list[dict[str, Any]]
    logo: Path
    references: list[Path]


def load_cases(path: Path) -> tuple[Brand, list[dict[str, Any]]]:
    """Every file and name checked before any money is spent. Paths are relative to the file."""
    raw = json.loads(path.read_text("utf-8"))

    def file(value: str) -> Path:
        found = path.parent / Path(value).expanduser()
        if not found.is_file():
            raise ValueError(f"missing file: {found}")
        return found

    def image(value: str) -> Path:
        found = file(value)
        with Image.open(found) as opened:
            opened.verify()
        return found

    given = raw["brand"]
    fonts = [{**font, "path": file(font["path"])} for font in given["fonts"]]
    for font in fonts:
        if font["path"].suffix.lower() not in (".ttf", ".otf", ".woff", ".woff2"):
            raise ValueError(f"not a font: {font['path']}")
        if not re.fullmatch(r"[\w -]+", font["family"]):
            raise ValueError(f"font family {font['family']!r}")
    brand = Brand(
        given["name"],
        given["palette"],
        fonts,
        image(given["logo"]),
        [image(item) for item in given.get("reference_images", [])],
    )
    cases, seen = [], set()
    for case in raw["cases"]:
        key = case["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key in seen:
            raise ValueError(f"case id {key!r}: letters, digits, _ or -, once each")
        seen.add(key)
        if case["format"] not in SIZES:
            raise ValueError(f"{key}: format is one of {sorted(SIZES)}")
        facts = case.get("facts", {})
        for name, value in facts.items():
            if not re.fullmatch(r"[A-Za-z0-9_]+", name) or not isinstance(value, str):
                raise ValueError(f"{key}: fact {name!r} is a word with a string value")
        assets = [{**a, "path": image(a["path"])} for a in case.get("assets", [])]
        names = [a["name"] for a in assets]
        if len(set(names)) != len(names) or "logo" in names:
            raise ValueError(f"{key}: asset names are unique and `logo` is taken")
        if not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in names):
            raise ValueError(f"{key}: asset names are letters, digits, _ or -")
        cases.append({**case, "facts": facts, "assets": assets})
    return brand, cases


def data_uri(path: Path) -> str:
    kind = path.suffix.lower().lstrip(".")
    if kind in ("ttf", "otf", "woff", "woff2"):
        media = f"font/{kind}"
    else:
        with Image.open(path) as image:
            media = Image.MIME[image.format or "PNG"]
    return f"data:{media};base64,{base64.b64encode(path.read_bytes()).decode()}"


def fonts_css(fonts: list[dict[str, Any]]) -> str:
    rules = []
    for font in fonts:
        more = "".join(
            f"font-{key}:{font[key]};" for key in ("weight", "style") if font.get(key) is not None
        )
        source = data_uri(font["path"])
        rules.append(
            f'@font-face{{font-family:"{font["family"]}";src:url("{source}");'
            f"{more}font-display:block}}"
        )
    return "".join(rules)


def order(brand: Brand, case: dict[str, Any]) -> Order:
    return Order(
        request=case["request"],
        size=SIZES[case["format"]],
        safe=SAFE[case["format"]],
        brand=brand.name,
        palette=brand.palette,
        families=list(dict.fromkeys(font["family"] for font in brand.fonts)),
        facts=case["facts"],
        logo=brand.logo.read_bytes(),
        photos=[
            Photo(a["name"], a["path"].read_bytes(), a.get("description", ""))
            for a in case["assets"]
        ],
        examples=[path.read_bytes() for path in brand.references],
        price_key="precio" if "precio" in case["facts"] else None,
    )


class NotDrawn(Exception):
    """This page, not the machine: the model is told and may fix it."""


def render(page: str, size: tuple[int, int], png: Path, chrome: Path = CHROME) -> None:
    """One screenshot, on a profile that is thrown away and resolves no host. Scripts are kept out
    by the parser and the CSP: Chrome's own switch for them also stops the screenshot."""
    source = png.with_suffix(".html")
    source.write_text(page, "utf-8")
    png.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as profile:
        command = [
            str(chrome),
            "--headless=new",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={size[0]},{size[1]}",
            f"--screenshot={png.resolve()}",
            source.resolve().as_uri(),
        ]
        process = subprocess.Popen(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
        try:
            process.wait(timeout=90)
        except subprocess.TimeoutExpired as exc:
            raise NotDrawn("Chrome did not finish in 90 s") from exc
        finally:
            try:
                os.killpg(process.pid, signal.SIGTERM)  # its helpers too
            except (ProcessLookupError, PermissionError):
                pass
            process.wait(timeout=10)
    if not png.is_file():
        raise NotDrawn(f"Chrome wrote no screenshot of {source}")
    with Image.open(png) as image:
        if image.size != size:
            raise NotDrawn(f"Chrome rendered {image.size}, not {size}")


# -- the money and the loop ----------------------------------------------------------------


class OutOfBudget(Exception):
    """The total cap, not the piece's: the case stays open for a later run."""


class PieceCap(Exception):
    pass


class Stopped(Exception):
    """Another case failed or Ctrl+C: nothing new is bought."""


@dataclass(frozen=True)
class Call:
    """One kind of paid call. `DESIGN`, the default everywhere, is what this eval sends; `v7.py`
    adds another on the same ledger."""

    model: ModelConfig
    system: str
    version: str
    max_tokens: int
    #: refused, not sent, when the money left pays for fewer
    min_tokens: int
    #: `output_config.format`, for a structured answer
    format: dict[str, Any] | None = None


DESIGN = Call(MODEL, SYSTEM, PROMPT_VERSION, MAX_TOKENS, MIN_TOKENS)


def _price(unit: str, model_id: str = MODEL.model_id) -> Decimal:
    table = JsonPricingTable(PRICING_VERSION)
    return table.unit_price(model_id=model_id, unit=unit) / Decimal(1_000_000)


def usage_usd(usage: Any, model_id: str = MODEL.model_id) -> tuple[Decimal, dict[str, int]]:
    counts = {
        unit: int(getattr(usage, name, 0) or 0)
        for unit, name in (
            ("per_mtok_in", "input_tokens"),
            ("per_mtok_out", "output_tokens"),
            ("per_mtok_cache_read", "cache_read_input_tokens"),
            ("per_mtok_cache_write", "cache_creation_input_tokens"),
        )
    }
    total = sum((_price(unit, model_id) * count for unit, count in counts.items()), Decimal(0))
    return total, counts


def fit_tokens(
    input_tokens: int, piece_left: Decimal, total_left: Decimal, call: Call = DESIGN
) -> tuple[int, Decimal]:
    """(`max_tokens`, the worst the call can bill), or the cap that refuses it."""
    price_in = _price("per_mtok_in", call.model.model_id)
    price_out = _price("per_mtok_out", call.model.model_id)
    held = price_in * int(input_tokens * 1.02 + 200)
    room = min(piece_left, total_left) - held
    tokens = min(call.max_tokens, int(room / price_out))
    if tokens < call.min_tokens:
        raise (OutOfBudget if total_left < piece_left else PieceCap)()
    return tokens, held + price_out * tokens


def piece_what(case_id: str, folder: Path, digest: str) -> str:
    """How the ledger names one piece's entries: the case, its folder under --out and its inputs."""
    piece = hashlib.sha256(f"{folder.resolve()}|{digest}".encode()).hexdigest()[:16]
    return f"{case_id}|{PROMPT_VERSION}|{piece}"


def hold(
    purse: Purse,
    key: str,
    what: str,
    input_tokens: int,
    stop: threading.Event,
    call: Call = DESIGN,
) -> tuple[int, Decimal]:
    """`fit_tokens` and the hold in one step. While other calls are in flight, their worst-case
    holds are not money spent: wait for one to settle instead of refusing or shrinking this call."""
    with purse.changed:
        while True:
            if stop.is_set():  # also after waking up
                raise Stopped()
            piece_left = PIECE_USD - sum(purse.booked(what), Decimal(0))
            total_left = purse.left
            try:
                max_tokens, worst = fit_tokens(input_tokens, piece_left, total_left, call)
            except OutOfBudget:
                if not purse.flying:
                    raise
            else:
                if (
                    not purse.flying
                    or total_left >= piece_left
                    or max_tokens == fit_tokens(input_tokens, piece_left, piece_left, call)[0]
                ):
                    break
            purse.changed.wait()
        purse.write(key, worst, what)
        purse.flying += 1
    return max_tokens, worst


def _save(path: Path, answer: dict[str, Any]) -> None:
    """Whole or not at all: a cut leaves no half answer that was paid for."""
    half = path.with_suffix(".part")
    with half.open("w", encoding="utf-8") as handle:
        json.dump(answer, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    half.replace(path)


def ask(
    client: Any,
    content: list[dict[str, Any]],
    purse: Purse,
    case_id: str,
    saved: Path,
    digest: str,
    stop: threading.Event,
    call: Call = DESIGN,
) -> dict[str, Any]:
    """One paid call: held in the ledger at its worst before it goes; its answer is in `saved`
    before the ledger comes down to its cost. A cut in between leaves the hold, never a free
    answer that is bought again."""
    messages = [{"role": "user", "content": content}]
    model = call.model
    shape = {"format": call.format} if call.format else {}
    counted = client.messages.count_tokens(
        model=model.model_id,
        system=call.system,
        messages=messages,
        **({"output_config": shape} if shape else {}),
    )
    key, what = os.urandom(6).hex(), piece_what(case_id, saved.parent, digest)
    max_tokens, _ = hold(purse, key, what, counted.input_tokens, stop, call)
    try:
        started = time.monotonic()
        try:
            response = claude_tools.messages_create(
                client,
                model,
                attribution=Attribution.no_business(
                    "eval-diseno-libre", prompt_version=call.version
                ),
                model=model.model_id,
                max_tokens=max_tokens,
                system=call.system,
                messages=messages,
                output_config={"effort": model.effort, **shape},
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if status is not None and 400 <= status < 500:
                purse.write(key, Decimal(0), what)  # refused at the door: nothing was billed
            raise
        usd, tokens = usage_usd(response.usage, model.model_id)
        answer = {
            "text": "".join(b.text for b in response.content if getattr(b, "type", None) == "text"),
            "stop_reason": response.stop_reason,
            "model_served": getattr(response, "model", None),
            "tokens": tokens,
            "max_tokens": max_tokens,
            "usd": str(usd),
            "seconds": round(time.monotonic() - started, 1),
            "inputs": digest,
        }
        _save(saved, answer)
        purse.write(key, usd, what)
    finally:
        with purse.changed:
            purse.flying -= 1
            purse.changed.notify_all()
    return answer


def _digest(brand: Brand, case: dict[str, Any]) -> str:
    """Everything an answer depends on: another model, effort or cap is another answer."""
    files = [brand.logo, *brand.references, *[f["path"] for f in brand.fonts]]
    files += [a["path"] for a in case["assets"]]
    how = [MODEL.model_id, MODEL.effort, PROMPT_VERSION, MAX_TOKENS, MIN_TOKENS]
    said = json.dumps([how, SYSTEM, REVIEW, brand.name, brand.palette, case], default=str)
    seen = hashlib.sha256(said.encode())
    for path in files:
        seen.update(path.read_bytes())
    return seen.hexdigest()[:16]


Renderer = Callable[[str, tuple[int, int], Path], None]


def run_case(
    client: Any,
    brand: Brand,
    case: dict[str, Any],
    out: Path,
    purse: Purse,
    draw: Renderer,
    stop: threading.Event,
    digest: str | None = None,
    extra: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """`extra`: content blocks a variant adds just before the last one, the instruction, in every
    turn. A variant that adds them passes its own `digest`."""
    folder = out / case["id"]
    folder.mkdir(parents=True, exist_ok=True)
    digest = digest or _digest(brand, case)
    size = SIZES[case["format"]]
    assets = {"logo": data_uri(brand.logo)}
    assets |= {a["name"]: data_uri(a["path"]) for a in case["assets"]}
    faces = fonts_css(brand.fonts)
    wanted = order(brand, case)

    document, page, png = "", Page(), None
    final: tuple[int, Path] | None = None
    problems: list[str] = []
    violations: list[list[str]] = []
    calls: list[dict[str, Any]] = []
    approved_round: int | None = None
    current, stopped, drawing = 0, "", 0.0
    for number in range(1 + MAX_REVIEWS):
        saved = folder / f"round{number}.json"
        if saved.is_file():
            answer = json.loads(saved.read_text("utf-8"))
            if answer["inputs"] != digest:
                raise SystemExit(f"{folder} holds answers to other inputs: use another --out")
        else:
            content = (
                review_turn(wanted, document, png.read_bytes() if png else None, problems)
                if number
                else first_turn(wanted)
            )
            content = [*content[:-1], *extra, content[-1]]
            try:
                answer = ask(client, content, purse, case["id"], saved, digest, stop)
            except PieceCap:
                stopped = "piece_cap"
                break
        calls.append(answer)
        if answer["stop_reason"] in ("refusal", "max_tokens"):
            stopped = answer["stop_reason"]
            break
        returned, approved = read_answer(answer["text"])
        if returned is None:
            # a yes to a page with problems is no approval; with nothing better, it is asked again
            if approved and problems and not final:
                continue
            if approved and not problems:
                approved_round = current
            stopped = "" if approved else "no_html"
            break
        document, current = returned, number
        page = build_page(document, case["facts"], assets)
        problems, png = list(page.problems), None
        if page.unsafe:
            (folder / f"round{number}.rejected.txt").write_text(document, "utf-8")
        else:
            drawn = folder / f"round{number}.png"
            started = time.monotonic()
            try:
                draw(with_files(page, assets, faces), size, drawn)
            except NotDrawn as exc:
                problems.append(f"el diseño no se pudo dibujar, hazlo más simple ({exc})")
            else:
                png = drawn
            drawing += time.monotonic() - started
        violations.append(problems)
        if png and not problems:
            final = (number, png)

    if final:
        shutil.copyfile(final[1], folder / "final.png")
    return {
        "id": case["id"],
        "format": case["format"],
        "status": "ok" if final else "failed",
        "reason": "" if final else stopped or "no render without violations",
        "stopped": stopped,
        "approved": approved_round is not None,
        "approved_round": approved_round,
        "final_round": final[0] if final else None,
        "rounds": len(calls),
        "model": MODEL.model_id,
        "effort": MODEL.effort,
        "max_tokens": MAX_TOKENS,
        "models_served": sorted({c["model_served"] for c in calls if c["model_served"]}),
        "prompt_version": PROMPT_VERSION,
        "pricing_version": PRICING_VERSION,
        "inputs": digest,
        "usd": str(sum(purse.booked(piece_what(case["id"], folder, digest)), Decimal(0))),
        "seconds": round(sum(c["seconds"] for c in calls) + drawing, 1),
        "calls": [
            {k: c[k] for k in ("usd", "seconds", "tokens", "max_tokens", "stop_reason")}
            for c in calls
        ],
        "violations": violations,
    }


def run(
    client: Any,
    brand: Brand,
    cases: list[dict[str, Any]],
    out: Path,
    purse: Purse,
    draw: Renderer = render,
    workers: int = 1,
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    lines = results.read_text("utf-8").splitlines() if results.is_file() else []
    done = {json.loads(line)["id"] for line in lines}
    stop, saving = threading.Event(), threading.Lock()

    def halt() -> None:
        stop.set()
        with purse.changed:  # the ones waiting for money look again
            purse.changed.notify_all()

    def one(case: dict[str, Any]) -> None:
        if stop.is_set():
            return
        if case["id"] in done:
            print(f"{case['id']}: already done")
            return
        try:
            row = run_case(client, brand, case, out, purse, draw, stop)
            with saving:
                with results.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"{case['id']}: {row['status']}, {row['rounds']} calls, US${row['usd']}")
        except Stopped:
            print(f"{case['id']}: stopped before the next call. Run again to resume")
        except OutOfBudget:
            halt()
            print(f"{case['id']}: the total budget does not pay for the next call. Stopped")
        except Exception as exc:  # noqa: BLE001 — a fault of the machine, not a design
            halt()
            print(f"{case['id']}: {type(exc).__name__}: {exc}. Run again to resume")
        except BaseException:  # the ledger, other inputs, Ctrl+C: no new case either
            halt()
            raise

    if workers == 1:
        for case in cases:
            one(case)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                list(pool.map(one, cases))
            except BaseException:
                halt()
                raise
    return 1 if stop.is_set() else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--cases", type=Path, help="cases.json, outside the repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--only", nargs="*", help="case ids")
    parser.add_argument("--budget-usd", type=Decimal, default=BUDGET_USD)
    parser.add_argument(
        "--workers",
        type=int,
        choices=range(1, MAX_WORKERS + 1),
        default=MAX_WORKERS,
        help="cases at a time",
    )
    parser.add_argument("--create-ledger", action="store_true", help="once per machine; free")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    purse = Purse(LEDGER, args.budget_usd)
    if args.create_ledger:
        purse.create()
        print(f"{purse.path}: US${purse.spent} spent. Nothing was sent")
        return 0
    if args.cases is None:
        print("--cases is required")
        return 2
    brand, cases = load_cases(args.cases)
    if args.only:
        unknown = set(args.only) - {c["id"] for c in cases}
        if unknown:
            print(f"no such case: {', '.join(sorted(unknown))}")
            return 2
        cases = [c for c in cases if c["id"] in args.only]
    left = f"US${purse.left:.4f} left" if purse.path.is_file() else "no ledger (--create-ledger)"
    print(
        f"{len(cases)} cases, {MODEL.label}, at most US${PIECE_USD} a piece; "
        f"{left} of US${args.budget_usd} for every run together"
    )
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if args.out is None or args.out.resolve().is_relative_to(HERE.resolve().parents[3]):
        print("--out is required, outside the repo")
        return 2
    if not CHROME.is_file():
        print(f"no Chrome at {CHROME}. Nothing was sent")
        return 2
    claude_tools.configure_consumption_sink(lambda row: None)  # no ledger row from an eval
    with purse.alone():
        client = one_try_client(claude_tools.api_key_from_env())
        return run(client, brand, cases, args.out, purse, workers=args.workers)


if __name__ == "__main__":
    raise SystemExit(main())
