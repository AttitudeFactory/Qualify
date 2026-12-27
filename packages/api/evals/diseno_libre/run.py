"""DISENOLIBRE-001, arm B of the blind test: Claude designs each Instagram piece as free HTML/CSS,
sees the rendered PNG and fixes it. No person touches a piece.

It SPENDS MONEY (Claude Opus 5.6). Without `--i-have-spend-authorization` it only lists the cases
and the caps. `--budget-usd` is the cap of ALL the runs together, in one ledger outside every
checkout (`qualify_api.evals.ledger`), and no piece may pass US$0.75 of it. Every call is priced at
its worst before it is made. One attempt per case: a case with a row in `results.jsonl` is never
done again, and a paid answer saved in `--out` is replayed, not bought again. `--workers` cases
run at a time; a call waits when the others' holds leave it less than it could get alone.

    python packages/api/evals/diseno_libre/run.py --cases <cases.json>             # free
    python packages/api/evals/diseno_libre/run.py --create-ledger                  # once, free
    python packages/api/evals/diseno_libre/run.py --cases <cases.json> --out <dir> \
        --i-have-spend-authorization

The HTML is untrusted: it is parsed against an allow-list and written again from what was parsed,
every file goes in as a `data:` URI, a CSP allows nothing else (no scripts) and Chrome resolves no
host. Facts are the system's: the model writes `{{key}}`, never a number.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import io
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps
from qualify_creative.pricing import JsonPricingTable

from qualify_api import claude_tools
from qualify_api.claude_tools import Attribution, ModelConfig
from qualify_api.evals.ledger import Purse, one_try_client

HERE = Path(__file__).parent
MODEL = ModelConfig("claude-opus-5-6", effort="medium")
PROMPT_VERSION = "diseno-libre-v1"
PRICING_VERSION = "v13"
LEDGER = "diseno_libre"
BUDGET_USD = Decimal("7.50")
PIECE_USD = Decimal("0.75")
MAX_REVIEWS = 3
MAX_WORKERS = 4
#: thinking and answer together; lowered to what the money left can pay, never under the minimum
MAX_TOKENS, MIN_TOKENS = 16000, 6000
CALL_EDGE_PX = 1200
SIZES = {"4x5": (1080, 1350), "9x16": (1080, 1920)}
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
APPROVED = "approved"

SYSTEM = """Eres director de arte y diseñador de una marca pequeña. Diseñas una pieza de Instagram \
como un documento HTML completo con CSS propio. La meta: una pieza que detenga el dedo, que se vea \
hecha por un estudio y no por una plantilla. Tienes libertad creativa total: composición, \
tipografía, color, recortes, capas, formas y SVG en línea son decisión tuya.

Exigencia: una idea clara, el producto como protagonista, jerarquía que se entiende en un segundo, \
texto legible en un teléfono, buen contraste, sin espacio muerto ni cortes accidentales, fiel a la \
marca.

Datos: todo precio, hora, dirección, peso o cualquier otro dato se escribe como {{clave}} usando \
solo las claves recibidas, y solo en texto visible. Nunca escribas una cifra tú, ni en el texto ni \
en CSS. No inventes datos, promesas, ofertas ni cualidades que no te hayan dado.

Texto: español neutro, trato de «tú», sin emojis.

Técnica:
- El lienzo mide exactamente el tamaño indicado; nada se desplaza.
- Todo el CSS en <style> o en atributos style. Sin JavaScript, enlaces externos, rutas de archivo, \
@import ni @font-face.
- Imágenes: solo asset:NOMBRE y asset:logo, en src, href de SVG o url().
- Las fuentes de la marca ya están cargadas: úsalas por su nombre de familia.
- No uses listas numeradas ni contadores.

