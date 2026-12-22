"""RECORTE-005 (m-25042551): does the cutout rule `recorte-key-3` hold on photos nobody has seen?

It drives PRODUCT code and nothing else: `ProductCutoutService` + `ProductCutoutExecutor` (key
choice, Seedream, `judge_cut`, the second key, the outline, the best attempt) over the in-memory
repository, with R2, the database and the usage ledgers replaced by the local disk. The rules and
the bars were committed before the first paid call: ``docs/modelos-generativos/pruebas.md``
§ RECORTE-005.

Money: every POST (the adapter's own retries included) is booked in ``spend.json`` at its worst
price BEFORE it is sent and refused past ``CAP_USD``. A Seedream attempt is never refunded; an
outline is settled to what its usage billed.

    PYTHONPATH=packages/api/src:packages/shared/src:packages/creative/src \
      <venv>/bin/python packages/api/evals/sistema_visual/recorte005.py <command> ...

    replay  --stored <dir 002> <dir 003> <dir 004> --out <dir>   # free: stored pairs, dev data
    keys    --out <dir>                                          # free: photos/*.jpg
    run     --out <dir> --env <.env> --i-have-spend-authorization   # paid: the product path
    outline --out <dir> --env <.env> --i-have-spend-authorization   # paid: «otra forma»
    blind   --out <dir>                                          # free: anonymous sheets to judge
    report  --out <dir>                                          # free: joins labels.json

``run`` and ``outline`` print only ids and money: the path that made each image stays unread until
the labels are written.
"""

from __future__ import annotations

import argparse
import io
import json
import random
import time
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import httpx2
from PIL import Image, ImageDraw
from qualify_creative import product_cutout as pc

from qualify_api import claude_tools
from qualify_api.creative import product_cutout_ai as ai
from qualify_api.creative import product_cutouts as cutouts
from qualify_api.creative.job_queue import KIND_PRODUCT_CUTOUT, SEEDREAM_PRO_POOL
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext

CAP_USD = Decimal("1.20")
LIGHT, DARK = (255, 243, 220), (42, 14, 63)
#: The cutout on a 1080 px piece, and that piece as a phone shows it.
PIECE, PRODUCT_SIDE, PHONE = 1080, 860, 540
BLIND_SEED = 25042551
PAID = ("run", "outline")


# --- money ------------------------------------------------------------------------------


class CapExceeded(RuntimeError):
    """The next POST could take the run over its cap: it was not sent."""


class Spend:
    """Append-only, on disk; the worst case is booked before the POST leaves."""

    def __init__(self, path: Path, cap: Decimal = CAP_USD) -> None:
        self.path, self.cap = path, cap
        self.rows: list[dict[str, Any]] = json.loads(path.read_text()) if path.exists() else []
        self.refused = False

    @property
    def total(self) -> Decimal:
        return sum((Decimal(r["usd"]) for r in self.rows), Decimal(0))

    def save(self) -> None:
        self.path.write_text(json.dumps(self.rows, indent=1))

    def book(self, label: str, worst: Decimal) -> dict[str, Any]:
        if self.refused or self.total + worst > self.cap:
            self.refused = True
            raise CapExceeded(f"{label}: {self.total} + {worst} > {self.cap}")
        row = {"label": label, "usd": str(worst), "status": "sent", "at": time.strftime("%FT%T")}
        self.rows.append(row)
        self.save()
        return row

    def settle(self, label: str, real: Decimal) -> None:
        """An answered outline costs what its usage says, never more than what was booked."""
        row = next(r for r in reversed(self.rows) if r["label"] == label)
        if row["status"] == "200" and real <= Decimal(row["usd"]):
            row["usd"] = str(real)
            self.save()


