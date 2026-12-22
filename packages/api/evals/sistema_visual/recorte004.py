"""RECORTE-004 (m-25192168): the key-colour rule and the shadow removal on UNSEEN photos.

Rules, thresholds and pass bar were committed before generating:
``docs/modelos-generativos/pruebas.md`` § RECORTE-004. The cut-out itself is RECORTE-003's
``key_cut(shadow=True)``, unchanged; this file adds what m-25042551 has to decide on its own:

- ``rule_key(photo)``: green by default, magenta when more than 2 % of the photo's centre is
  dominant green, never blue. «Dominant green» is exactly the pixel test of the shadow removal
  (``SHADOW_EXCESS`` / ``SHADOW_SHARE``): the pixels a green key could eat.
- ``residue(...)``: the retry trigger. ``halo`` of the key in use is 0 by construction (``key_cut``
  clamps the key's channels in the same band ``halo`` reads), so it can never fire; ``residue``
  reads the whole cut-out and discounts the key hue the photo itself has.
- One retry with the other key when a trigger fires. Nothing else is retried.

Every POST (the adapter's own retries included) books US$0.045 on disk BEFORE it is sent and is
refused past US$1.00; failed attempts are never refunded.

    PYTHONPATH=packages/api/src:packages/shared/src:packages/creative/src \
      /Users/herwin/dev/Qualify/.venv/bin/python packages/api/evals/sistema_visual/recorte004.py \
      keys --out <dir>                                   # free
    ... recorte004.py run --i-have-spend-authorization --env <.env> --out <dir>
    ... recorte004.py control --i-have-spend-authorization --env <.env> --out <dir> \
          --key magenta -- <id>...

``run`` and ``control`` are paid: without the flag they refuse before reading ``--env``.
Photos are read from ``<dir>/photos/*.jpg``.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recorte002 import load_env  # noqa: E402
from recorte003 import (  # noqa: E402
    KEYS,
    MODEL_ID,
    PROMPT_VERSION,
    SHADOW_EXCESS,
    SHADOW_SHARE,
    SIZE,
    _key_channels,
    halo,
    key_cut,
    prompt,
)

CAP_USD = Decimal("1.00")
PRICING_VERSION = "v10"
PIPELINE_VERSION = "recorte-key-1+sombra"
GREEN_CENTRE_SHARE = 0.02
HALO_MAX = 0.02
RESIDUE_MAX = 0.01
RESIDUE_EXCESS = 25.0
RESIDUE_SHARE = 0.20
OTHER_KEY = {"verde": "magenta", "magenta": "verde"}


class CapExceeded(RuntimeError):
    """The next POST could take the run over its cap: it was not sent."""


class Ledger:
    """Append-only spend ledger on disk; the worst case is booked before the POST leaves."""

    def __init__(self, path: Path, unit: Decimal) -> None:
        self.path, self.unit = path, unit
        self.rows: list[dict[str, Any]] = json.loads(path.read_text()) if path.exists() else []

    def spent(self) -> Decimal:
        return sum((Decimal(r["usd"]) for r in self.rows), Decimal(0))

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.rows, indent=1))

    def book(self, label: str) -> dict[str, Any]:
        if self.spent() + self.unit > CAP_USD:
            raise CapExceeded(f"{label}: {self.spent()} + {self.unit} > {CAP_USD}")
        row = {
            "label": label,
            "usd": str(self.unit),
            "status": "sent",
            "at": time.strftime("%FT%T"),
        }
        self.rows.append(row)
        self._save()
        return row

    def close(self, row: dict[str, Any], status: str) -> None:
        row["status"] = status
        self._save()


class CappedTransport(httpx.BaseTransport):
    """Books every outgoing POST in the ledger, so the adapter's own retries count too."""

    def __init__(self, ledger: Ledger, label: str) -> None:
        self._inner, self._ledger, self._label = httpx.HTTPTransport(), ledger, label

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return self._inner.handle_request(request)
        row = self._ledger.book(self._label)
        try:
            response = self._inner.handle_request(request)
            response.read()
        except Exception as exc:
            self._ledger.close(row, type(exc).__name__)
            raise
        self._ledger.close(row, str(response.status_code))
        return response


