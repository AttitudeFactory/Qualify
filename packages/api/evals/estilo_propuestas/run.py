"""Rounds of brand style proposals through the PRODUCTION executor (m-25042555): the same prompt,
call, checks and drawing as `creative-worker`, over invented businesses, with memory instead of
the database and a folder instead of R2.

It SPENDS MONEY (Claude Opus 5.5, ~US$0.24 a round). Without `--i-have-spend-authorization` it
only quotes. `TOTAL_CAP_USD` is a hard cap on EVERY run together, whatever its `--out`: one ledger
outside every checkout (`qualify_api.evals.ledger`) keeps what each call may cost before it is sent
and what it cost after, so an interrupted call counts for its whole quote. Only `--create-ledger`
creates it, which does nothing else, and without it nothing is spent. A round starts only if its
own guard (US$0.50) still fits. What a round leaves is in its own folder, `<case>/<round>/`: a
reused `--out` never answers for another round. The verdict rule and the dev/test split are in
`README.md`, written before any run.

    just eval-estilo-propuestas
    just eval-estilo-propuestas --split dev --images <dir> --out <dir> --i-have-spend-authorization
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

from qualify_creative.brand_system.proposals import PROPOSALS_PROMPT_VERSION, split_proposals
from qualify_creative.logo_shape import image_size

from qualify_api import claude_tools
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.creative import brand_style_rounds as br
from qualify_api.creative.brand_style_samples import MIN_PHOTO_SIDE, Material, SamplePhoto
from qualify_api.creative.job_queue import KIND_BRAND_STYLE_ROUND, SEEDREAM_PRO_POOL
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext
from qualify_api.evals.ledger import Purse

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))  # the tests load this file on its own

import calificar  # noqa: E402

#: Every run together, ever.
TOTAL_CAP_USD = Decimal("2.60")
LEDGER = "estilo_propuestas"
EXPECTED_USD = Decimal("0.24")
#: The test does not start unless this many times its estimate is left: half a test decides nothing.
RESERVE = Decimal("1.5")
TENANT = UUID("a0000000-0000-4000-8000-0000250425e0")
#: `least_distinct` of a round with fewer than two valid proposals: there is no pair.
NO_PAIR = "no aplica"
#: Errors of the render a round forgives, and the wait after each.
MAX_HICCUPS = 5
HICCUP_SECONDS = 5.0


class Folder:
    """The R2 door over a folder, with one of its own for each round, as in production; `files`
    are the case's own images."""

    def __init__(self, root: Path, files: dict[str, Path]) -> None:
        self.root, self.files = root, files

    def _path(self, key: str) -> Path:
        return self.files.get(key) or self.root.joinpath(*key.split("/")[-2:])

    def open_object(self, _tenant: UUID, key: str) -> io.BytesIO:
        return io.BytesIO(self._path(key).read_bytes())

    def put_media(self, _tenant: UUID, key: str, fileobj: Any, _content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:  # the bucket refuses an overwrite too
            handle.write(fileobj.read())


class PurseLedger:
    """The executor's ledger over the purse."""

    def __init__(self, purse: Purse, case: str) -> None:
        self.purse, self.case = purse, case
        self.checked: set[int] = set()

    def record(self, one: br.StyleRound, *, cost_usd: Decimal, **_: Any) -> bool:
        self.purse.write(str(one.id), cost_usd, f"ronda {self.case}")
        return True

    def hold_check(self, one: br.StyleRound, n: int, **_: Any) -> bool:
        if n in self.checked:
            return False
        self.checked.add(n)
        self.purse.write(f"{one.id}:{n}", ai.CHECK_CAP_USD, f"revision {self.case} {n}")
        return True

    def settle_check(self, one: br.StyleRound, n: int, check: dict[str, Any]) -> None:
        cost = Decimal(check["cost_usd"])
        self.purse.write(f"{one.id}:{n}", cost, f"revision {self.case} {n}")


class PurseRounds(br.MemoryRoundRepository):
    """Holds the quote of a round before its call: whatever stops the run, it stays counted."""

    def __init__(self, purse: Purse, case: str) -> None:
        super().__init__()
        self.purse, self.case = purse, case

    def start_request(
        self, tenant_id: UUID, round_id: UUID, *, at: datetime, quoted_usd: Decimal
    ) -> bool:
        self.purse.write(str(round_id), quoted_usd, f"ronda {self.case}")
        return super().start_request(tenant_id, round_id, at=at, quoted_usd=quoted_usd)

    def clear_request(self, tenant_id: UUID, round_id: UUID) -> None:
        self.purse.write(str(round_id), Decimal(0), f"ronda {self.case}")
        super().clear_request(tenant_id, round_id)


def load_cases(
    split: str, only: list[str] | None = None, path: Path = HERE / "cases.json"
) -> list[dict[str, Any]]:
    cases = json.loads(path.read_text("utf-8"))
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


def photo_sizes(images: Path, case: dict[str, Any]) -> list[str]:
    """`<width>x<height>` of each product photo, in the order of the case."""
    sizes = [image_size(path.read_bytes()) for path in case_images(images, case)[1:]]
    return [f"{width}x{height}" for width, height in sizes]


def too_small(images: Path, cases: list[dict[str, Any]]) -> list[str]:
    """The photos the product itself refuses, by its own minimum."""
    return [
        f"{case['id']}/{n}.jpg {size}"
        for case in cases
        for n, size in enumerate(photo_sizes(images, case), 1)
        if min(map(int, size.split("x"))) < MIN_PHOTO_SIDE
    ]


def least_distinct(docs: list[dict[str, Any]]) -> int | str:
    """In how many of the five traits the two most alike proposals differ."""
    if len(docs) < 2:
        return NO_PAIR
    pairs = combinations([traits(d) for d in docs], 2)
    return min((sum(a != b for a, b in zip(x, y, strict=True)) for x, y in pairs))


def run_case(
    case: dict[str, Any],
    images: Path,
    out: Path,
    purse: Purse,
    *,
    draw: Any,
    client: Any,
    checker: Any,
) -> dict[str, Any]:
    """One round, as the worker runs it. Never raises: an error is a row."""
    found, keys = material(case, case_images(images, case))
    repo, docs = PurseRounds(purse, case["id"]), {}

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
        ledger=PurseLedger(purse, case["id"]),
        budget=lambda _t, _b: None,
        claude_client=client,
        check_client=checker,
        draw=draw,
        save_version=save,
        enabled=lambda _t: True,
    )
    confirmed = [UUID(photo.media_id) for photo in found.photos]
    one = service.request_more(
        TENANT, uuid4(), request_key=case["id"], user_id=None, photo_ids=confirmed
    )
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
    row |= {"round": str(one.id), "photos_px": photo_sizes(images, case)}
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
    answer = out / case["id"] / str(one.id) / "answer.json"
    raw = json.loads(answer.read_text("utf-8"))["text"] if row["accepted"] else ""
    return row | {"texts": texts(raw, row["accepted"])}


