# ruff: noqa: E501  (Spanish prompt text kept verbatim: changing it changes PROMPT_VERSION)
"""SISVIS-003 (m-25195545): style proposals with social-network photos and no catalog.

The rules (photo choice, sample text, «publishable», spend cap) are in ``README.md``, committed
before the first paid call. One round per business, four ``v1`` proposals, Claude Opus 5.5 @ high.
Proposals pass the merged ``validate_v1`` and are drawn by the merged ``brand_still`` through a
LOCAL render service. Nothing here touches the database, R2 or production.

Client data stays outside the repo, under ``$QUALIFY_EVAL_OUT``:

    _inputs/businesses.json   list of {slug, anon, name, rubro, country, places, handle, logo,
                              photos: {product_hero|product_alt|story: {src, crop, what, title,
                              description}}, hours}
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from qualify_creative.brand_system.compile import compile_to_v0
from qualify_creative.brand_system.library import LIBRARY_VERSION, load_fonts, load_library
from qualify_creative.brand_system.model_v1 import BackgroundVariant, ProposalV1
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.brand_system.validator import VALIDATOR_VERSION, BrandContext, validate_v1
from qualify_creative.render.brand_still import BrandStillRequest, compose_brand_still
from qualify_creative.render.client import RemotionRenderClient

from qualify_api import claude_tools
from qualify_api.claude_tools import PRICES, Attribution, ModelConfig
from qualify_api.creative.logo_palette import extract_palette

MODEL = "claude-opus-5-5"
EFFORT = "high"
CONFIG = ModelConfig(MODEL, effort=EFFORT)
FEATURE = "eval-estilo-fotos-redes"
PROMPT_VERSION = "estilo-marca-redes-v1"
MAX_TOKENS = 20_000
PROPOSALS = 4
CAP_TOTAL = Decimal("1.50")
CAP_ROUND = Decimal("0.50")
SC_CREDIT_USD = Decimal("0.0019")
PRICE_IN, PRICE_OUT = (Decimal(str(p)) for p in PRICES[MODEL])
PIECES = ("product_hero", "product_alt", "story", "hours")

SYSTEM = """Eres director de arte para pequeños negocios de Colombia, Venezuela y Uruguay. Propones la IDENTIDAD VISUAL de un negocio como DATOS para un motor de composición (Remotion) que ya tiene la geometría resuelta por el equipo de diseño.

Tú solo eliges, de listas cerradas:
- la paleta por ROLES (hex solo aquí): background, background_alt (segundo tono del fondo), surface (tarjetas, sellos), on_surface (texto sobre surface), ink (texto sobre el fondo), accent (resaltado: segunda línea del titular, etiqueta), on_accent (texto sobre accent), shadow (sombras), pop (decoración);
- tipografías de la lista cerrada (familia y uno de sus pesos): display (titulares), body (descripciones), label (etiquetas y cinta);
- una variante de fondo con parámetros acotados;
- variantes de componentes, cada color como ROL;
- una variante de receta (composición) por tipo de pieza, de la biblioteca;
- el tono: una línea de voz, una etiqueta corta por pieza (≤ 26 caracteres) y hasta 3 frases cortas para la cinta (≤ 28).

No escribes títulos, descripciones, precios, horarios, direcciones ni rutas de imágenes: el motor los toma de los datos del negocio. Nada de hex fuera de `colors`, nada de cajas ni píxeles.

Reglas que descartan la propuesta entera si fallan:
- Contraste (WCAG) contra background Y contra background_alt: ink ≥ 4,5:1; accent ≥ 4,5:1 si la etiqueta es outline, underline o plain, y ≥ 3:1 si es la segunda línea del titular o el precio plain. En sus propios fondos: on_surface sobre surface ≥ 4,5:1; on_accent sobre accent ≥ 4,5:1; la tinta de la etiqueta, de la cinta y del sello sobre su relleno ≥ 4,5:1. Con highlight_second, la tinta de la etiqueta sobre second_color ≥ 3:1.
- Etiquetas y cinta: sin cifras, sin precios ni la palabra «gratis», sin el nombre del negocio, sin ciudades ni lugares, y sin nada que el negocio no haya dicho (envíos, descuentos, horarios, «hecho hoy»).

