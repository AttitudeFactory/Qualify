"""The pieces of the blind sheet, drawn by the product's own render service on this machine.

Free and without Docker: it starts `packages/render` on a free local port, over a temporary folder,
asks it for each piece with the same calls the product makes (`compose_brand_still` for a style,
`compose_layer` for today's generic layer) and stops it. It needs Node and the packages of
`packages/render` already installed; it installs and downloads nothing. The generic template takes
its faces from Google when it draws: here they come from the same families in `node_modules`.
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from base64 import b64encode
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.render.brand_still import BrandStillRequest, compose_brand_still
from qualify_creative.render.client import RemotionRenderClient, RenderServiceError
from qualify_creative.render.layer_compose import LayerComposeRequest, compose_layer

READY_SECONDS = 120
_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml"}


@dataclass(frozen=True)
class Piece:
    """One image of a style: where it goes, what draws it and the file behind each `asset://`
    name. `library`: the version of the style's library, None for a ported one."""

    target: Path
    document: Mapping[str, Any]
    recipe: str
    content: Mapping[str, Any]
    files: Mapping[str, Path]
    library: int | None = None
    priced: bool = False

    def draw(self, client: RemotionRenderClient) -> str | None:
        """Why the product would not show it, or None: then the image is in `target`."""
        request = BrandStillRequest(
            tenant_id="eval",
            draft_id="eval",
            style_version_id="eval",
            recipe=self.recipe,
            document=self.document,
            content=self.content,
        )

        def read(name: str) -> tuple[bytes, str]:
            return self.files[name].read_bytes(), _TYPES[self.files[name].suffix]

        still = compose_brand_still(client, request, read_asset=read)
        reasons = check_render(
            [still.piece_report], {self.recipe: self.priced}, library_version=self.library
        )
        if reasons:
            return "; ".join(reasons)
        self.target.write_bytes(still.png)
        return None


@dataclass(frozen=True)
class GenericPiece:
    """One image of today's layer: the spec it wrote over the photo, with the brand's colours and
    faces, as `compose_run` sends it."""

    target: Path
    spec: Mapping[str, Any]
    brand: Mapping[str, Any]
    photo: Path
    logo: Path
    price: str = ""

    def draw(self, client: RemotionRenderClient) -> str | None:
        priced = bool(self.spec.get("price_ref"))
        if priced and not self.price:
            return "the product has no printable price"
        media = {"base.jpg": self.photo, f"logo{self.logo.suffix}": self.logo}
        request = LayerComposeRequest(
            tenant_id="eval",
            draft_id="eval",
            version_id="eval",
            layer_id="eval",
            position=0,
            spec=self.spec,
            brand=self.brand,
            base_key="base.jpg",
            base_sha256=hashlib.sha256(self.photo.read_bytes()).hexdigest(),
            logo_key=f"logo{self.logo.suffix}",
            price_text=self.price if priced else "",
        )
        still = compose_layer(client, request, read_media=lambda key: media[key].read_bytes())
        self.target.write_bytes(still.png)
        return None


def missing(render: Path) -> str | None:
    """What `render` lacks to draw."""
    if shutil.which("node") is None:
        return "Node is not installed"
    if not (render / "node_modules" / "@remotion" / "renderer").is_dir():
        return f"{render} has no packages installed (npm ci)"
    if not (render / "public" / "fonts").is_dir():
        return f"{render} has no fonts (node scripts/brand-still-fonts.mjs)"
    return None


_WEIGHT = re.compile(r"""(\d{3})\\?["']?\s*:\s*(?:\\n|\s)*\{([^{}]*)\}""")
_FACE = re.compile(
    r"""(?<![\w-])(latin-ext|latin)(\\?["']?\s*:\s*\\?["'])https://fonts\.gstatic\.com/s/([a-z0-9]+)/"""
    r"""[^"'\\]+"""
)


def local_faces(text: str, families: Collection[str], render: Path) -> str:
    """A script of the bundle with the Google addresses of `families` changed for the same faces
    of `@fontsource`, inside the script: drawing asks the network for nothing."""
    ids = {f.lower().replace(" ", ""): f.lower().replace(" ", "-") for f in families}

    def weight(block: re.Match[str]) -> str:
        def face(found: re.Match[str]) -> str:
            subset, middle, family = found.groups()
            if family not in ids:
                return found[0]
            name = f"{ids[family]}-{subset}-{block[1]}-normal.woff2"
            path = render / "node_modules" / "@fontsource" / ids[family] / "files" / name
            if not path.is_file():
                return found[0]
            return f"{subset}{middle}data:font/woff2;base64,{b64encode(path.read_bytes()).decode()}"

        return _FACE.sub(face, block[0])

    return _WEIGHT.sub(weight, text)


def _use_local_faces(bundle: Path, families: Collection[str], render: Path) -> None:
    left = {f.lower().replace(" ", "") for f in families}
    for script in bundle.rglob("*.js"):
        text = script.read_text("utf-8")
        here = {f for f in left if f"fonts.gstatic.com/s/{f}/" in text}
        if here:
            changed = local_faces(text, families, render)
            if changed != text:
                script.write_text(changed, "utf-8")
                left -= here
    if left:
        raise SystemExit(f"no local face for {', '.join(sorted(left))}. Nothing was drawn")


@contextmanager
def service(render: Path, families: Collection[str] = ()) -> Iterator[RemotionRenderClient]:
    """The render service while the block runs. Only this machine reaches it. `families`: the
    faces of the generic pieces."""
    why = missing(render)
    if why:
        raise SystemExit(f"{why}. Nothing was drawn")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="capa-estilo-") as folder:
        env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "LOG_LEVEL": "warn"}
        env |= {f"{n}_DIR": f"{folder}/{n.lower()}" for n in ("RENDERS", "ASSETS", "BUNDLE")}
        env["TMPDIR"] = folder  # the service leaves its bundle where the system says
        with (Path(folder) / "log.txt").open("w+") as log:
            process = subprocess.Popen(
                ["node", "server.mjs"], cwd=render, env=env, stdout=log, stderr=log
            )
            try:
                client = RemotionRenderClient(f"http://127.0.0.1:{port}")
                _wait(client, process, Path(folder) / "log.txt")
                _use_local_faces(Path(folder), families, render)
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


def draw(pieces: list[Piece | GenericPiece], render: Path) -> list[str | None]:
    """Every piece in its `target`. Returns why each one was refused, by the render or by the gate
    the product passes every style through; None = drawn. Any other failure stops."""
    faces = {f for p in pieces if isinstance(p, GenericPiece) for f in p.brand["fonts"].values()}
    out: list[str | None] = []
    with service(render, faces) as client:
        for piece in pieces:
            try:
                out.append(piece.draw(client))
            except RenderServiceError as exc:
                if exc.code != "invalid_parameters":
                    raise
                out.append(f"{exc.code}: {exc.message}")
    return out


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