def _hue_mask(rgb: np.ndarray, key: str, excess: float, share: float) -> np.ndarray:
    dom, rest = _key_channels(KEYS[key])
    over = rgb[..., dom].min(axis=-1) - rgb[..., rest].max(axis=-1)
    return (over > excess) & (over > share * rgb.max(axis=-1))


def centre(photo: Image.Image) -> np.ndarray:
    im = photo.convert("RGB")
    im.thumbnail((256, 256))
    px = np.asarray(im, dtype=np.float32)
    h, w = px.shape[:2]
    return px[int(h * 0.2) : int(h * 0.8), int(w * 0.2) : int(w * 0.8)]


def rule_key(photo: Image.Image) -> tuple[str, float]:
    share = float(_hue_mask(centre(photo), "verde", SHADOW_EXCESS, SHADOW_SHARE).mean())
    return ("magenta" if share > GREEN_CENTRE_SHARE else "verde"), round(share, 4)


def residue(cut: Image.Image, photo: Image.Image, key: str) -> float:
    """Share of the cut-out's opaque pixels in the key's hue, minus the photo's own share."""
    px = np.asarray(cut.convert("RGBA"), dtype=np.float32)
    opaque = px[..., 3] > 128
    left = _hue_mask(px[..., :3], key, RESIDUE_EXCESS, RESIDUE_SHARE) & opaque
    own = _hue_mask(centre(photo), key, RESIDUE_EXCESS, RESIDUE_SHARE).mean()
    return round(float(left.sum() / max(opaque.sum(), 1) - own), 4)


def measure(raw: bytes, photo: Image.Image, key: str) -> tuple[Image.Image, dict[str, Any]]:
    plain, before = key_cut(raw)
    cut, after = key_cut(raw, shadow=True)
    row = {
        "halo_clave": halo(cut)[key],
        "residuo": residue(cut, photo, key),
        "residuo_sin_sombra": residue(plain, photo, key),
        "sombra_quitada": round(before["coverage"] - after["coverage"], 4),
        **after,
    }
    row["salta"] = row["halo_clave"] > HALO_MAX or row["residuo"] > RESIDUE_MAX
    return cut, row


def _box(plane: np.ndarray) -> np.ndarray:
    pad = np.pad(plane, 1, mode="edge")
    h, w = plane.shape
    return sum(pad[y : y + h, x : x + w] for y in range(3) for x in range(3)) / 9