Criterio:
- Los colores del logo mandan: que se reconozca la marca en las cuatro propuestas. No propongas una paleta ajena.
- Las fotos vienen de las redes del negocio, tomadas con teléfono y con fondo: el marco del producto debe ser disc, arch, rounded o blob. Mira cada foto y elige el marco y el color de fondo que la favorecen.
- Español neutro, sin anglicismos ni jerga de un país.
- Las propuestas deben ser de FAMILIAS DE ESTILO claramente distintas: cambia la familia del titular, el fondo, el color de fondo, el marco y la receta, no solo un detalle."""


def out_dir() -> Path:
    root = os.environ.get("QUALIFY_EVAL_OUT")
    if not root:
        raise SystemExit("set QUALIFY_EVAL_OUT (private folder, outside git)")
    return Path(root)


def businesses() -> list[dict[str, Any]]:
    return json.loads((out_dir() / "_inputs" / "businesses.json").read_text())


# ------------------------------------------------------------------ meter
class Meter:
    """The hard cap. A call is booked at its worst case BEFORE it goes and settled after, so a
    crash or a lost answer still counts."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data = (
            json.loads(path.read_text())
            if path.exists()
            else {"cap_usd": str(CAP_TOTAL), "entries": []}
        )

    @property
    def spent(self) -> Decimal:
        return sum((Decimal(e["usd"]) for e in self.data["entries"]), Decimal(0))

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False))

    def book(self, kind: str, usd: Decimal, **info: Any) -> dict[str, Any]:
        if kind == "claude":
            before = sum(
                (Decimal(e["usd"]) for e in self.data["entries"] if e.get("slug") == info["slug"]),
                Decimal(0),
            )
            if before + usd > CAP_ROUND:
                raise SystemExit(f"METER: round {info['slug']}: {before + usd:.4f} > {CAP_ROUND}")
        if self.spent + usd > CAP_TOTAL:
            raise SystemExit(f"METER: {self.spent:.4f} + {usd:.4f} > {CAP_TOTAL}")
        entry = {"kind": kind, "usd": str(usd), "at": _now(), "settled": False, **info}
        self.data["entries"].append(entry)
        self._save()
        return entry

    def settle(self, entry: dict[str, Any], usd: Decimal, **info: Any) -> None:
        entry.update(usd=str(usd), settled=True, **info)
        self._save()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def meter() -> Meter:
    return Meter(out_dir() / "_spend" / "ledger.json")


# ------------------------------------------------------------------ inputs
def photo_path(slug: str, piece: str) -> Path:
    return out_dir() / slug / "photos" / f"{piece}.jpg"


def photos() -> None:
    """Apply the crops of businesses.json (README §1, D2) and copy the logo as it is."""
    for b in businesses():
        for piece, p in b["photos"].items():
            image = Image.open(out_dir() / "_inputs" / p["src"]).convert("RGB")
            if p.get("crop"):
                image = image.crop(tuple(p["crop"]))
            path = photo_path(b["slug"], piece)
            path.parent.mkdir(parents=True, exist_ok=True)
            image.save(path, quality=95)
            print(b["slug"], piece, image.size)
        logo = (out_dir() / "_inputs" / b["logo"]).read_bytes()
        (out_dir() / b["slug"] / "photos" / "logo.jpg").write_bytes(logo)
        print(b["slug"], "palette", extract_palette(logo))


def _image_block(path: Path, side: int) -> dict[str, Any]:
    small = path.with_name(f"_model-{path.name}")
    image = Image.open(path).convert("RGB")
    image.thumbnail((side, side))
    image.save(small, quality=88)
    data = base64.b64encode(small.read_bytes()).decode()
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg", "data": data},
    }


