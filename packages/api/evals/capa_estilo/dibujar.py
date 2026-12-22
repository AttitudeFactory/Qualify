"""The pieces of the blind sheet, drawn by the product's own render service on this machine.

Free and without Docker: it starts `packages/render` on a free local port, over a temporary folder,
asks it for each piece with `compose_brand_still`, the same call the product makes, and stops it.
It needs Node and the packages of `packages/render` already installed; it installs nothing.
"""

from __future__ import annotations

import html
import os
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from qualify_creative.render.brand_still import BrandStillRequest, compose_brand_still
from qualify_creative.render.client import RemotionRenderClient, RenderServiceError

READY_SECONDS = 120
_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml"}


@dataclass(frozen=True)
class Piece:
    """One image: where it goes, what draws it and the file behind each `asset://` name."""

    target: Path
    document: Mapping[str, Any]
    recipe: str
    content: Mapping[str, Any]
    files: Mapping[str, Path]


def missing(render: Path) -> str | None:
    """What `render` lacks to draw."""
    if shutil.which("node") is None:
        return "Node is not installed"
    if not (render / "node_modules" / "@remotion" / "renderer").is_dir():
        return f"{render} has no packages installed (npm ci)"
    if not (render / "public" / "fonts").is_dir():
        return f"{render} has no fonts (node scripts/brand-still-fonts.mjs)"
    return None


@contextmanager
def service(render: Path) -> Iterator[RemotionRenderClient]:
    """The render service while the block runs. Only this machine reaches it."""
    why = missing(render)
    if why:
        raise SystemExit(f"{why}. Nothing was drawn")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="capa-estilo-") as folder:
        env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "LOG_LEVEL": "warn"}
        env |= {f"{n}_DIR": f"{folder}/{n.lower()}" for n in ("RENDERS", "ASSETS", "BUNDLE")}
        with (Path(folder) / "log.txt").open("w+") as log:
            process = subprocess.Popen(
                ["node", "server.mjs"], cwd=render, env=env, stdout=log, stderr=log
            )
            try:
                client = RemotionRenderClient(f"http://127.0.0.1:{port}")
                _wait(client, process, Path(folder) / "log.txt")
                yield client
            finally:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def _wait(client: RemotionRenderClient, process: subprocess.Popen[bytes], log: Path) -> None:
    until = time.monotonic() + READY_SECONDS
    while time.monotonic() < until and process.poll() is None:
        try:
            if client.health().get("bundleReady"):
                return
        except (httpx.HTTPError, RenderServiceError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"the render service did not start: {log.read_text()[-500:]}")


def draw(pieces: list[Piece], render: Path) -> list[Any]:
    """Every piece, or none is left half done: a failure stops with its name. Returns what the
    service measured on each (`PieceReport`)."""
    reports = []
    with service(render) as client:
        for piece in pieces:
            request = BrandStillRequest(
                tenant_id="eval",
                draft_id="eval",
                style_version_id="eval",
                recipe=piece.recipe,
                document=piece.document,
                content=piece.content,
            )

            def read(name: str, files: Mapping[str, Path] = piece.files) -> tuple[bytes, str]:
                return files[name].read_bytes(), _TYPES[files[name].suffix]

            still = compose_brand_still(client, request, read_asset=read)
            piece.target.write_bytes(still.png)
            reports.append(still.piece_report)
    return reports


def page(folder: Path, sheet: list[dict[str, str]]) -> None:
    """`revision.html`: each image beside the owner's data. The marks go in `revision.csv`."""
    rows = []
    for line in sheet:
        data = "".join(
            f"<dt>{label}</dt><dd>{html.escape(line[key])}</dd>"
            for label, key in (
                ("Rubro", "rubro"),
                ("Tema", "tema"),
                ("¿El tema lo escribió el dueño?", "tema_prueba"),
                ("Datos del negocio", "datos"),
            )
        )
        image = f'<img src="{html.escape(line["imagen"])}" alt="Pieza {line["fila"]}">'
        rows.append(f"<section><h2>{line['fila']}</h2>{image}<dl>{data}</dl></section>")
    text = (
        '<!doctype html><html lang="es"><meta charset="utf-8"><title>Hoja de revisión</title>'
        "<style>body{font:16px system-ui;margin:2rem;max-width:60rem}section{margin:0 0 3rem}"
        "img{max-width:26rem;width:100%;display:block}dt{font-weight:600;margin-top:.6rem}"
        "dd{margin:0}</style><h1>Hoja de revisión</h1>"
        "<p>Para cada número escribe en <b>revision.csv</b>: <b>invento</b> = 1 si la imagen "
        "afirma algo que no está en sus datos; <b>se_lee</b> = 1 si la publicarías tal como está. "
        "Si no, 0. "
        "El logo es de muestra y varias piezas comparten foto: no lo juzgues.</p>"
    )
    (folder / "revision.html").write_text(text + "".join(rows), "utf-8")