class _Capped:
    """A transport that books every POST at its worst price before letting it leave. A failed
    or refused-by-the-vendor POST keeps that price."""

    def __init__(self, spend: Spend, label: str, worst: Decimal, inner: Any) -> None:
        self._inner = inner
        self._spend, self._label, self._worst = spend, label, worst

    def handle_request(self, request: Any) -> Any:
        if request.method != "POST":
            return self._inner.handle_request(request)
        row = self._spend.book(self._label, self._worst)
        try:
            response = self._inner.handle_request(request)
            response.read()
        except Exception as exc:
            row["status"] = type(exc).__name__
            self._spend.save()
            raise
        row["status"] = str(response.status_code)
        self._spend.save()
        return response

    def close(self) -> None:
        self._inner.close()


class CappedTransport(_Capped, httpx.BaseTransport):
    """For the Seedream adapter, which speaks `httpx`."""

    def __init__(self, spend: Spend, label: str, worst: Decimal, inner: Any = None) -> None:
        super().__init__(spend, label, worst, inner or httpx.HTTPTransport())


class CappedClaudeTransport(_Capped, httpx2.BaseTransport):
    """For the Anthropic SDK, which speaks `httpx2`."""

    def __init__(self, spend: Spend, label: str, worst: Decimal, inner: Any = None) -> None:
        super().__init__(spend, label, worst, inner or httpx2.HTTPTransport())


# --- the product, over the local disk ---------------------------------------------------


class Disk:
    """`CutoutObjects` on a folder: nothing reaches R2."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        return self.folder / key.rsplit("/", 1)[-1]

    def open_object(self, tenant_id: UUID, object_key: str) -> io.BytesIO:
        return io.BytesIO(self.path(object_key).read_bytes())

    def put_seasonal_media(self, *args: Any, attempt: int, **_: Any) -> str:
        _tenant, _brand, _folder, media, ext, file = args[:6]
        key = f"recortes/{media}-{attempt}.{ext}"
        self.path(key).write_bytes(file.read())
        return key


class Booked:
    """The product's usage ledger, kept in memory and used to settle the outline."""

    def __init__(self, spend: Spend, label: str) -> None:
        self.spend, self.label = spend, label

    def record(self, cutout: cutouts.Cutout, *, cost_usd: Decimal, **_: Any) -> bool:
        if cutout.is_outline:
            self.spend.settle(f"{self.label}.contorno", cost_usd)
        return True