def _reference() -> str:
    library = load_library(LIBRARY_VERSION)
    lines = ["Familias tipográficas permitidas (familia: pesos):"]
    lines += [
        f"- {name}: {', '.join(map(str, f.weights))}"
        for name, f in load_fonts(library.fonts_version).families.items()
    ]
    lines.append("\nVariantes de receta (id · formato · bloques):")
    lines += [f"- {v.id} · {v.format} · {v.summary}" for v in library.variants]
    return "\n".join(lines)


def _example(pieces: list[str]) -> dict[str, Any]:
    roles = "background background_alt surface on_surface ink accent on_accent shadow pop".split()
    recipes = {
        "product_hero": "product_hero.…",
        "product_alt": "product_hero.… (otra variante)",
        "story": "story.…",
        "hours": "hours.…",
    }
    return {
        "id": "minusculas-con-guiones",
        "name": "Nombre corto (≤ 32)",
        "style_family": "familia de estilo (≤ 60)",
        "rationale": "Dos frases (≤ 400): por qué le sirve a este negocio.",
        "colors": {r: "#RRGGBB" for r in roles},
        "typography": {
            "display": {
                "family": "…",
                "weight": 800,
                "letter_spacing_em": -0.03,
                "uppercase": False,
            },
            "body": {"family": "…", "weight": 600},
            "label": {"family": "…", "weight": 800, "letter_spacing_em": 0.08, "uppercase": True},
        },
        "background": {
            "variant": "rays",
            "color": "pop",
            "opacity": 0.25,
            "scale": 1.0,
            "angle_deg": 0,
        },
        "shapes": {
            "radius_px": 24,
            "tilt_deg": -2,
            "shadow": "hard|soft|none",
            "shadow_offset_px": 8,
        },
        "components": {
            "tag": {
                "variant": "tilted_block|pill|outline|underline|plain",
                "fill": "accent",
                "ink": "on_accent",
            },
            "headline": {
                "variant": "two_tone_stacked|single_color|outline_second|highlight_second",
                "split": "first_word|last_word|none",
                "first_color": "ink",
                "second_color": "accent",
                "shadow": True,
            },
            "price": {
                "variant": "flag|badge|circle|ticket|plain",
                "fill": "accent",
                "ink": "on_accent",
                "show_code": True,
            },
            "stamp": {
                "variant": "circle_ring|starburst|scallop|none",
                "fill": "surface",
                "ink": "on_surface",
                "ring": "accent",
            },
            "ticker": {"enabled": True, "fill": "accent", "ink": "on_accent"},
            "product_frame": {
                "variant": "disc|arch|rounded|blob",
                "ring": "surface",
                "glow": "accent",
            },
            "info_card": {
                "variant": "card|chip|outline|plain",
                "fill": "surface",
                "ink": "on_surface",
            },
            "logo": {"variant": "plain|on_badge", "badge": "surface"},
            "sparkle": {"enabled": True, "color": "surface"},
        },
        "tone": {
            "voice": "una línea (10–160)",
            "tags": {p: "…" for p in pieces},
            "ticker": ["…", "…"],
        },
        "recipes": {p: recipes[p] for p in pieces},
    }


def pieces_of(b: dict[str, Any]) -> list[str]:
    return [p for p in PIECES if p in b["photos"] or (p == "hours" and b.get("hours"))]


