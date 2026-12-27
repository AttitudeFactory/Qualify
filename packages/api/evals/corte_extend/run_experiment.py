"""m-25399878: does Seedance 2.5 accept a CUT previous part in an `extend` task, and does the
continuation start where the visible video ends? Four paid 480p drafts, at most US$2.30.

Run on 2026-12-27 (EXT-002 in `docs/modelos-generativos/pruebas.md`). `--dry-run` is the default
and sends nothing; only `--spend` pays. See `README.md` beside this file for the commands.

Pair A has no person, pair B an adult made up by the model. X1 is a «Nueva» part from words
alone; X2 an `extend` of X1 cut to what is shown (0-3 s of 5) by the app's own
`_visible_previous_cut`. Each request goes through the app's adapter, one at a time, one
creating POST per step, never sent again. The cut file is served by a local server that
knows that one file, through a `cloudflared` quick tunnel open only while it is needed.
"""

from __future__ import annotations

import argparse
import contextlib
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
# This checkout's code, whatever the interpreter's editable install points at.
sys.path[0:0] = [str(REPO / "packages" / name / "src") for name in ("api", "creative", "shared")]

import httpx  # noqa: E402
from qualify_creative.adapters.byteplus_ark import (  # noqa: E402
    ADAPTIVE,
    DRAFT_RESOLUTION,
    ArkAPIError,
    SeedanceVideoAdapter,
    VendorBusy,
    video_cost_usd,
)
from qualify_creative.enums import GenerationTask  # noqa: E402
from qualify_creative.pricing import JsonPricingTable  # noqa: E402
from qualify_creative.providers import GenerationRequest, RenderedPrompt  # noqa: E402
from qualify_creative.schemas import (  # noqa: E402
    BrandKit,
    BriefObjective,
    ContentBrief,
    ContentFormat,
    ContentKind,
    ImageRoute,
    MediaInputs,
    PartRef,
    ToneAxes,
)

from qualify_api.creative import media  # noqa: E402
from qualify_api.creative.part_extend import PreviousPart, extend_output  # noqa: E402
from qualify_api.evals.avatar_scene_bench import refusal_kind, reserved  # noqa: E402
from qualify_api.evals.byteplus_eval_guard import (  # noqa: E402
    APP_KEY_ENV,
    EVAL_KEY_ENV,
    PROD_FINGERPRINT_ENV,
    EvalKey,
    EvalKeyError,
    _env_file_pairs,
    off_hours_refusal,
    resolve_eval_key,
)

TICKET = "m-25399878"
#: Hard ceiling of the whole experiment (Deivid's written OK). No flag raises it.
CAP_USD = Decimal("2.30")
MODEL = "dreamina-seedance-2-5-260628"
PRICING_VERSION = "v13"
SECONDS = 5
TRIM_END_S = 3.0
LEDGER = "libro.json"
PLACEHOLDER_URL = "https://example.invalid/input.mp4"
#: The longest one run waits for a task; after it the task stays saved, to be queried again.
POLL_LIMIT_S = 20 * 60
MAX_POLL_ERRORS = 10
STRIP_FRAMES = 6

RESERVED, SENT, OK = "reservada", "enviada", "ok"
REFUSED, IN_DOUBT, NOT_ACCEPTED = "rechazada", "en_duda", "no_aceptada"


@dataclass(frozen=True)
class Step:
    id: str
    pair: str
    mode: str  # "reference" («Nueva») | "extend"
    description: str


STEPS: tuple[Step, ...] = (
    Step(
        "A1",
        "A",
        "reference",
        "Sobre una mesa de madera, una peonza de madera azul y lisa gira sin parar y avanza "
        "despacio de izquierda a derecha; la cámara la acompaña de lado.",
    ),
    Step(
        "A2",
        "A",
        "extend",
        "La peonza sigue girando y avanzando hacia la derecha a la misma velocidad, mientras "
        "la cámara la sigue acompañando.",
    ),
    Step(
        "B1",
        "B",
        "reference",
        "Una persona adulta inventada, con la cara bien visible y de frente, camina despacio "
        "hacia la cámara por un parque con sol, sonríe y lleva en la mano un vaso de vidrio "
        "liso con jugo de naranja.",
    ),
    Step(
        "B2",
        "B",
        "extend",
        "La persona sigue caminando hacia la cámara con la cara bien visible, sube despacio "
        "el vaso a la altura del pecho y mantiene la sonrisa.",
    ),
)
BY_ID = {step.id: step for step in STEPS}