class Product:
    """One photo through the product, exactly as the worker does it."""

    def __init__(
        self,
        photo: Path,
        out: Path,
        spend: Spend,
        env: dict[str, str],
        *,
        seedream: httpx.BaseTransport | None = None,
        claude: httpx2.BaseTransport | None = None,
    ) -> None:
        from qualify_creative.adapters.byteplus_ark import BASE_URL, SeedreamImageAdapter

        from qualify_api.evals.byteplus_eval_guard import resolve_eval_key

        # The consumption ledger writes to Postgres: an evaluation never does.
        claude_tools._book_consumption = lambda *a, **k: None  # type: ignore[assignment]
        self.label, self.spend = photo.stem, spend
        self.tenant, self.brand, self.media = uuid4(), uuid4(), uuid4()
        self.disk = Disk(out / "objects" / photo.stem)
        self.repo = cutouts.MemoryCutoutRepository()
        key = f"catalog/{self.media}.jpg"
        self.disk.path(key).write_bytes(photo.read_bytes())
        self.repo.photos[self.media] = cutouts.CutoutPhoto(
            self.media, self.tenant, self.brand, uuid4(), "Producto", key, True
        )
        self.service = cutouts.ProductCutoutService(self.repo, enabled=lambda _t: True)
        self.executor = ai.ProductCutoutExecutor(
            service=self.service,
            repo=self.repo,
            adapter=SeedreamImageAdapter(
                model=pc.CUTOUT_MODEL,
                base_url=env.get("QUALIFY_BYTEPLUS_ARK_BASE_URL") or BASE_URL,
                transport=CappedTransport(
                    spend, f"{self.label}.clave", pc.cutout_quote_usd(), seedream
                ),
            ),
            objects=self.disk,
            ledger=Booked(spend, self.label),
            budget=lambda _t, _b: None,
            seedream_key=lambda _t, _b: resolve_eval_key(env).value,
            # The product's own client (no SDK retries, its timeout) over the capped transport.
            claude_client=lambda api_key: ai._claude(api_key).with_options(
                http_client=httpx2.Client(
                    transport=CappedClaudeTransport(
                        spend, f"{self.label}.contorno", ai.outline_quote_usd(), claude
                    )
                )
            ),
            claude_key=lambda: env[claude_tools.API_KEY_ENV],
            enabled=lambda _t: True,
        )

    def drain(self) -> None:
        """What the runner does with every job: submit, then finish."""
        while self.repo.jobs:
            cutout_id = self.repo.jobs.pop(0)
            job = JobContext(
                job_id=uuid4(),
                tenant_id=self.tenant,
                draft_id=None,
                kind=KIND_PRODUCT_CUTOUT,
                revision=1,
                position=0,
                vendor_model=SEEDREAM_PRO_POOL,
                lane="immediate",
                vendor_priority=0,
                deadline=None,
                claim_token=1,
                product_cutout_id=cutout_id,
            )
            try:
                task = self.executor.submit(job)
            except Exception as exc:  # noqa: BLE001 — the runner settles any failure
                print("  failed job:", type(exc).__name__)
                if self.spend.refused:
                    raise CapExceeded(self.label) from exc
                self.executor.finish(job, None, "failed")
                continue
            self.executor.finish(job, task, SUCCEEDED)

    def upload(self) -> dict[str, Any]:
        # The owner asks: the product cuts nothing by itself (CUT_NEW_PHOTOS_AUTOMATICALLY).
        self.service.request_cutout(self.tenant, self.brand, self.media, None)
        self.drain()
        return self.record()

    def other_way(self) -> dict[str, Any]:
        """«Probar de otra forma» on what was shown: the outline, once."""
        shown = self.service.photo(self.tenant, self.brand, self.media).cutout
        assert shown is not None
        self.service.reject(
            self.tenant, self.brand, shown.id, None, try_other_way=not shown.is_outline
        )
        self.drain()
        return self.record()

    def record(self) -> dict[str, Any]:
        view = self.service.photo(self.tenant, self.brand, self.media)
        rows = sorted(self.repo.cutouts.values(), key=lambda c: c.version)
        return {
            "estado": view.state,
            "mostrado": rows.index(view.cutout) if view.cutout is not None else None,
            "intentos": [
                {
                    "metodo": r.method,
                    "intento": r.attempt,
                    "clave": r.key_color,
                    "motivo_del_aviso": r.fail_reason,
                    "estado": r.status,
                    "key_left": None if r.key_left is None else float(r.key_left),
                    "imagen": str(self.disk.path(r.object_key)) if r.object_key else None,
                    "puntos": sum(len(p) for p in r.outline) if r.outline else None,
                    "poligonos": len(r.outline) if r.outline else None,
                    "usd": str(r.cost_usd),
                    "segundos": round((r.finished_at - r.created_at).total_seconds(), 1)
                    if r.finished_at and r.created_at
                    else None,
                    "modelo": r.model_id,
                    "prompt": r.prompt_version,
                    "regla": r.pipeline_version,
                    "precios": r.pricing_table_version,
                }
                for r in rows
            ],
        }


def load_env(path: Path) -> dict[str, str]:
    pairs = (
        line.strip().split("=", 1)
        for line in path.read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


def photos_of(out: Path) -> list[Path]:
    return sorted((out / "photos").glob("*.jpg"))


def _update(path: Path, key: str, row: dict[str, Any]) -> None:
    rows = json.loads(path.read_text()) if path.exists() else {}
    rows[key] = row
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False))