def report(rows: list[dict[str, Any]], cases: int, purse: Purse) -> dict[str, Any]:
    """What code can count. The people's columns decide the rest (README)."""
    asked = br.REQUESTED_N * len(rows)
    valid = sum(len(r["accepted"]) for r in rows)
    costs = [Decimal(r["cost_usd"]) for r in rows]
    alike = [r["least_distinct"] for r in rows if len(r["accepted"]) > 1]
    return {
        "prompt_version": PROPOSALS_PROMPT_VERSION,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "complete": len(rows) == cases and not any(r["error"] for r in rows),
        "rounds": len(rows),
        "valid": f"{valid}/{asked}",
        "valid_share": round(valid / asked, 3) if asked else None,
        "least_distinct": min(alike, default=NO_PAIR),
        "repeated_layouts": sum(
            calificar.repeated([a["doc"] for a in r["accepted"]]) for r in rows
        ),
        "texts": {
            kind: [sum(r["texts"][kind][at] for r in rows) for at in (0, 1)]
            for kind in ("etiquetas", "cinta", "nombres")
        },
        "with_words": sum(
            any(a["doc"]["tone"].get(kind) for kind in ("tags", "ticker"))
            for r in rows
            for a in r["accepted"]
        ),
        "by_case": [
            {
                "case": r["case"],
                "photos_px": r.get("photos_px"),
                "valid": len(r["accepted"]),
                "least_distinct": r["least_distinct"] if len(r["accepted"]) > 1 else NO_PAIR,
            }
            for r in rows
        ],
        "cost_usd_max": str(max(costs, default=Decimal(0))),
        "cost_usd_mean": str(round(sum(costs, Decimal(0)) / len(costs), 4)) if costs else None,
        "call_seconds": [r.get("call_seconds") for r in rows],
        "every_run_usd": str(purse.spent),
    }