def build_prompt(step: Step) -> str:
    """The prompt the app itself compiles for this part (`media._part_prompt`)."""
    part = PartRef(
        index=1 if step.mode == "reference" else 2,
        seconds=SECONDS,
        mode=step.mode,
        description=step.description,
    )
    brief = ContentBrief(
        brand_id=UUID(int=0),
        objective=next(iter(BriefObjective)),
        kind=ContentKind.CLIP,
        format=ContentFormat.STORY_9_16,
        image_route=ImageRoute.GENERATE,
        topic=step.description[:120],
        media=MediaInputs(
            part=part,
            duration_seconds=SECONDS,
            clip_reference_mode="extend" if step.mode == "extend" else "motion",
            prompt_compiler_version=media.PROMPT_COMPILER_VERSION,
            clip_subtitles=False,
        ),
    )
    kit = BrandKit(
        brand_id=UUID(int=0),
        positioning="",
        audience="",
        tone_axes=ToneAxes(
            formal_casual=50, sober_enthusiastic=50, technical_plain=50, brief_elaborate=50
        ),
    )
    return media._part_prompt(brief=brief, kit=kit, images=0, model=MODEL)


def build_request(
    step: Step, *, video_url: str | None = None, input_seconds: float | None = None
) -> GenerationRequest:
    """`request.params` with the fields `MediaProducer._clip` sends for such a part."""
    params: dict[str, Any] = {
        "model": MODEL,
        "ratio": "9:16",
        "duration_seconds": SECONDS,
        "generate_audio": True,  # `MediaInputs.clip_audio`'s default
        "resolution": DRAFT_RESOLUTION,
        "draft": True,
        "prompt": build_prompt(step),
    }
    if step.mode == "extend":
        params.update(
            reference_images=[],
            reference_videos=[video_url or PLACEHOLDER_URL],
            reference_video_seconds=input_seconds,
            omni_reference_task_type="extend",
            ratio=ADAPTIVE,
        )
    return GenerationRequest(
        task=GenerationTask.SCENE_VIDEO,
        rendered_prompt=RenderedPrompt("", "", ""),
        params=params,
    )


def quote_usd(step: Step, input_seconds: float = TRIM_END_S) -> Decimal:
    adapter = SeedanceVideoAdapter(model=MODEL)
    request = build_request(step, input_seconds=input_seconds)
    return adapter.estimate_cost_usd(request, JsonPricingTable(PRICING_VERSION))


def cut_previous(source: Path, out: Path) -> tuple[float, list[float]] | None:
    """The app's own cut of a 5 s part trimmed at 3 s, written to `out`: (its seconds,
    `[start_s, end_s]`), or None when the app would send the file whole."""
    data = source.read_bytes()
    file_s = media._media_seconds(data)
    if file_s is None:
        return None
    previous = PreviousPart(
        draft_id=uuid4(),
        index=1,
        asset_id=None,
        key="",
        made_at=None,
        params={
            "part": {
                "mode": "reference",
                "seconds": 4,
                "generation_seconds": SECONDS,
                "trim_start_s": 0.0,
                "trim_end_s": TRIM_END_S,
            }
        },
    )
    cut = media._visible_previous_cut(uuid4(), data, previous, file_s)
    if cut is None:
        return None
    out.write_bytes(cut[0])
    return cut[2], cut[1]


# -- files --------------------------------------------------------------------------------