def build_user(b: dict[str, Any]) -> list[dict[str, Any]]:
    folder = out_dir() / b["slug"] / "photos"
    pieces = pieces_of(b)
    content = [_image_block(folder / "logo.jpg", 600)]
    described = []
    for piece in ("product_hero", "product_alt", "story"):
        p = b["photos"][piece]
        path = photo_path(b["slug"], piece)
        width, height = Image.open(path).size
        content.append(_image_block(path, 1000))
        described.append(
            {
                "pieza": piece,
                "foto": f"imagen {len(content)}",
                "muestra": p["what"],
                "tamano_px": f"{width}x{height}",
                "titulo": p["title"],
                "descripcion": p["description"] or "(sin descripción)",
            }
        )
    data = {
        "nombre": b["name"],
        "a_que_se_dedica": b["rubro"],
        "pais": b["country"],
        "colores_del_logo": extract_palette((folder / "logo.jpg").read_bytes()),
        "logo": "imagen 1: es la foto de perfil, un cuadrado opaco con su propio color de fondo",
        "catalogo": "no tiene productos cargados; no hay precios",
        "fotos_de_sus_redes": described,
        "horario": "sí, lo publica" if b.get("hours") else "no lo publica",
    }
    backgrounds = ", ".join(v for v in BackgroundVariant.__args__ if v != "pattern")
    hours = (
        ", hours (su horario, 4:5, sin foto)"
        if "hours" in pieces
        else ". No publica horario: no elijas receta de horario"
    )
    text = f"""Datos del negocio (salen de sus redes sociales):
{json.dumps(data, ensure_ascii=False, indent=1)}

{_reference()}

Piezas que se dibujarán: product_hero (su producto, sin precio, 4:5), product_alt (otra pieza de producto, 4:5), story (historia 9:16 llevada por la foto){hours}.

Ten en cuenta:
- El logo es un cuadrado opaco. Con logo plain se ve como un cuadro pegado, salvo que background sea casi el mismo color de su borde. Con on_badge queda dentro de un círculo del color de badge: usa como badge un rol cuyo color sea casi el del borde del logo.
- En la historia, story.full_photo cubre 1080x1920: una foto de menos de 900 px de ancho se verá borrosa ahí. story.half_photo usa 1080x1150 y story.framed_photo unos 710x610.

Forma de cada propuesta (cumple tipos y rangos: opacity 0,05–0,6; scale 0,5–2; angle_deg −45–45; radius_px 0–60; tilt_deg −6–6; shadow_offset_px 0–16; letter_spacing_em −0,08–0,2; variantes de fondo: {backgrounds}):
{json.dumps(_example(pieces), ensure_ascii=False, indent=1)}

Responde SOLO con un objeto JSON {{"proposals": [p1, p2, p3, p4]}}, sin texto alrededor."""
    content.append({"type": "text", "text": text})
    return content