Responde con el documento completo en un único bloque ```html."""

REVIEW = """Mira el PNG de tu pieza como un director de arte exigente: jerarquía, el producto como \
protagonista, espacio desperdiciado, recortes, contraste, legibilidad en un teléfono y coherencia \
con la marca. Di en pocas líneas qué falla y devuelve el documento corregido completo en un bloque \
```html. Si ya no hay nada que mejorar, no devuelvas HTML y termina con una línea que diga solo \
approved."""

# -- the HTML ------------------------------------------------------------------------------

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
_VOID = frozenset({"br", "hr", "img"})
_TAGS = _VOID | frozenset(
    "div span p h1 h2 h3 h4 h5 h6 strong em b i u s sup sub small ul li section article header "
    "footer main aside figure figcaption blockquote table thead tbody tr td th style svg g path "
    "rect circle ellipse line polyline polygon defs lineargradient radialgradient stop clippath "
    "mask text tspan textpath pattern marker symbol use image filter fegaussianblur feoffset "
    "feblend fecolormatrix fecomposite feflood femerge femergenode feturbulence fedisplacementmap "
    "femorphology fedropshadow fecomponenttransfer fefunca fefuncr fefuncg fefuncb".split()
)
#: they say nothing the runner does not write itself
_DROPPED = frozenset({"meta", "title", "desc"})
_LINKS = frozenset({"src", "href", "xlink:href"})
_BANNED_ATTRS = frozenset(
    "srcset action formaction data poster background ping manifest srcdoc http-equiv".split()
)
_REFERENCE = re.compile(r"asset:([A-Za-z0-9_-]+)|#[\w-]+")
_URL = re.compile(r"url\(\s*(['\"]?)(asset:[A-Za-z0-9_-]+|#[\w-]+)\1\s*\)", re.IGNORECASE)
_STRING = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'")
#: a `/*` inside a string opens no comment
_STRING_OR_COMMENT = re.compile(
    r"(\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')|/\*.*?(?:\*/|\Z)", re.DOTALL
)


@dataclass
class Page:
    """The document as the runner wrote it again. `unsafe` keeps it from Chrome; `invented` only
    keeps it from being the final piece."""

    html: str = ""
    unsafe: list[str] = field(default_factory=list)
    invented: list[str] = field(default_factory=list)

    @property
    def problems(self) -> list[str]:
        return list(dict.fromkeys(self.unsafe + self.invented))


def _numeric(text: str) -> bool:
    return any(char.isnumeric() for char in text)


def _plain_css(css: str) -> str:
    """Without comments and escapes: `u\\72l(` is `url(` to Chrome."""
    css = _STRING_OR_COMMENT.sub(lambda match: match[1] or " ", css)

    def character(match: re.Match[str]) -> str:
        code = int(match[1], 16)
        return chr(code) if 0 < code <= 0x10FFFF else "\ufffd"

    css = re.sub(r"\\([0-9a-fA-F]{1,6})\s?", character, css)
    return re.sub(r"\\(.)", r"\1", css)


class _Rewriter(HTMLParser):
    def __init__(self, facts: dict[str, str], assets: dict[str, str]) -> None:
        super().__init__(convert_charrefs=True)
        self.facts, self.assets, self.page = facts, assets, Page()
        self.styles: list[str] = []
        self.body: list[str] = []
        self.root: dict[str, str] = {"html": "", "body": ""}
        self._inside = ""  # "style", "title" or "desc"

    def _asset(self, reference: str) -> str:
        if not reference.startswith("asset:"):
            return reference
        name = reference.removeprefix("asset:")
        if name not in self.assets:
            self.page.unsafe.append(f"no existe el recurso {reference}")
        return self.assets.get(name, "")

    def _css(self, css: str) -> str:
        plain = _plain_css(css)
        low = plain.lower()
        if "<" in css:
            self.page.unsafe.append("el CSS no puede llevar «<»")
        if re.search(r"@import|@font-face|image-set|(?<![\w-])src\(|expression\(", low):
            self.page.unsafe.append("CSS no permitido: @import, @font-face, image-set o src()")
        if low.count("url(") != len(_URL.findall(plain)):
            self.page.unsafe.append("url() solo admite asset:NOMBRE o #id")
        if "{{" in plain:
            self.page.invented.append("los {{datos}} van solo en texto visible, no en CSS")
        if re.search(r"counters?\(|attr\(|list-style[^;}]*(decimal|roman)", low):
            self.page.invented.append("el CSS no genera texto: sin counter(), attr() ni listas")
        rest = re.sub(r"(?<![\w-])font(-family)?\s*:[^;}]*", "", _URL.sub("", plain))
        if any(_numeric(text) for text in _STRING.findall(rest)):
            self.page.invented.append("hay cifras escritas en un texto del CSS")
        # `plain` is what was checked, but the escapes of `content` must stay as written
        return _URL.sub(lambda m: f'url("{self._asset(m[2])}")', css)

    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        out = []
        for name, value in attrs:
            value = value or ""
            if not re.fullmatch(r"[a-z_][\w:.-]*", name) or name.startswith("on"):
                self.page.unsafe.append(f"atributo no permitido: {name[:40]}")
                continue
            if name in _BANNED_ATTRS:
                self.page.unsafe.append(f"atributo no permitido: {name}")
                continue
            if "{{" in value:
                self.page.invented.append("los {{datos}} van solo en texto visible")
            if name in _LINKS:
                if not _REFERENCE.fullmatch(value):
                    self.page.unsafe.append(f"{name} solo admite asset:NOMBRE o #id en <{tag}>")
                    continue
                value = self._asset(value)
            elif name == "style" or "url(" in _plain_css(value).lower():
                value = self._css(value)
            out.append(f' {name}="{html.escape(value)}"')
        return "".join(out)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("html", "body"):
            self.root[tag] += self._attrs(tag, attrs)
        elif tag in _DROPPED:
            self._inside = tag if tag != "meta" else self._inside
        elif tag == "head":
            return
        elif tag not in _TAGS:
            self.page.unsafe.append(f"etiqueta no permitida: <{tag}>")
        elif tag == "style":
            self._inside = tag
        else:
            self.body.append(f"<{tag}{self._attrs(tag, attrs)}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == self._inside:
            self._inside = ""
        elif tag in _TAGS and tag not in _VOID and tag != "style":
            self.body.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self._inside == "style":
            self.styles.append(self._css(data))
            return
        if self._inside:
            return
        if _numeric(PLACEHOLDER.sub("", data)):
            found = " ".join(data.split())[:80]
            self.page.invented.append(f"cifra escrita a mano, usa un {{{{dato}}}}: «{found}»")

        def fact(match: re.Match[str]) -> str:
            if match[1] not in self.facts:
                self.page.invented.append(f"no existe el dato {match[0]}")
                return match[0]
            return html.escape(self.facts[match[1]])

        self.body.append(PLACEHOLDER.sub(fact, html.escape(data, quote=False)))


def build_page(
    document: str, facts: dict[str, str], assets: dict[str, str], fonts_css: str = ""
) -> Page:
    """`assets`: name -> data URI. Facts go in escaped, files as data."""
    rewriter = _Rewriter(facts, assets)
    rewriter.feed(document)
    rewriter.close()
    csp = "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'"
    page = rewriter.page
    page.html = (
        f'<!doctype html><html{rewriter.root["html"]}><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">'
        f"<style>{fonts_css}</style><style>{''.join(rewriter.styles)}</style></head>"
        f"<body{rewriter.root['body']}>{''.join(rewriter.body)}</body></html>"
    )
    return page


def read_answer(text: str) -> tuple[str | None, bool]:
    """(the document, approved). Neither: an answer the loop cannot use."""
    blocks = re.findall(r"```html\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if blocks:
        return blocks[-1].strip(), False
    lines = [line.strip(" .`*«»\"'").lower() for line in text.splitlines() if line.strip()]
    return None, bool(lines) and lines[-1] == APPROVED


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


def image_block(path: Path) -> dict[str, Any]:
    """As the model sees it: at most `CALL_EDGE_PX` on its long edge."""
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)
        image.thumbnail((CALL_EDGE_PX, CALL_EDGE_PX))
        alpha = image.mode in ("RGBA", "LA") or "transparency" in image.info
        out = io.BytesIO()
        if alpha:
            image.convert("RGBA").save(out, "PNG")
        else:
            image.convert("RGB").save(out, "JPEG", quality=90)
    source = {
        "type": "base64",
        "media_type": "image/png" if alpha else "image/jpeg",
        "data": base64.b64encode(out.getvalue()).decode(),
    }
    return {"type": "image", "source": source}


def brief(brand: Brand, case: dict[str, Any]) -> list[dict[str, Any]]:
    def text(value: str) -> dict[str, Any]:
        return {"type": "text", "text": value}

    width, height = SIZES[case["format"]]
    facts = "\n".join(f"- {{{{{key}}}}} = {value}" for key, value in case["facts"].items())
    families = ", ".join(dict.fromkeys(font["family"] for font in brand.fonts))
    blocks = [
        text(
            f"Pedido del cliente: {case['request']}\nLienzo: {width}x{height} px\n"
            f"Marca: {brand.name}\nPaleta: {json.dumps(brand.palette, ensure_ascii=False)}\n"
            f"Familias de fuente cargadas: {families}\n"
            f"Datos disponibles (escribe la clave, no el valor):\n{facts or '- ninguno'}"
        ),
        text("Logo (asset:logo):"),
        image_block(brand.logo),
    ]
    for reference in brand.references:
        blocks += [text("Pieza de referencia de la marca (no se inserta):"), image_block(reference)]
    for asset in case["assets"]:
        about = asset.get("description", "")
        blocks += [text(f"Foto asset:{asset['name']}: {about}"), image_block(asset["path"])]
    return blocks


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
        finally:
            try:
                os.killpg(process.pid, signal.SIGTERM)  # its helpers too
            except (ProcessLookupError, PermissionError):
                pass
            process.wait(timeout=10)
    if not png.is_file():
        raise RuntimeError(f"Chrome wrote no screenshot of {source}")
    with Image.open(png) as image:
        if image.size != size:
            raise RuntimeError(f"Chrome rendered {image.size}, not {size}")


# -- the money and the loop ----------------------------------------------------------------


class OutOfBudget(Exception):
    """The total cap, not the piece's: the case stays open for a later run."""