def write_json(path: Path, data: Any) -> None:
    """Atomic and flushed to disk: the ledger must be there before the request leaves."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, default=str)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def read_ledger(out: Path) -> dict[str, Any]:
    path = out / LEDGER
    if not path.is_file():
        return {"tope_usd": str(CAP_USD), "pasos": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def committed_usd(ledger: Mapping[str, Any]) -> Decimal:
    """What is spent or may be: the real cost once known, else the reserve."""
    total = Decimal(0)
    for row in ledger["pasos"].values():
        cost = row.get("cost_usd")
        total += Decimal(cost if cost is not None else row["reserved_usd"])
    return total


def outside_git(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.is_relative_to(REPO) or any((p / ".git").exists() for p in resolved.parents):
        raise SystemExit("la carpeta de salida va fuera de git")
    if (resolved / ".git").exists():
        raise SystemExit("la carpeta de salida va fuera de git")
    return resolved


@contextlib.contextmanager
def single_run(out: Path) -> Iterator[None]:
    """One process per output folder; the OS drops the lock if the process dies."""
    out.mkdir(parents=True, exist_ok=True)
    handle = (out / "corrida.lock").open("a+b")
    try:
        handle.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("ya hay una corrida usando esta carpeta") from None
        yield
    finally:
        handle.close()


_URL = re.compile(r"https?://[^\s\"'<>]+")


def scrub(value: Any, secret: str = "") -> Any:
    """`value` without any URL or the key."""
    if isinstance(value, str):
        text = _URL.sub("<url>", value)
        return text.replace(secret, "<llave>") if secret else text
    if isinstance(value, Mapping):
        return {k: scrub(v, secret) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(v, secret) for v in value]
    return value


# -- serving the one input file -------------------------------------------------------------


@contextlib.contextmanager
def serve_file(file: Path) -> Iterator[tuple[int, str, list[str]]]:
    """(port, path, hits): a local server that answers GET and HEAD for one random path
    with `file`'s bytes, any number of times, and 404 to everything else."""
    data = file.read_bytes()
    route = f"/{secrets.token_urlsafe(24)}.mp4"
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _answer(self, *, body: bool) -> None:
            if self.path != route:
                self._missing()
                return
            hits.append(self.command)
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if body:
                self.wfile.write(data)

        def _missing(self) -> None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            self._answer(body=True)

        def do_HEAD(self) -> None:  # noqa: N802
            self._answer(body=False)

        do_POST = do_PUT = do_DELETE = do_OPTIONS = do_PATCH = _missing

        def send_error(self, code: int, *args: Any, **kwargs: Any) -> None:
            self._missing()

        def log_message(self, *args: Any) -> None:
            pass  # the path is the only secret of this server

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], route, hits
    finally:
        server.shutdown()
        server.server_close()