# ------------------------------------------------------------------ paid round
def _client(http_client: Any = None) -> Any:
    import anthropic

    env_file = Path(os.environ.get("QUALIFY_ENV_FILE", ".env"))
    env = dict(
        line.split("=", 1)
        for line in env_file.read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    for name in ("QUALIFY_ANTHROPIC_EVAL_API_KEY", "QUALIFY_ANTHROPIC_API_KEY"):
        key = env.get(name, "").strip().strip("\"'")
        if key:
            print(f"using {name}")
            # no retries: a retried request could be billed twice behind the meter
            return anthropic.Anthropic(
                api_key=key, max_retries=0, timeout=600, http_client=http_client
            )
    raise SystemExit(f"no Anthropic key in {env_file}")


def usd(tokens_in: int, tokens_out: int) -> Decimal:
    return (tokens_in * PRICE_IN + tokens_out * PRICE_OUT) / 1_000_000


def rounds(*, spend: bool, only: str | None, http_client: Any = None) -> None:
    client = _client(http_client)
    ledger = meter()
    booked: list[claude_tools.ClaudeConsumption] = []
    claude_tools.configure_consumption_sink(booked.append)  # never the DB ledger
    for b in businesses():
        slug = b["slug"]
        if only and slug != only:
            continue
        folder = out_dir() / slug
        if (folder / "raw.txt").exists():
            print(f"{slug}: round already run, not repeated")
            continue
        messages = [{"role": "user", "content": build_user(b)}]
        counted = client.messages.count_tokens(
            model=MODEL, system=SYSTEM, messages=messages
        ).input_tokens
        worst = usd(counted, MAX_TOKENS)
        print(
            f"{slug}: {counted} input tokens, worst case US${worst:.4f}, spent US${ledger.spent:.4f}"
        )
        if not spend:
            continue
        entry = ledger.book("claude", worst, slug=slug, model=MODEL, prompt_version=PROMPT_VERSION)
        started = time.monotonic()
        # the one metered door (m-24955649); the request is the one SISVIS-003 measured,
        # except that the answer arrives whole instead of streamed
        answer = claude_tools.messages_create(
            client,
            CONFIG,
            attribution=Attribution.no_business(FEATURE, prompt_version=PROMPT_VERSION),
            model=MODEL,
            max_tokens=MAX_TOKENS,
            output_config={"effort": EFFORT},
            system=SYSTEM,
            messages=messages,
        )
        seconds = round(time.monotonic() - started, 1)
        if not booked:
            raise SystemExit(f"{slug}: the answer was not booked; it stays at its worst case")
        paid = booked.pop()
        ledger.settle(
            entry,
            paid.cost_usd,
            model_served=answer.model,
            input_tokens=paid.input_tokens,
            output_tokens=paid.output_tokens,
            seconds=seconds,
            stop_reason=answer.stop_reason,
            feature=paid.attribution.feature,
            pricing_version=paid.pricing_table_version,
        )
        (folder / "raw.txt").write_text("".join(x.text for x in answer.content if x.type == "text"))
        print(json.dumps(entry, ensure_ascii=False))
    print(f"TOTAL US${ledger.spent:.4f} of {CAP_TOTAL}")


# ------------------------------------------------------------------ validate + render
def _parse(raw: str) -> list[Any]:
    try:
        return json.loads(raw[raw.find("{") : raw.rfind("}") + 1])["proposals"]
    except (ValueError, KeyError):
        return []


def content_for(b: dict[str, Any], piece: str, tone: Any) -> dict[str, Any]:
    brand = {"name": b["name"], "logo": "asset://logo"}
    if piece == "hours":
        return {"brand": brand, "hours": {**b["hours"], "ticker": tone.ticker}}
    p = b["photos"][piece]
    if piece == "story":
        story = {
            "photo": "asset://story",
            "kicker": tone.tags.get("story", ""),
            "title": p["title"],
            "place": f"@{b['handle']}",
            "ticker": tone.ticker,
        }
        return {"brand": brand, "story": story}
    product = {
        "title": p["title"],
        "description": p["description"],
        "photo": f"asset://{piece}",
        "cutout": False,
    }
    return {"brand": brand, "ticker": tone.ticker, "product": product}


def _distance(a: str, b: str) -> float:
    return math.dist(*(tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) for c in (a, b)))


def distinct_pairs(proposals: dict[int, Any]) -> dict[str, int]:
    """README §3: how many of the five traits each pair of valid proposals differs in."""
    pairs = {}
    numbers = sorted(proposals)
    for i, a in enumerate(numbers):
        for c in numbers[i + 1 :]:
            x, y = proposals[a], proposals[c]
            pairs[f"{a}-{c}"] = (
                (x.typography.display.family != y.typography.display.family)
                + (x.background.variant != y.background.variant)
                + (_distance(x.colors.background, y.colors.background) >= 60)
                + (x.components.product_frame.variant != y.components.product_frame.variant)
                + (x.recipes["product_hero"] != y.recipes["product_hero"])
            )
    return pairs