class PieceCap(Exception):
    pass


def _price(unit: str) -> Decimal:
    table = JsonPricingTable(PRICING_VERSION)
    return table.unit_price(model_id=MODEL.model_id, unit=unit) / Decimal(1_000_000)


def usage_usd(usage: Any) -> tuple[Decimal, dict[str, int]]:
    counts = {
        unit: int(getattr(usage, name, 0) or 0)
        for unit, name in (
            ("per_mtok_in", "input_tokens"),
            ("per_mtok_out", "output_tokens"),
            ("per_mtok_cache_read", "cache_read_input_tokens"),
            ("per_mtok_cache_write", "cache_creation_input_tokens"),
        )
    }
    total = sum((_price(unit) * count for unit, count in counts.items()), Decimal(0))
    return total, counts


def fit_tokens(input_tokens: int, piece_left: Decimal, total_left: Decimal) -> tuple[int, Decimal]:
    """(`max_tokens`, the worst the call can bill), or the cap that refuses it."""
    held = _price("per_mtok_in") * int(input_tokens * 1.02 + 200)
    room = min(piece_left, total_left) - held
    tokens = min(MAX_TOKENS, int(room / _price("per_mtok_out")))
    if tokens < MIN_TOKENS:
        raise (OutOfBudget if total_left < piece_left else PieceCap)()
    return tokens, held + _price("per_mtok_out") * tokens