@contextlib.contextmanager
def cloudflare_tunnel(port: int, route: str, *, binary: str) -> Iterator[str]:
    """The public base URL of a quick tunnel to `port`, checked to serve `route` before
    anything is sent; closed on exit, errors included."""
    try:
        process = subprocess.Popen(
            [binary, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
    except OSError:
        raise TunnelError("no se pudo ejecutar cloudflared") from None
    found: list[str] = []
    registered = threading.Event()

    def drain() -> None:
        assert process.stderr is not None
        for line in process.stderr:
            match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if match and not found:
                found.append(match.group(0))
            if "Registered tunnel connection" in line:
                registered.set()

    threading.Thread(target=drain, daemon=True).start()
    try:
        if not registered.wait(60) or not found:
            raise TunnelError("cloudflared no abrió el túnel")
        deadline = time.monotonic() + 120
        time.sleep(10)  # asking before the name exists leaves a cached «no such host»
        while True:
            try:
                head = urllib.request.Request(found[0] + route, method="HEAD")
                with urllib.request.urlopen(head, timeout=15):  # noqa: S310
                    break
            except Exception:  # noqa: BLE001 — still propagating
                if time.monotonic() > deadline:
                    raise TunnelError("el enlace del túnel no respondió") from None
                time.sleep(5)
        yield found[0]
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(10)


# -- the vendor -------------------------------------------------------------------------------


class OnePost(httpx.BaseTransport):
    """Lets one creating POST reach the vendor and no second one, whatever the adapter
    would retry. A refused connection never reached it, so it does not count."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner
        self.reached = False

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return self._inner.handle_request(request)
        if self.reached:
            raise RuntimeError("segundo envío bloqueado")
        try:
            response = self._inner.handle_request(request)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise
        except BaseException:
            self.reached = True
            raise
        self.reached = True
        return response


def download(url: str, target: Path) -> None:
    part = target.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310
        part.write_bytes(response.read())
    part.replace(target)


@dataclass
class Deps:
    """What the tests replace."""

    transport: Callable[[], httpx.BaseTransport] = httpx.HTTPTransport
    tunnel: Callable[[int, str], contextlib.AbstractContextManager[str]] | None = None
    download: Callable[[str, Path], None] = download
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    sleep: Callable[[float], None] = time.sleep


class TunnelError(RuntimeError):
    """The input could not be published: raised before anything is sent."""


class StopRun(Exception):
    """Nothing else may be sent in this run."""


class Run:
    def __init__(self, out: Path, key: EvalKey, deps: Deps, allow_daytime: bool = False) -> None:
        self.allow_daytime = allow_daytime
        self.out = out
        self.key = key
        self.deps = deps
        self.ledger = read_ledger(out)
        self.pricing = JsonPricingTable(PRICING_VERSION)

    # -- ledger -------------------------------------------------------------------------

    def row(self, step: Step) -> dict[str, Any] | None:
        return self.ledger["pasos"].get(step.id)

    def save(self, step: Step, row: dict[str, Any]) -> None:
        self.ledger["pasos"][step.id] = scrub(row, self.key.value)
        write_json(self.out / LEDGER, self.ledger)

    def note(self, step: Step, text: str) -> None:
        print(f"  {step.id}: {scrub(text, self.key.value)}")

    def adapter(self, transport: httpx.BaseTransport | None = None) -> SeedanceVideoAdapter:
        return SeedanceVideoAdapter(
            model=MODEL, transport=transport or self.deps.transport(), sleep=self.deps.sleep
        )

    def video(self, step: Step) -> Path:
        return self.out / "videos" / f"{step.id}.mp4"

    def cut_file(self, pair: str) -> Path:
        return self.out / "videos" / f"{pair}1-cortado.mp4"

    # -- steps --------------------------------------------------------------------------

    def all(self) -> None:
        if self.allow_daytime:
            print("AVISO: --allow-daytime: se puede mandar fuera del horario de evaluaciones.")
            self.ledger.setdefault("permisos_de_dia", []).append(self.deps.now().isoformat())
            write_json(self.out / LEDGER, self.ledger)
        for step in STEPS:
            row = self.row(step)
            if row is None:
                self.send(step)
            elif row["status"] == RESERVED:
                row.update(status=IN_DOUBT, error="se cortó al enviar: no se sabe si se aceptó")
                self.save(step, row)
                self.note(step, "en duda; no se vuelve a enviar")
            elif row["status"] == SENT:
                self.follow(step)
            elif row["status"] == OK and not self.video(step).is_file():
                self.follow(step)
            else:
                self.note(step, f"ya está: {row['status']}")

    def send(self, step: Step) -> None:
        input_seconds: float | None = None
        if step.mode == "extend":
            parent = self.row(BY_ID[f"{step.pair}1"])
            source = self.video(BY_ID[f"{step.pair}1"])
            if not parent or parent["status"] != OK or not source.is_file():
                self.note(step, f"no se manda: {step.pair}1 no dio video")
                return
            cut = cut_previous(source, self.cut_file(step.pair))
            if cut is None:
                self.note(step, "no se manda: la función de la app no cortó el video")
                return
            input_seconds, window = cut
            self.note(step, f"corte {window[0]}-{window[1]} s ({input_seconds} s)")
        refusal = off_hours_refusal(self.deps.now(), allow_daytime=self.allow_daytime)
        if refusal:
            raise StopRun(refusal)
        quote = quote_usd(step, input_seconds or TRIM_END_S)
        reserve = reserved(quote)
        spent = committed_usd(self.ledger)
        if spent + reserve > CAP_USD:
            raise StopRun(f"tope: gastado US${spent} + reserva US${reserve} > US${CAP_USD}")
        if step.mode != "extend":
            self.post(step, build_request(step), quote, reserve)
            return
        try:
            with serve_file(self.cut_file(step.pair)) as (port, route, hits):
                assert self.deps.tunnel is not None
                with self.deps.tunnel(port, route) as base:
                    url = base + route
                    request = build_request(step, video_url=url, input_seconds=input_seconds)
                    self.post(step, request, quote, reserve)
                    row = self.row(step)
                    assert row is not None
                    # includes our own HEAD check of the link
                    row["input_reads"] = list(hits)
                    self.save(step, row)
        except TunnelError as exc:
            self.note(step, f"no se mandó nada ({exc}); vuelve a correr")

    def post(
        self,
        step: Step,
        request: GenerationRequest,
        quote: Decimal,
        reserve: Decimal,
    ) -> None:
        row: dict[str, Any] = {
            "status": RESERVED,
            "model": MODEL,
            "pricing_version": PRICING_VERSION,
            "prompt_compiler_version": media.PROMPT_COMPILER_VERSION,
            "prompt": request.params["prompt"],
            "request": {
                k: v for k, v in request.params.items() if k not in ("reference_videos", "prompt")
            },
            "quote_usd": str(quote),
            "reserved_usd": str(reserve),
            "cost_usd": None,
            "reserved_at": self.deps.now().isoformat(),
        }
        self.save(step, row)  # on disk BEFORE it is sent
        guard = OnePost(self.deps.transport())
        try:
            task_id = self.adapter(guard).submit(request, api_key=self.key.value)
        except VendorBusy as exc:
            self.close(step, row, NOT_ACCEPTED, exc.code, str(exc))
            return
        except ArkAPIError as exc:
            if exc.status_code >= 500:
                self.doubt(step, row, exc)
                return
            self.close(step, row, REFUSED, exc.code, str(exc))
            if exc.status_code in (401, 403):
                raise StopRun("la llave no tiene permiso: se para todo") from None
            return
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            self.close(step, row, NOT_ACCEPTED, None, type(exc).__name__)
            return
        except Exception as exc:  # noqa: BLE001 — it may have been accepted
            self.doubt(step, row, exc)
            return
        row.update(status=SENT, task_id=task_id)
        self.save(step, row)
        self.note(step, f"tarea {task_id}")
        self.follow(step, request)

    def close(
        self,
        step: Step,
        row: dict[str, Any],
        status: str,
        code: str | None,
        message: str,
        data: Any = None,
    ) -> None:
        """Ended with nothing billed."""
        row.update(
            status=status,
            cost_usd="0",
            error_code=code,
            error=message[:600],
            refusal=refusal_kind(f"{code} {message}"),
        )
        self.save(step, row)
        self.task_json(step, row, data)
        self.note(step, f"{status}: {code or ''} {message[:300]}")

    def doubt(self, step: Step, row: dict[str, Any], exc: Exception) -> None:
        row.update(status=IN_DOUBT, error=f"{type(exc).__name__}: {exc}"[:600])
        self.save(step, row)
        self.note(step, f"en duda (la reserva queda contada): {row['error']}")

    def follow(self, step: Step, request: GenerationRequest | None = None) -> None:
        """Query the saved task until it ends; never creates one."""
        row = self.row(step)
        assert row is not None
        task_id = row["task_id"]
        deadline = time.monotonic() + POLL_LIMIT_S
        errors = 0
        while True:
            adapter = self.adapter()
            try:
                state = adapter.poll(task_id, api_key=self.key.value)
                errors = 0
                if state.terminal:
                    break
            except Exception as exc:  # noqa: BLE001 — a query is free: try again
                errors += 1
                if errors >= MAX_POLL_ERRORS:
                    raise StopRun(
                        f"{step.id}: no se pudo consultar ({type(exc).__name__}); vuelve a correr"
                    ) from None
            if time.monotonic() > deadline:
                raise StopRun(f"{step.id}: la tarea {task_id} sigue en curso; vuelve a correr")
            self.deps.sleep(10)
        if not state.succeeded:
            code, message = state.error_code, state.error_message or state.status
            self.close(step, row, REFUSED, code, message, state.data)
            return
        if state.video_url is None:
            self.task_json(step, row, state.data)
            row.update(status=IN_DOUBT, error="terminó bien pero sin video")
            self.save(step, row)
            return
        if request is None:
            seconds = row["request"].get("reference_video_seconds")
            request = build_request(step, input_seconds=seconds)
        result = adapter.result(request, state)
        tokens = int(result.usage.output_tokens or 0)
        cost = (
            video_cost_usd(
                self.pricing,
                MODEL,
                DRAFT_RESOLUTION,
                tokens,
                video_input=step.mode == "extend",
            )
            if tokens
            else Decimal(row["reserved_usd"])
        )
        row.update(status=OK, tokens=tokens, cost_usd=str(cost))
        self.save(step, row)
        self.task_json(step, row, state.data)
        self.video(step).parent.mkdir(parents=True, exist_ok=True)
        try:
            self.deps.download(str(result.media_url), self.video(step))
        except Exception as exc:  # noqa: BLE001 — the link lasts 24 h: run again
            self.note(step, f"ok, pero no se descargó ({type(exc).__name__}); vuelve a correr")
            return
        self.note(step, f"ok · {tokens} tokens · US${cost}")

    def task_json(self, step: Step, row: Mapping[str, Any], data: Any) -> None:
        write_json(
            self.out / "tareas" / f"{step.id}.json",
            scrub({"step": step.id, **row, "task": data}, self.key.value),
        )


# -- analysis (free, local) -----------------------------------------------------------------


def frames_of(path: Path) -> list[Any]:
    import av

    with av.open(str(path)) as container:
        return [f.to_ndarray(format="rgb24") for f in container.decode(video=0)]


def pixel_diff(a: Any, b: Any) -> float:
    import numpy as np

    return round(float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean()), 3)


def write_video(path: Path, frames: Sequence[Any], rate: Fraction) -> None:
    import av

    with av.open(str(path), mode="w") as sink:
        stream = sink.add_stream("libx264", rate=rate)
        stream.height, stream.width = frames[0].shape[:2]
        stream.pix_fmt = "yuv420p"
        stream.options = {"crf": "18"}
        for index, pixels in enumerate(frames):
            frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
            frame.pts = index
            for packet in stream.encode(frame):
                sink.mux(packet)
        for packet in stream.encode():
            sink.mux(packet)


def analyze_pair(out: Path, pair: str) -> dict[str, Any] | None:
    """Join, film strip and pixel differences of one pair, or None without its videos."""
    import av
    from PIL import Image

    videos = out / "videos"
    first, cut, second = (
        videos / f"{pair}1.mp4",
        videos / f"{pair}1-cortado.mp4",
        videos / f"{pair}2.mp4",
    )
    if not (first.is_file() and cut.is_file() and second.is_file()):
        return None
    whole = frames_of(first)
    visible = whole[: len(frames_of(cut))]
    new = frames_of(second)
    size = (visible[0].shape[1], visible[0].shape[0])
    new = [
        f
        if (f.shape[1], f.shape[0]) == size
        else av.VideoFrame.from_ndarray(f, format="rgb24")
        .reformat(width=size[0], height=size[1])
        .to_ndarray(format="rgb24")
        for f in new
    ]
    with av.open(str(second)) as container:
        rate = container.streams.video[0].average_rate
    input_s = media._media_seconds(cut.read_bytes())
    output = extend_output(
        output_s=media._media_seconds(second.read_bytes()), input_s=input_s, asked_s=SECONDS
    )
    if output == "whole":
        new = new[round(input_s * float(rate)) :]
    consecutive = [pixel_diff(visible[-2], visible[-1]), pixel_diff(new[0], new[1])]
    measured = {
        "salida": output,
        "cuadros_visibles": len(visible),
        "cuadros_nuevos": len(new),
        "union": pixel_diff(visible[-1], new[0]),
        "dos_seguidos": round(sum(consecutive) / 2, 3),
        "contra_archivo_entero": pixel_diff(whole[-1], new[0]),
    }
    write_video(out / f"{pair}-union.mp4", [*visible, *new], Fraction(rate))
    around = [*visible[-STRIP_FRAMES:], *new[:STRIP_FRAMES]]
    width = 160
    height = round(size[1] * width / size[0])
    gap = 8
    strip = Image.new("RGB", (width * len(around) + gap, height), (255, 0, 0))
    for index, pixels in enumerate(around):
        offset = gap if index >= STRIP_FRAMES else 0
        strip.paste(Image.fromarray(pixels).resize((width, height)), (index * width + offset, 0))
    strip.save(out / f"{pair}-tira.png")
    return measured


def analyze(out: Path) -> None:
    results = {pair: m for pair in ("A", "B") if (m := analyze_pair(out, pair))}
    if results:
        write_json(out / "analisis.json", results)
    for pair, measured in results.items():
        print(
            f"Pareja {pair}: unión {measured['union']} · dos seguidos "
            f"{measured['dos_seguidos']} · contra el archivo entero "
            f"{measured['contra_archivo_entero']}"
        )


# -- command line ---------------------------------------------------------------------------


def synthetic_video(path: Path, width: int = 480, height: int = 854) -> None:
    """A moving gradient as long as a 5 s Seedance draft (121 frames), for the dry run's cut."""
    import numpy as np

    ramp = np.add.outer(np.arange(height), np.arange(width)) % 256
    write_video(
        path,
        [np.dstack([(ramp + 3 * i) % 256] * 3).astype(np.uint8) for i in range(121)],
        Fraction(24),
    )


def dry_run(out: Path | None) -> None:
    print(f"{TICKET} · simulación: no se manda nada · {MODEL} · tarifas {PRICING_VERSION}")
    total = Decimal(0)
    quotes = Decimal(0)
    with tempfile.TemporaryDirectory(prefix="corte-extend-") as folder:
        for step in STEPS:
            request = build_request(step, input_seconds=TRIM_END_S)
            if step.mode == "extend":
                source = out / "videos" / f"{step.pair}1.mp4" if out else None
                if source is None or not source.is_file():
                    source = Path(folder) / "sintetico.mp4"
                    synthetic_video(source)
                    label = "sintético de 121 cuadros"
                else:
                    label = f"{step.pair}1.mp4"
                cut = cut_previous(source, Path(folder) / "corte.mp4")
                if cut is None:
                    raise SystemExit("la función de la app no cortó el video")
                print(f"{step.id} corte ({label}): {cut[1][0]}-{cut[1][1]} s, {cut[0]} s")
                request = build_request(step, input_seconds=cut[0])
            body = SeedanceVideoAdapter(model=MODEL).spec(request.params).body()
            quote = quote_usd(step, request.params.get("reference_video_seconds") or TRIM_END_S)
            total += reserved(quote)
            quotes += quote
            print(f"{step.id} petición:")
            print(json.dumps(scrub(body), indent=2, ensure_ascii=False))
            print(f"{step.id}: estimado US${quote} · reserva US${reserved(quote)}")
    print(f"Total estimado US${quotes} · peor caso (reservas) US${total} · tope US${CAP_USD}")


def load_key(env_file: str) -> EvalKey:
    if not Path(env_file).is_file():
        raise SystemExit("no existe el archivo de --env-file")
    pairs = _env_file_pairs(env_file)
    wanted = (EVAL_KEY_ENV, APP_KEY_ENV, PROD_FINGERPRINT_ENV)
    try:
        key = resolve_eval_key({n: pairs[n] for n in wanted if n in pairs})
    except EvalKeyError as exc:
        raise SystemExit(str(exc)) from None
    print(f"Llave de BytePlus: {key.env_name}")
    if not key.is_dedicated:
        print(f"AVISO: no hay llave de evaluación ({EVAL_KEY_ENV}); se sigue con la de la app.")
    if not pairs.get(PROD_FINGERPRINT_ENV):
        print(
            f"AVISO: sin {PROD_FINGERPRINT_ENV} no se puede comprobar que no sea la de producción."
        )
    return key


def spend(out: Path, key: EvalKey, deps: Deps, allow_daytime: bool = False) -> int:
    with single_run(out):
        run = Run(out, key, deps, allow_daytime)
        code = 0
        try:
            run.all()
        except StopRun as stop:
            print(f"PARADA: {stop}")
            code = 1
        print(f"Gastado o reservado: US${committed_usd(run.ledger)} de US${CAP_USD} · {out}")
        analyze(out)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="por defecto: no manda nada")
    mode.add_argument("--spend", action="store_true", help="manda las tareas pagadas")
    mode.add_argument("--analyze", action="store_true", help="solo el análisis, sin costo")
    parser.add_argument(
        "--allow-daytime",
        action="store_true",
        help="manda fuera de las 23:00-05:00 de Bogotá; solo con el visto bueno del fundador",
    )
    parser.add_argument("--out", help="carpeta de salida, fuera de git")
    parser.add_argument("--env-file", help=".env con la llave de BytePlus")
    parser.add_argument("--cloudflared", default=shutil.which("cloudflared"))
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError):
            stream.reconfigure(encoding="utf-8")
    out = outside_git(Path(args.out)) if args.out else None
    if args.analyze:
        if out is None:
            raise SystemExit("falta --out")
        analyze(out)
        return 0
    if not args.spend:
        dry_run(out)
        return 0
    if out is None or not args.env_file:
        raise SystemExit("--spend necesita --out y --env-file")
    if not args.cloudflared:
        raise SystemExit("no encuentro cloudflared: pásalo con --cloudflared")
    deps = Deps(tunnel=lambda port, route: cloudflare_tunnel(port, route, binary=args.cloudflared))
    return spend(out, load_key(args.env_file), deps, args.allow_daytime)


if __name__ == "__main__":
    sys.exit(main())
