"""Rounds of brand style proposals through the PRODUCTION executor (m-25042555): the same prompt,
call, checks and drawing as `creative-worker`, over invented businesses, with memory instead of
the database and a folder instead of R2.

It SPENDS MONEY (Claude Opus 5.5, ~US$0.24 a round). Without `--i-have-spend-authorization` it
only quotes. `TOTAL_CAP_USD` is a hard cap on everything ever spent with the same `--out`: a round
starts only if its own guard (US$0.50) still fits. The verdict rule and the dev/test split are in
`README.md`, written before any run.

    just eval-estilo-propuestas
    just eval-estilo-propuestas --split dev --images <dir> --out <dir> --i-have-spend-authorization
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

from qualify_creative.brand_system.proposals import PROPOSALS_PROMPT_VERSION, SAMPLE_PIECES
from qualify_creative.logo_shape import image_size

from qualify_api import claude_tools
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.creative import brand_style_rounds as br
from qualify_api.creative.brand_style_samples import Material, SamplePhoto
from qualify_api.creative.job_queue import KIND_BRAND_STYLE_ROUND, SEEDREAM_PRO_POOL
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext

HERE = Path(__file__).parent
TOTAL_CAP_USD = Decimal("2.00")
EXPECTED_USD = Decimal("0.24")
TENANT = UUID("a0000000-0000-4000-8000-0000250425e0")
TRAITS = 5
#: Errors of the render a round forgives, and the wait after each.
MAX_HICCUPS = 5
HICCUP_SECONDS = 5.0


class Folder:
    """The R2 door over a folder; `files` are the case's own images."""

    def __init__(self, root: Path, files: dict[str, Path]) -> None:
        self.root, self.files = root, files

    def _path(self, key: str) -> Path:
        return self.files.get(key) or self.root / key.rsplit("/", 1)[-1]

    def open_object(self, _tenant: UUID, key: str) -> io.BytesIO:
        return io.BytesIO(self._path(key).read_bytes())

    def put_media(self, _tenant: UUID, key: str, fileobj: Any, _content_type: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._path(key).write_bytes(fileobj.read())


class Spend:
    """Everything booked with this `--out`, on disk before anything else happens."""

    def __init__(self, out: Path) -> None:
        self.path = out / "gasto.json"
        self.rows: dict[str, str] = (
            json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        )

    @property
    def total(self) -> Decimal:
        return sum((Decimal(v) for v in self.rows.values()), Decimal(0))

    def record(self, one: br.StyleRound, *, cost_usd: Decimal, **_: Any) -> bool:
        if str(one.id) in self.rows:
            return False
        self.rows[str(one.id)] = str(cost_usd)
        self.path.write_text(json.dumps(self.rows, indent=1), "utf-8")
        return True


def load_cases(split: str, only: list[str] | None = None) -> list[dict[str, Any]]:
    cases = json.loads((HERE / "cases.json").read_text("utf-8"))
    return [
        c
        for c in cases
        if c["split"] == split and (not only or any(c["id"].startswith(o) for o in only))
    ]


def case_images(images: Path, case: dict[str, Any]) -> list[Path]:
    """`<case>/logo.png` and `<case>/<n>.jpg`, one per product."""
    folder = images / case["id"]
    return [
        folder / "logo.png",
        *(folder / f"{n}.jpg" for n in range(1, len(case["products"]) + 1)),
    ]


def material(case: dict[str, Any], files: list[Path]) -> tuple[Material, dict[str, Path]]:
    keys = {f"logo-{case['id']}": files[0]}
    photos = []
    for product, path in zip(case["products"], files[1:], strict=True):
        media = str(uuid5(TENANT, f"{case['id']}/{path.name}"))
        keys[media] = path
        width, height = image_size(path.read_bytes())
        photos.append(
            SamplePhoto(
                product_id=media,
                media_id=media,
                object_key=media,
                width=width,
                height=height,
                **product,
            )
        )
    found = Material(
        business_name=case["business_name"],
        sector=case["sector"],
        country=case["country"],
        city=case["city"],
        logo_key=f"logo-{case['id']}",
        logo_from_profile=case["logo_from_profile"],
        palette=case["palette"],
        photos=photos,
        product_names=[p.name for p in photos],
        owner_words=case["owner_words"],
    )
    return found, keys


def traits(doc: dict[str, Any]) -> tuple[str, ...]:
    return (
        doc["typography"]["display"]["family"],
        doc["background"]["variant"],
        doc["colors"]["background"].lower(),
        doc["components"]["product_frame"]["variant"],
        doc["recipes"]["product_hero"],
    )


def least_distinct(docs: list[dict[str, Any]]) -> int:
    """In how many of the five traits the two most alike proposals differ."""
    pairs = combinations([traits(d) for d in docs], 2)
    return min((sum(a != b for a, b in zip(x, y, strict=True)) for x, y in pairs), default=TRAITS)


def run_case(
    case: dict[str, Any], images: Path, out: Path, spend: Spend, *, draw: Any, client: Any
) -> dict[str, Any]:
    """One round, as the worker runs it. Never raises: an error is a row."""
    found, keys = material(case, case_images(images, case))
    repo, docs = br.MemoryRoundRepository(), {}

    def save(*, version: brand_style.NewStyleVersion, **_: Any) -> UUID:
        version_id = uuid5(TENANT, brand_style.check_version(version))
        docs[version_id] = version.doc
        names = (version.doc["name"], version.doc["style_family"])
        repo.versions.setdefault(version_id, (version.round_id or uuid4(), *names))
        return version_id

    service = br.BrandStyleRounds(repo, read_material=lambda _t, _b: found, enabled=lambda _t: True)
    executor = ai.BrandStyleRoundExecutor(
        repo=repo,
        objects=Folder(out / case["id"], keys),
        ledger=spend,
        budget=lambda _t, _b: None,
        claude_client=client,
        draw=draw,
        save_version=save,
        enabled=lambda _t: True,
    )
    one = service.request_more(TENANT, uuid4(), request_key=case["id"], user_id=None)
    job = JobContext(
        job_id=uuid4(),
        tenant_id=TENANT,
        draft_id=None,
        kind=KIND_BRAND_STYLE_ROUND,
        revision=1,
        position=0,
        vendor_model=SEEDREAM_PRO_POOL,
        lane="immediate",
        vendor_priority=0,
        deadline=None,
        brand_style_round_id=one.id,
    )
    row: dict[str, Any] = {"case": case["id"], "split": case["split"], "error": None}
    started = time.monotonic()
    try:
        task = executor.submit(job)
        row["call_seconds"] = round(time.monotonic() - started, 1)
        hiccups = 0
        while True:
            try:
                if executor.poll(job, task).terminal:
                    break
            except Exception:  # noqa: BLE001 — the paid answer is kept: the drawing is tried again
                hiccups += 1
                if hiccups > MAX_HICCUPS:
                    raise
                time.sleep(HICCUP_SECONDS)
        executor.finish(job, task, SUCCEEDED)
    except Exception as exc:  # noqa: BLE001 — reported, and the run goes on
        executor.finish(job, None, "failed")
        row["error"] = f"{type(exc).__name__}: {exc}"[:300]
    done = repo.rounds[one.id]
    row |= {
        "prompt_version": PROPOSALS_PROMPT_VERSION,
        "status": done.status,
        "fail_reason": done.fail_reason,
        "quoted_usd": str(done.quoted_usd),
        "cost_usd": str(done.cost_usd),
        "accepted": [
            {"n": a.n, "doc": docs[a.version_id], "samples": sorted(a.samples)}
            for a in done.accepted
        ],
        "discarded": [{"n": d.n, "reasons": d.reasons} for d in done.discarded],
        "least_distinct": least_distinct([docs[a.version_id] for a in done.accepted]),
    }
    return row


def report(rows: list[dict[str, Any]], cases: int, spend: Spend) -> dict[str, Any]:
    """What code can count. The people's columns decide the rest (README)."""
    asked = br.REQUESTED_N * len(rows)
    valid = sum(len(r["accepted"]) for r in rows)
    costs = [Decimal(r["cost_usd"]) for r in rows]
    return {
        "prompt_version": PROPOSALS_PROMPT_VERSION,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "complete": len(rows) == cases and not any(r["error"] for r in rows),
        "rounds": len(rows),
        "valid": f"{valid}/{asked}",
        "valid_share": round(valid / asked, 3) if asked else None,
        "least_distinct": min((r["least_distinct"] for r in rows), default=None),
        "cost_usd_max": str(max(costs, default=Decimal(0))),
        "cost_usd_mean": str(round(sum(costs, Decimal(0)) / len(costs), 4)) if costs else None,
        "call_seconds": [r.get("call_seconds") for r in rows],
        "spent_with_this_out_usd": str(spend.total),
    }


def write_review(rows: list[dict[str, Any]], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            "caso,n,etiquetas,cinta,imagenes,invento,precio_mal,publicable,nota".split(",")
        )
        for row in rows:
            for style in row["accepted"]:
                tone = style["doc"]["tone"]
                pieces = [f"{row['case']}/{style['n']}-{piece}.jpg" for piece in SAMPLE_PIECES]
                tags = " · ".join((tone.get("tags") or {}).values())
                ribbon = " · ".join(tone.get("ticker") or [])
                line = [row["case"], style["n"], tags, ribbon, " ".join(pieces)]
                writer.writerow([*line, "", "", "", ""])


def main(argv: list[str] | None = None, *, draw: Any = None, client: Any = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--only", nargs="*", help="beginnings of case ids")
    parser.add_argument("--images", type=Path, help="<case>/logo.png and <case>/<n>.jpg")
    parser.add_argument("--out", type=Path, help="outside the repo; the cap is counted here")
    parser.add_argument("--max-usd", type=Decimal, default=TOTAL_CAP_USD)
    parser.add_argument("--render-url", default="http://localhost:3200")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.max_usd > TOTAL_CAP_USD:
        parser.error(f"--max-usd cannot pass US${TOTAL_CAP_USD}")
    cases, cap = load_cases(args.split, args.only), br.round_cap_usd()
    print(
        f"{len(cases)} rounds ({args.split}), {PROPOSALS_PROMPT_VERSION}: "
        f"~US${EXPECTED_USD * len(cases)} [H], worst US${cap * len(cases)}, "
        f"total cap US${args.max_usd}"
    )
    if not args.i_have_spend_authorization:
        return 0
    if args.images is None or args.out is None:
        parser.error("a paid run needs --images and --out")
    if args.out.resolve().is_relative_to(HERE.parents[3]):
        parser.error("--out must be outside the repo")
    gone = [str(p) for c in cases for p in case_images(args.images, c) if not p.exists()]
    if gone:
        parser.error(f"missing images: {', '.join(gone)}")
    if draw is None:
        import httpx  # noqa: PLC0415

        httpx.get(f"{args.render_url}/health", timeout=10).raise_for_status()  # before paying
        draw = ai.render_drawer(args.render_url)
    args.out.mkdir(parents=True, exist_ok=True)
    spend, results = Spend(args.out), args.out / f"results-{args.split}.jsonl"
    rows = (
        [json.loads(line) for line in results.read_text("utf-8").splitlines()]
        if results.exists()
        else []
    )
    paid = {r["case"] for r in rows if r["prompt_version"] == PROPOSALS_PROMPT_VERSION}
    claude_tools.configure_consumption_sink(lambda _record: None)  # no database here
    try:
        for case in cases:
            if case["id"] in paid:
                continue  # a round is asked for once per prompt version
            if spend.total + cap > args.max_usd:
                print(f"stopped: US${spend.total} spent, a round may cost US${cap}")
                break
            row = run_case(
                case, args.images, args.out, spend, draw=draw, client=client or ai._claude
            )
            rows.append(row)
            with results.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"{case['id']}: {row['status']} {len(row['accepted'])}/4 US${row['cost_usd']}")
    finally:
        claude_tools.configure_consumption_sink(None)
        rows = [r for r in rows if r["prompt_version"] == PROPOSALS_PROMPT_VERSION]
        summary = report(rows, len(cases), spend)
        (args.out / f"report-{args.split}.json").write_text(json.dumps(summary, indent=1), "utf-8")
        write_review(rows, args.out / f"revision-{args.split}.csv")
        print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