def hold(purse: Purse, key: str, what: str, case_id: str, input_tokens: int) -> tuple[int, Decimal]:
    """`fit_tokens` and the hold in one step. While other calls are in flight, their worst-case
    holds are not money spent: wait for one to settle instead of refusing or shrinking this call."""
    with purse.changed:
        while True:
            piece_left = PIECE_USD - sum(purse.booked(f"{case_id}|"), Decimal(0))
            total_left = purse.left
            try:
                max_tokens, worst = fit_tokens(input_tokens, piece_left, total_left)
            except OutOfBudget:
                if not purse.flying:
                    raise
            else:
                if (
                    not purse.flying
                    or total_left >= piece_left
                    or max_tokens == fit_tokens(input_tokens, piece_left, piece_left)[0]
                ):
                    break
            purse.changed.wait()
        purse.write(key, worst, what)
        purse.flying += 1
    return max_tokens, worst


def ask(client: Any, content: list[dict[str, Any]], purse: Purse, case_id: str) -> dict[str, Any]:
    """One paid call: held in the ledger at its worst before it goes, at its cost after."""
    messages = [{"role": "user", "content": content}]
    counted = client.messages.count_tokens(model=MODEL.model_id, system=SYSTEM, messages=messages)
    key, what = os.urandom(6).hex(), f"{case_id}|{PROMPT_VERSION}"
    max_tokens, _ = hold(purse, key, what, case_id, counted.input_tokens)
    try:
        started = time.monotonic()
        try:
            response = claude_tools.messages_create(
                client,
                MODEL,
                attribution=Attribution.no_business(
                    "eval-diseno-libre", prompt_version=PROMPT_VERSION
                ),
                model=MODEL.model_id,
                max_tokens=max_tokens,
                system=SYSTEM,
                messages=messages,
                output_config={"effort": MODEL.effort},
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if status is not None and 400 <= status < 500:
                purse.write(key, Decimal(0), what)  # refused at the door: nothing was billed
            raise
        usd, tokens = usage_usd(response.usage)
        purse.write(key, usd, what)
    finally:
        with purse.changed:
            purse.flying -= 1
            purse.changed.notify_all()
    text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
    return {
        "text": text,
        "stop_reason": response.stop_reason,
        "model_served": getattr(response, "model", None),
        "tokens": tokens,
        "max_tokens": max_tokens,
        "usd": str(usd),
        "seconds": round(time.monotonic() - started, 1),
    }


def _digest(brand: Brand, case: dict[str, Any]) -> str:
    files = [brand.logo, *brand.references, *[f["path"] for f in brand.fonts]]
    files += [a["path"] for a in case["assets"]]
    said = json.dumps([SYSTEM, REVIEW, brand.name, brand.palette, case], default=str)
    seen = hashlib.sha256(said.encode())
    for path in files:
        seen.update(path.read_bytes())
    return seen.hexdigest()[:16]


Renderer = Callable[[str, tuple[int, int], Path], None]


def run_case(
    client: Any, brand: Brand, case: dict[str, Any], out: Path, purse: Purse, draw: Renderer
) -> dict[str, Any]:
    folder = out / case["id"]
    folder.mkdir(parents=True, exist_ok=True)
    digest = _digest(brand, case)
    size = SIZES[case["format"]]
    assets = {"logo": data_uri(brand.logo)}
    assets |= {a["name"]: data_uri(a["path"]) for a in case["assets"]}
    faces = fonts_css(brand.fonts)
    briefing = brief(brand, case)

    document, page, png = "", Page(), None
    final: tuple[int, Path] | None = None
    violations: list[list[str]] = []
    calls: list[dict[str, Any]] = []
    approved, stopped, drawing = False, "", 0.0
    for number in range(1 + MAX_REVIEWS):
        saved = folder / f"round{number}.json"
        if saved.is_file():
            answer = json.loads(saved.read_text("utf-8"))
            if answer["inputs"] != digest:
                raise SystemExit(f"{folder} holds answers to other inputs: use another --out")
        else:
            content = list(briefing)
            if number == 0:
                content.append({"type": "text", "text": "Diseña la pieza."})
            else:
                content.append(
                    {"type": "text", "text": f"Tu HTML actual:\n```html\n{document}\n```"}
                )
                if png:
                    content += [{"type": "text", "text": "Así se ve:"}, image_block(png)]
                found = "\n".join(f"- {p}" for p in page.problems) or "- ninguno"
                content.append(
                    {"type": "text", "text": f"Problemas que debes corregir:\n{found}\n\n{REVIEW}"}
                )
            try:
                answer = ask(client, content, purse, case["id"])
            except PieceCap:
                stopped = "piece_cap"
                break
            answer["inputs"] = digest
            saved.write_text(json.dumps(answer, ensure_ascii=False, indent=2), "utf-8")
        calls.append(answer)
        if answer["stop_reason"] in ("refusal", "max_tokens"):
            stopped = answer["stop_reason"]
            break
        returned, approved = read_answer(answer["text"])
        if returned is None:
            stopped = "" if approved else "no_html"
            break
        document = returned
        page = build_page(document, case["facts"], assets, faces)
        violations.append(page.problems)
        png = None
        if page.unsafe:
            (folder / f"round{number}.rejected.txt").write_text(document, "utf-8")
            continue
        png = folder / f"round{number}.png"
        started = time.monotonic()
        draw(page.html, size, png)
        drawing += time.monotonic() - started
        if not page.invented:
            final = (number, png)

    if final:
        shutil.copyfile(final[1], folder / "final.png")
    return {
        "id": case["id"],
        "format": case["format"],
        "status": "ok" if final else "failed",
        "reason": "" if final else stopped or "no render without violations",
        "stopped": stopped,
        "approved": approved,
        "final_round": final[0] if final else None,
        "rounds": len(calls),
        "model": MODEL.model_id,
        "effort": MODEL.effort,
        "models_served": sorted({c["model_served"] for c in calls if c["model_served"]}),
        "prompt_version": PROMPT_VERSION,
        "pricing_version": PRICING_VERSION,
        "inputs": digest,
        "usd": str(sum(purse.booked(f"{case['id']}|"), Decimal(0))),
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

    def one(case: dict[str, Any]) -> None:
        if stop.is_set():
            return
        if case["id"] in done:
            print(f"{case['id']}: already done")
            return
        try:
            row = run_case(client, brand, case, out, purse, draw)
            with saving:
                with results.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"{case['id']}: {row['status']}, {row['rounds']} calls, US${row['usd']}")
        except OutOfBudget:
            stop.set()
            print(f"{case['id']}: the total budget does not pay for the next call. Stopped")
        except Exception as exc:  # noqa: BLE001 — a fault of the machine, not a design
            stop.set()
            print(f"{case['id']}: {type(exc).__name__}: {exc}. Run again to resume")
        except BaseException:  # the ledger, other inputs, Ctrl+C: no new case either
            stop.set()
            raise

    if workers == 1:
        for case in cases:
            one(case)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                list(pool.map(one, cases))
            except BaseException:
                stop.set()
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