def soften_edge(cut: Image.Image) -> Image.Image:
    """POST HOC proposal for m-25042551, seen on these same photos: not part of the measured rule.

    ``key_cut(shadow=True)`` zeroes the alpha of shadow pixels outright, which leaves a serrated
    edge. This feathers one pixel inwards and takes the edge colour from its solid neighbours.
    """
    px = np.asarray(cut.convert("RGBA"), dtype=np.float32)
    alpha = px[..., 3] / 255
    solid = _box((alpha > 0.99).astype(np.float32)) > 0.999
    feathered = np.where(alpha > 0, np.minimum(alpha, np.clip((_box(alpha) - 0.33) / 0.5, 0, 1)), 0)
    colour, weight = px[..., :3] * solid[..., None], solid.astype(np.float32)
    for _ in range(3):
        colour = np.dstack([_box(colour[..., c]) for c in range(3)])
        weight = _box(weight)
    edge = ~solid & (alpha > 0) & (weight > 0.02)
    rgb = np.where(edge[..., None], colour / np.maximum(weight, 1e-6)[..., None], px[..., :3])
    out = np.dstack([rgb, feathered * 255]).round().clip(0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def proposed_trigger(cut: Image.Image, background: list[int], key: str) -> bool:
    """POST HOC proposal for m-25042551: the key shows in the cut-out (over 1 % of its opaque
    pixels pass the shadow test) or Seedream did not paint the key at all."""
    px = np.asarray(cut.convert("RGBA"), dtype=np.float32)
    opaque = px[..., 3] > 128
    left = _hue_mask(px[..., :3], key, SHADOW_EXCESS, SHADOW_SHARE) & opaque
    far = float(np.linalg.norm(np.array(background) - np.array(KEYS[key]))) > 120
    return far or float(left.sum() / max(opaque.sum(), 1)) > 0.01


def generate(photo: Path, key: str, out: Path, tag: str, env: dict[str, str]) -> dict[str, Any]:
    from qualify_creative.adapters.byteplus_ark import BASE_URL, SeedreamImageAdapter
    from qualify_creative.enums import GenerationTask
    from qualify_creative.pricing import JsonPricingTable, seedream_image_cost
    from qualify_creative.providers import GenerationRequest, RenderedPrompt
    from qualify_creative.seasonal.ai import first_frame_data_url

    from qualify_api.evals.byteplus_eval_guard import resolve_eval_key

    raw_path = out / "raw" / f"{photo.stem}.{tag}.{key}.png"
    image = Image.open(photo).convert("RGB")
    seconds = None
    if not raw_path.exists():
        unit = seedream_image_cost(
            JsonPricingTable(PRICING_VERSION), model_id=MODEL_ID, size=SIZE, references=1
        )
        adapter = SeedreamImageAdapter(
            model=MODEL_ID,
            base_url=env.get("QUALIFY_BYTEPLUS_ARK_BASE_URL") or BASE_URL,
            transport=CappedTransport(
                Ledger(out / "spend.json", unit), f"{photo.stem}.{tag}.{key}"
            ),
        )
        text = prompt(key)
        started = time.perf_counter()
        result = adapter.generate(
            GenerationRequest(
                task=GenerationTask.PRODUCT_IMAGE,
                rendered_prompt=RenderedPrompt(
                    stable_prefix="", volatile_suffix=text, prefix_fingerprint=""
                ),
                params={
                    "prompt": text,
                    "model": MODEL_ID,
                    "size": SIZE,
                    "images": [first_frame_data_url(image)],
                },
            ),
            api_key=resolve_eval_key(env).value,
        )
        seconds = round(time.perf_counter() - started, 1)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        Image.open(io.BytesIO(result.payload["images"][0])).convert("RGB").save(raw_path)
    cut, row = measure(raw_path.read_bytes(), image, key)
    (out / "cut").mkdir(exist_ok=True)
    cut.save(out / "cut" / f"{photo.stem}.{tag}.{key}.png")
    return {
        "clave": key,
        "segundos": seconds,
        **row,
        "model": MODEL_ID,
        "prompt_version": PROMPT_VERSION,
        "pipeline_version": PIPELINE_VERSION,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["keys", "run", "control"])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--env")
    ap.add_argument("--key", choices=list(OTHER_KEY))
    ap.add_argument("--i-have-spend-authorization", action="store_true")
    ap.add_argument("ids", nargs="*")
    a = ap.parse_args(argv)
    if a.cmd != "keys" and not a.i_have_spend_authorization:
        print(
            "Una corrida pagada necesita --i-have-spend-authorization: el fundador autoriza "
            "cada gasto.",
            file=sys.stderr,
        )
        return 2
    photos = sorted((a.out / "photos").glob("*.jpg"))
    if a.ids:
        photos = [p for p in photos if p.stem in a.ids]
    if a.cmd == "keys":
        for p in photos:
            print(p.stem, *rule_key(Image.open(p)))
        return 0
    env = load_env(a.env)
    results = a.out / "results.json"
    rows: dict[str, Any] = json.loads(results.read_text()) if results.exists() else {}
    for p in photos:
        key, share = rule_key(Image.open(p))
        row = rows.setdefault(p.stem, {"verde_en_el_centro": share, "clave_regla": key})
        try:
            if a.cmd == "control":
                row["control"] = generate(p, a.key, a.out, "control", env)
            else:
                row["primero"] = generate(p, key, a.out, "primero", env)
                if row["primero"]["salta"]:
                    row["segundo"] = generate(p, OTHER_KEY[key], a.out, "segundo", env)
        except CapExceeded as exc:
            print(f"STOP: {exc}")
            break
        except Exception as exc:  # noqa: BLE001 - recorded; the attempt is already booked
            row["error"] = type(exc).__name__
            print(f"FAIL {p.stem}: {type(exc).__name__}: {str(exc)[:200]}")
        finally:
            results.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        print(p.stem, json.dumps({k: v for k, v in row.items()}, ensure_ascii=False)[:900])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