def run(out: Path, env: dict[str, str], *, outline: bool) -> None:
    """`run`: every photo as if its owner had just asked for the cutout. `outline`: afterwards,
    with what is left of the cap, the outline of the photos the key solved (informative)."""
    spend = Spend(out / "spend.json")
    target = out / ("outline.json" if outline else "results.json")
    done = json.loads(target.read_text()) if target.exists() else {}
    first = json.loads((out / "results.json").read_text()) if outline else {}
    for photo in photos_of(out):
        if photo.stem in done:
            continue
        if outline and any(a["metodo"] == "claude_outline" for a in first[photo.stem]["intentos"]):
            continue
        product = Product(photo, out / ("outline" if outline else "run"), spend, env)
        try:
            if outline:
                with product.repo.on_photo(product.tenant, product.brand, product.media) as tx:
                    product.service._open(tx, tx.photo, cutouts.METHOD_OUTLINE, "second_way")
                product.drain()
                row = product.record()
            else:
                row = product.upload()
        except CapExceeded:
            print(f"STOP at {photo.stem}: US${spend.total} of {spend.cap}")
            return
        _update(target, photo.stem, row)
        print(photo.stem, "done", f"US${spend.total}")


# --- looking ----------------------------------------------------------------------------


def on_piece(cut: Image.Image, colour: tuple[int, int, int]) -> Image.Image:
    """The cutout as the biggest thing of a 1080 px square piece."""
    image = cut.convert("RGBA")
    scale = PRODUCT_SIDE / max(image.size)
    image = image.resize(
        (max(round(image.width * scale), 1), max(round(image.height * scale), 1)),
        Image.Resampling.LANCZOS,
    )
    piece = Image.new("RGBA", (PIECE, PIECE), (*colour, 255))
    piece.alpha_composite(image, ((PIECE - image.width) // 2, (PIECE - image.height) // 2))
    return piece.convert("RGB")


def _fit(image: Image.Image, side: int) -> Image.Image:
    canvas = Image.new("RGB", (side, side), "white")
    small = image.convert("RGB")
    small.thumbnail((side, side), Image.Resampling.LANCZOS)
    canvas.paste(small, ((side - small.width) // 2, (side - small.height) // 2))
    return canvas


def triptych(photo: Path, cut: Path, side: int, title: str) -> Image.Image:
    sheet = Image.new("RGB", (side * 3, side + 20), "white")
    ImageDraw.Draw(sheet).text((4, 4), title, fill="black")
    image = Image.open(cut)
    parts = [Image.open(photo), on_piece(image, LIGHT), on_piece(image, DARK)]
    for i, part in enumerate(parts):
        sheet.paste(_fit(part, side), (i * side, 20))
    return sheet


def shown_images(out: Path) -> Iterator[tuple[str, str, Path]]:
    """(photo, where it comes from, image) of everything that an owner would be shown."""
    for name in ("results", "outline"):
        path = out / f"{name}.json"
        for photo, row in (json.loads(path.read_text()) if path.exists() else {}).items():
            if row["mostrado"] is not None:
                yield photo, name, Path(row["intentos"][row["mostrado"]]["imagen"])


def blind(out: Path) -> None:
    """One phone-size and one full-size sheet per image under a random code; the key to the
    codes is written aside and stays closed until `labels.json` is done."""
    items = sorted(shown_images(out))
    random.Random(BLIND_SEED).shuffle(items)
    folder = out / "blind"
    folder.mkdir(exist_ok=True)
    codes = {}
    for i, (photo, source, image) in enumerate(items, 1):
        code = f"X{i:02d}"
        codes[code] = {"foto": photo, "origen": source}
        original = out / "photos" / f"{photo}.jpg"
        triptych(original, image, PHONE, code).save(folder / f"{code}-telefono.png")
        triptych(original, image, PIECE, code).save(folder / f"{code}-completo.png")
    (out / "blind-key.json").write_text(json.dumps(codes, indent=1))
    print(len(items), "images")


def report(out: Path) -> None:
    codes = json.loads((out / "blind-key.json").read_text())
    labels = json.loads((out / "labels.json").read_text())
    rows = {n: json.loads((out / f"{n}.json").read_text()) for n in ("results", "outline")}
    count: Counter[str] = Counter()
    for code, where in sorted(codes.items(), key=lambda kv: (kv[1]["origen"], kv[1]["foto"])):
        row, label = rows[where["origen"]][where["foto"]], labels[code]
        shown = row["intentos"][row["mostrado"]]
        warned = shown["motivo_del_aviso"] is not None
        bad = any(label[k] for k in ("fondo_borde_telefono", "cambiado", "comido"))
        for name in ("fondo_borde_telefono", "fondo_borde_completo", "cambiado", "comido"):
            count[f"{where['origen']}.{name}"] += bool(label[name])
        count[f"{where['origen']}.n"] += 1
        count[f"{where['origen']}.malo_sin_aviso"] += bad and not warned
        path = " > ".join(
            f"{a['clave'] or 'contorno'}[{a['motivo_del_aviso'] or 'ok'}]" for a in row["intentos"]
        )
        print(where["origen"], where["foto"], code, path, json.dumps(label, ensure_ascii=False))
    print(dict(count), f"US${Spend(out / 'spend.json').total}")


# --- the stored pairs (dev) -------------------------------------------------------------


def stored_pairs(dirs: list[Path]) -> Iterator[tuple[str, str, Path, Path]]:
    """(id, key, photo, vendor image) of RECORTE-002, 003 and 004, without the blue ones."""
    names = {"verde": pc.KEY_GREEN, "magenta": pc.KEY_MAGENTA}
    second, third, fourth = dirs
    for raw in sorted((second / "seedream/pro").glob("*.raw.png")):
        stem = raw.name.removesuffix(".raw.png")
        yield f"002.{stem}", pc.KEY_GREEN, second / "photos" / f"{stem}.jpg", raw
    for folder, tag in (("seedream", "003"), ("seedream-verde", "003v")):
        for raw in sorted((third / folder).glob("*.raw.png")):
            stem = raw.name.removesuffix(".raw.png")
            key = names.get(json.loads((third / folder / f"{stem}.json").read_text())["key"])
            if key is not None:
                yield f"{tag}.{stem}", key, third / "photos" / f"{stem}.jpg", raw
    for raw in sorted((fourth / "raw").glob("*.png")):
        stem, attempt, key = raw.stem.split(".")
        yield f"004.{stem}.{attempt}", names[key], fourth / "photos" / f"{stem}.jpg", raw


def replay(dirs: list[Path], out: Path) -> None:
    folder = out / "replay"
    folder.mkdir(parents=True, exist_ok=True)
    rows = {}
    for name, key, photo, raw in stored_pairs(dirs):
        data = photo.read_bytes()
        verdict = pc.judge_cut(data, raw.read_bytes(), key)
        if verdict.cut is not None:
            (folder / f"{name}.webp").write_bytes(verdict.cut.data)
            triptych(photo, folder / f"{name}.webp", 420, name).save(folder / f"{name}.jpg")
        rows[name] = {
            "clave": key,
            "clave_de_la_regla": pc.choose_key(pc.decode_photo(data)),
            "aviso": verdict.problem,
            "segundo_intento": verdict.retry_key,
            "key_left": verdict.cut.key_left if verdict.cut is not None else None,
        }
        print(name, *rows[name].values())
    (out / "replay.json").write_text(json.dumps(rows, indent=1))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["replay", "keys", "run", "outline", "blind", "report"])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--env", type=Path)
    ap.add_argument("--stored", nargs=3, type=Path)
    ap.add_argument(
        "--i-have-spend-authorization",
        dest="authorized",
        action="store_true",
        help="run and outline pay vendors: the founder authorized this spend",
    )
    a = ap.parse_args(argv)
    if a.cmd in PAID and not a.authorized:
        ap.error(f"{a.cmd} pays vendors: it needs --i-have-spend-authorization")
    if a.cmd == "replay":
        replay(a.stored, a.out)
    elif a.cmd == "keys":
        for photo in photos_of(a.out):
            print(photo.stem, pc.choose_key(pc.decode_photo(photo.read_bytes())))
    elif a.cmd in PAID:
        run(a.out, load_env(a.env), outline=a.cmd == "outline")
    elif a.cmd == "blind":
        blind(a.out)
    else:
        report(a.out)


if __name__ == "__main__":
    main()