def texts(raw: str, accepted: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Of the kept proposals: how many of their own texts are left, and how many they came with."""
    asked = split_proposals(raw, wanted=br.REQUESTED_N)
    count = {"etiquetas": [0, 0], "cinta": [0, 0], "nombres": [0, 0]}
    for style in accepted:
        before, after = asked[style["n"] - 1] or {}, style["doc"]
        for doc, at in ((after, 0), (before, 1)):
            tone = doc.get("tone") or {}
            count["etiquetas"][at] += len(tone.get("tags") or {})
            count["cinta"][at] += len(tone.get("ticker") or [])
        count["nombres"][0] += after["name"] == before.get("name")
        count["nombres"][1] += 1
    return count


def main(
    argv: list[str] | None = None,
    *,
    draw: Any = None,
    client: Any = None,
    checker: Any = None,
    ready: Callable[[], bool] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--only", nargs="*", help="beginnings of case ids")
    parser.add_argument("--cases", type=Path, help="dev only: real businesses, outside the repo")
    parser.add_argument("--images", type=Path, help="<case>/logo.png and <case>/<n>.jpg")
    parser.add_argument("--out", type=Path, help="outside the repo")
    parser.add_argument("--max-usd", type=Decimal, default=TOTAL_CAP_USD)
    parser.add_argument("--render-url", default="http://localhost:3200")
    parser.add_argument("--create-ledger", action="store_true", help="once per machine; free")
    parser.add_argument("--verdict", action="store_true", help="read the marks in --out; free")
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.max_usd > TOTAL_CAP_USD:
        parser.error(f"--max-usd cannot pass US${TOTAL_CAP_USD}")
    purse = Purse(LEDGER, args.max_usd)
    if args.create_ledger:
        purse.create()
        print(f"{purse.path}: US${purse.spent} spent so far")
        return 0
    if args.cases and (args.split != "dev" or args.cases.resolve().is_relative_to(HERE.parents[3])):
        parser.error("--cases is only for dev, and its file stays outside the repo")
    cases = load_cases(args.split, args.only, args.cases or HERE / "cases.json")
    if args.verdict:
        if args.out is None:
            parser.error("--verdict needs --out")
        return _verdict(args)
    cap = br.round_cap_usd()
    left = f"US${purse.left} left" if purse.path.is_file() else "no ledger (--create-ledger)"
    print(
        f"{len(cases)} rounds ({args.split}), {PROPOSALS_PROMPT_VERSION}: "
        f"~US${EXPECTED_USD * len(cases)} [H], worst US${cap * len(cases)}, "
        f"{left} of US${args.max_usd} for every run together"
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
    if small := too_small(args.images, cases):
        parser.error(f"photos under {MIN_PHOTO_SIDE} px, as the product: {', '.join(small)}")
    if args.split == "test":
        paid = {r["case"] for r in _rows(args)}
        needed = RESERVE * EXPECTED_USD * sum(c["id"] not in paid for c in cases)
        if purse.left < needed:
            parser.error(
                f"the test needs US${needed} left (x{RESERVE}), and there is US${purse.left}"
            )
    ready = ready or (ai._render_ready(args.render_url) if draw is None else lambda: True)
    if not ready():  # before paying
        parser.error(f"the render service at {args.render_url} cannot draw yet")
    draw = draw or ai.render_drawer(args.render_url)
    args.out.mkdir(parents=True, exist_ok=True)
    with purse.alone():  # stops here without a ledger that can be read
        _run(args, cases, cap, purse, draw=draw, client=client, checker=checker, ready=ready)
    return 0


def _rows(args: argparse.Namespace) -> list[dict[str, Any]]:
    """The rounds of this prompt version already in `--out`."""
    results = args.out / f"results-{args.split}.jsonl"
    if not results.exists():
        return []
    rows = [json.loads(line) for line in results.read_text("utf-8").splitlines()]
    return [r for r in rows if r["prompt_version"] == PROPOSALS_PROMPT_VERSION]


def _verdict(args: argparse.Namespace) -> int:
    summary = json.loads((args.out / f"report-{args.split}.json").read_text("utf-8"))
    whole = load_cases(args.split, path=args.cases or HERE / "cases.json")
    said = calificar.verdict(_rows(args), summary, args.out, rounds=len(whole))
    text = json.dumps(said, ensure_ascii=False, indent=1)
    (args.out / f"veredicto-{args.split}.json").write_text(text, "utf-8")
    print(text)
    return 0


def _run(
    args: argparse.Namespace,
    cases: list[dict[str, Any]],
    cap: Decimal,
    purse: Purse,
    *,
    draw: Any,
    client: Any,
    checker: Any,
    ready: Callable[[], bool],
) -> None:
    results = args.out / f"results-{args.split}.jsonl"
    rows = _rows(args)
    paid = {r["case"] for r in rows}
    claude_tools.configure_consumption_sink(lambda _record: None)  # no database here
    try:
        for case in cases:
            if case["id"] in paid:
                continue  # a round is asked for once per prompt version
            if cap > purse.left:
                print(f"stopped: US${purse.spent} spent, a round may cost US${cap}")
                break
            if not ready():  # it died since the last round: nothing paid from here on is drawn
                print(f"stopped before {case['id']}: the render service cannot draw")
                break
            row = run_case(
                case,
                args.images,
                args.out,
                purse,
                draw=draw,
                client=client or ai._claude,
                checker=checker or ai._check_claude,
            )
            rows.append(row)
            with results.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(
                f"{case['id']}: {row['status']} {len(row['accepted'])}/4 US${row['cost_usd']}, "
                f"photos {' '.join(row['photos_px'])}"
            )
    finally:
        claude_tools.configure_consumption_sink(None)
        whole = load_cases(args.split, path=args.cases or HERE / "cases.json")
        if not calificar.write_sheets(rows, whole, args.out, args.split):
            print("the sheets already have marks: they stay as they are")
        summary = report(rows, len(cases), purse)
        (args.out / f"report-{args.split}.json").write_text(json.dumps(summary, indent=1), "utf-8")
        print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    raise SystemExit(main())