def render(base_url: str) -> None:
    client = RemotionRenderClient(base_url)
    ledger = meter()
    metrics: dict[str, Any] = {
        "test": "SISVIS-003",
        "model": MODEL,
        "effort": EFFORT,
        "prompt_version": PROMPT_VERSION,
        "library_version": LIBRARY_VERSION,
        "validator_version": VALIDATOR_VERSION,
        "spent_usd": str(ledger.spent),
        "businesses": {},
    }
    for b in businesses():
        slug, folder = b["slug"], out_dir() / b["slug"]
        if not (folder / "raw.txt").exists():
            continue

        def read_asset(asset_id: str, folder: Path = folder) -> tuple[bytes, str]:
            return (folder / "photos" / f"{asset_id}.jpg").read_bytes(), "image/jpeg"

        brand = BrandContext(
            business_name=b["name"], product_names=[], places=b["places"], has_second_price=False
        )
        rows, valid = [], {}
        for n, raw in enumerate(_parse((folder / "raw.txt").read_text()), 1):
            proposal, problems = validate_v1(raw, brand)
            row = {
                "n": n,
                "name": raw.get("name"),
                "valid": proposal is not None,
                "problems": problems,
            }
            rows.append(row)
            if proposal is None:
                continue
            valid[n] = proposal
            document = compile_to_v0(
                proposal,
                library_version=LIBRARY_VERSION,
                brand=b["name"],
                model=MODEL,
                prompt_version=PROMPT_VERSION,
                created_at=_now()[:10],
            )
            (folder / f"p{n}.system.json").write_text(
                json.dumps(document, ensure_ascii=False, indent=1)
            )
            reports, scales, warnings = [], {}, []
            pieces = pieces_of(b)
            for piece in pieces:
                still = compose_brand_still(
                    client,
                    BrandStillRequest(
                        tenant_id="local",
                        draft_id="sisvis-003",
                        style_version_id=f"{slug}-{n}",
                        recipe=piece,
                        document=document,
                        content=content_for(b, piece, proposal.tone),
                    ),
                    read_asset=read_asset,
                )
                (folder / f"p{n}-{piece}.png").write_bytes(still.png)
                reports.append(still.piece_report)
                scales[piece] = still.piece_report.smallest_text_scale
                warnings += [f"{piece}: {w}" for w in still.warnings]
            row.update(
                discarded_at_render=check_render(reports, dict.fromkeys(pieces, False)),
                smallest_text_scale=scales,
                warnings=warnings,
                recipes=dict(proposal.recipes),
                display=proposal.typography.display.family,
                background=proposal.background.variant,
                background_hex=proposal.colors.background,
                frame=proposal.components.product_frame.variant,
                logo=proposal.components.logo.variant,
            )
        call = next(e for e in ledger.data["entries"] if e.get("slug") == slug)
        metrics["businesses"][b["anon"]] = {
            **{
                k: call.get(k)
                for k in (
                    "usd",
                    "seconds",
                    "input_tokens",
                    "output_tokens",
                    "stop_reason",
                    "model_served",
                )
            },
            "proposals": rows,
            "traits_that_differ": distinct_pairs(valid),
        }
        sheet(b, rows)
    (out_dir() / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1))
    print(json.dumps(metrics, ensure_ascii=False, indent=1))


def control(base_url: str) -> None:
    """Free re-render AFTER seeing the results (reported apart, never counted in the verdict): the
    same proposals with the profile picture cut to a circle, as the network shows it, and the
    story photo that ``control_story`` names in businesses.json."""
    client = RemotionRenderClient(base_url)
    for b in businesses():
        folder = out_dir() / b["slug"]
        logo = Image.open(folder / "photos" / "logo.jpg").convert("RGB")
        mask = Image.new("L", logo.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, logo.width - 1, logo.height - 1), fill=255)
        logo.putalpha(mask)
        logo.save(folder / "photos" / "logo-circle.png")
        story = b.get("control_story", "story")
        files = {
            "logo": ("logo-circle.png", "image/png"),
            "product_hero": ("product_hero.jpg", "image/jpeg"),
            "story": (f"{story}.jpg", "image/jpeg"),
        }

        def read_asset(
            asset_id: str, folder: Path = folder, files: dict[str, tuple[str, str]] = files
        ) -> tuple[bytes, str]:
            name, mime = files[asset_id]
            return (folder / "photos" / name).read_bytes(), mime

        proposals = _parse((folder / "raw.txt").read_text())
        for path in sorted(folder.glob("p?.system.json")):
            n = int(path.name[1])
            tone = ProposalV1.model_validate(proposals[n - 1]).tone
            document = json.loads(path.read_text())
            document["components"]["logo"]["variant"] = "plain"
            for piece in ("product_hero", "story"):
                content = content_for(b, piece, tone)
                if piece == "story":
                    content["story"]["title"] = b["photos"][story]["title"]
                still = compose_brand_still(
                    client,
                    BrandStillRequest(
                        tenant_id="local",
                        draft_id="sisvis-003-control",
                        style_version_id=f"{b['slug']}-{n}-control",
                        recipe=piece,
                        document=document,
                        content=content,
                    ),
                    read_asset=read_asset,
                )
                (folder / f"control-p{n}-{piece}.png").write_bytes(still.png)
        print(b["slug"], "control rendered")


def sheet(b: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """One contact sheet: a row per proposal, plus the photos the round used."""
    folder, pieces = out_dir() / b["slug"], pieces_of(b)
    try:
        font: Any = ImageFont.truetype("Arial.ttf", 26)  # Pillow's own font lacks «ó»
    except OSError:
        font = ImageFont.load_default(26)
    cell_w, cell_h, head = 440, 784, 50
    names = {
        "product_hero": "Producto",
        "product_alt": "Segunda pieza",
        "story": "Historia",
        "hours": "Horario",
    }
    canvas = Image.new("RGB", (cell_w * (len(pieces) + 1), (cell_h + head) * len(rows)), "white")
    draw = ImageDraw.Draw(canvas)
    for r, row in enumerate(rows):
        top = r * (cell_h + head)
        reasons = row["problems"] or row.get("discarded_at_render") or []
        label = f"{row['n']}. {row['name']}" + (
            f"  DESCARTADA: {reasons[0][:90]}" if reasons else ""
        )
        draw.text((10, top + 10), label, fill="#b00020" if reasons else "black", font=font)
        for c, piece in enumerate(pieces):
            path = folder / f"p{row['n']}-{piece}.png"
            if row["valid"] and path.exists():
                image = Image.open(path).convert("RGB")
                image.thumbnail((cell_w - 12, cell_h - 10))
                canvas.paste(image, (c * cell_w + 6, top + head))
        y = top + head
        photo = pieces[r] if r < len(pieces) and pieces[r] != "hours" else None
        source = photo_path(b["slug"], photo) if photo else folder / "photos" / "logo.jpg"
        image = Image.open(source).convert("RGB")
        image.thumbnail((cell_w - 60, cell_h - 100))
        draw.text(
            (len(pieces) * cell_w + 30, y),
            f"Foto usada: {names[photo]}" if photo else "Logo",
            fill="#555",
            font=font,
        )
        canvas.paste(image, (len(pieces) * cell_w + 30, y + 40))
    canvas.save(out_dir() / f"hoja-{b['slug']}.jpg", quality=88)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=["photos", "quote", "run", "render", "control", "credits"])
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    parser.add_argument("--only", help="slug of one business")
    parser.add_argument("--render-url", default="http://localhost:3393")
    parser.add_argument("--credits", type=int, default=0, help="ScrapeCreators credits to book")
    args = parser.parse_args()
    if args.step == "photos":
        photos()
    elif args.step == "credits":
        ledger = meter()
        cost = args.credits * SC_CREDIT_USD
        ledger.settle(ledger.book("scrapecreators", cost, credits=args.credits), cost)
        print(f"TOTAL US${ledger.spent:.4f} of {CAP_TOTAL}")
    elif args.step == "render":
        render(args.render_url)
    elif args.step == "control":
        control(args.render_url)
    else:
        if args.step == "run" and not args.i_have_spend_authorization:
            raise SystemExit("a paid run needs --i-have-spend-authorization")
        rounds(spend=args.step == "run", only=args.only)


if __name__ == "__main__":
    main()
