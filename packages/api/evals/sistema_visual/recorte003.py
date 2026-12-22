# ruff: noqa: E501
"""RECORTE-003 (spike m-25042530, build story m-25042551): Seedream 5.0 pro product cut-out, pre-build check.

Rules written first: ``docs/recorte-producto-medicion.md``. Three pieces, the first two free:

- ``key_cut(raw, key)``: the stickers' chroma key (``kawaii.chroma_key`` ramp and border-connected
  region, unchanged) plus an edge clean-up that FOLLOWS THE KEY COLOUR. ``kawaii`` despills only
  magenta (``min(R,B) - G``); with any other key the key colour stays on the edge (the green halo of
  RECORTE-002). Here: (1) soft pixels are un-mixed from the key (``F = (C - (1-a)K) / a``) and
  (2) in a 2 px band of opaque pixels next to the edge, the key's dominant channels are pulled down
  to the strongest non-key channel (generalised despill: green -> ``G <= max(R, B)``, magenta ->
  ``min(R, B) <= G``, blue -> ``B <= max(R, G)``).
- ``pick_key(photo)``: the key colour farthest from the product's palette: among green, magenta and
  blue, the one whose 2nd-percentile RGB distance to the photo's central 60 % is largest.
- ``run``: one Seedream 5.0 pro call per photo (prompt ``recorte-foto-v2``, the key chosen per
  photo), the same adapter and data-URL path as the stickers, under the US$2 meter of ``recorte002``.

    PYTHONPATH=packages/api/src:packages/shared/src:packages/creative/src \
      /Users/herwin/dev/Qualify/.venv/bin/python packages/api/evals/sistema_visual/recorte003.py \
      rekey --out <dir> -- <raw.png>...          # free: old vs new edge on existing raws
    ... recorte003.py pick-key -- <photo>...       # free
    ... recorte003.py rekey --shadow ...                          # free: also key painted shadows

``run`` is HISTORY, CLOSED (m-25192168): its meter books US$0 on transport errors and timeouts, so
the command line refuses it and its code was removed (it is in commit ``1ac522e8``). Pay through
``recorte004``.

Measured (RECORTE-003, docs/recorte-producto-medicion.md): green key 10/10, blue 6/12, magenta
3/8; ``pick_key`` (farthest key) is NOT the rule to ship. Ship: green by default, magenta when the
product itself is saturated green, never blue, and always ``shadow=True`` (post-hoc, to confirm).
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recorte002 import PAID_CLOSED  # noqa: E402

KEYS: dict[str, tuple[int, int, int]] = {
    "verde": (0, 255, 0),
    "magenta": (255, 0, 255),
    "azul": (0, 0, 255),
}
KEY_HEX = {"verde": "#00FF00", "magenta": "#FF00FF", "azul": "#0000FF"}
MODEL_ID = "dola-seedream-5-0-pro-260628"
SIZE = "1K"
PROMPT_VERSION = "recorte-foto-v2"
PIPELINE_VERSION = "recorte-key-1"
BAND_PX = 2
INNER_LOW = 20.0
SHADOW_EXCESS = 25.0
SHADOW_SHARE = 0.45


def prompt(key_name: str) -> str:
    return (
        "Product photo isolation. Reproduce the real product from the reference photo EXACTLY as it "
        "is: same objects, same number of items, same shapes and proportions, same colours, same "
        "packaging and labels with the same printed text and logos, same arrangement and the same "
        "viewpoint. Do not redesign, beautify, add or remove anything; do not add any text. Remove "
        "hands, tables, walls and machines; keep a plate, bowl or tray only if the food is served on "
        "it. Show only the product, whole and centred with a wide empty margin, on one flat solid "
        f"pure {'green' if key_name == 'verde' else key_name if key_name != 'azul' else 'blue'} "
        f"background ({KEY_HEX[key_name]}), perfectly uniform, no gradient, no floor, no shadow and "
        "no reflection on the background, no other objects."
    )


def _key_channels(key: tuple[int, int, int]) -> tuple[list[int], list[int]]:
    dom = [i for i, v in enumerate(key) if v >= 128]
    rest = [i for i, v in enumerate(key) if v < 128]
    return dom, rest


def key_cut(raw: bytes, shadow: bool = False) -> tuple[Image.Image, dict[str, Any]]:
    """RGBA trimmed cut-out with a key-following edge clean-up, and stats."""
    from qualify_creative.seasonal.kawaii import KEY_HIGH, KEY_LOW, TRIM_PAD, border_connected

    rgb = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.float32)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(rgb - bg, axis=2)
    soft = np.clip((dist - KEY_LOW) / (KEY_HIGH - KEY_LOW), 0.0, 1.0)
    keyish = np.zeros(dist.shape, dtype=bool)
    if shadow:
        # A shadow Seedream paints in a darker tone of the key (RECORTE-003: P01, P14-P16, P24) is
        # far from the key in RGB distance but has the key's hue: the key's dominant channels exceed
        # the others by a large share of the pixel's brightness. Keyed only where connected to the
        # border, like the flat background. Never for a product that has the key's hue itself.
        dom0, rest0 = _key_channels(tuple(int(v) for v in np.round(bg / 255) * 255))
        if dom0 and rest0:
            excess = rgb[..., dom0].min(axis=2) - rgb[..., rest0].max(axis=2)
            keyish = (excess > SHADOW_EXCESS) & (excess > SHADOW_SHARE * rgb.max(axis=2))
    reach = border_connected((dist < KEY_HIGH) | keyish)
    soft = np.where(keyish & reach, 0.0, soft)
    # Enclosed pockets of key colour (the gap between two bottles) are keyed too, with a tighter
    # ramp: the key is chosen per photo to be far from the product's palette (pick_key), so a pixel
    # that close to it is background, not product. kawaii keeps them (rosy cheeks on magenta).
    inner = np.clip((dist - INNER_LOW) / (KEY_LOW - INNER_LOW), 0.0, 1.0)
    alpha = np.where(reach, soft, inner)
    out = rgb.copy()
    # 1) un-mix soft pixels from the measured key colour
    s = (alpha > 0) & (alpha < 1)
    a = alpha[s][:, None]
    out[s] = np.clip((rgb[s] - (1 - a) * bg) / np.maximum(a, 0.05), 0, 255)
    # 2) generalised despill on soft pixels and a band of opaque pixels touching them
    near = alpha < 1
    band = np.zeros_like(near)
    for dy in range(-BAND_PX, BAND_PX + 1):
        for dx in range(-BAND_PX, BAND_PX + 1):
            band |= np.roll(np.roll(near, dy, 0), dx, 1)
    zone = band & (alpha > 0)
    dom, rest = _key_channels(tuple(int(v) for v in np.round(bg / 255) * 255))
    if dom and rest:
        cap = out[..., rest].max(axis=2)
        for c in dom:
            ch = out[..., c]
            ch[zone] = np.minimum(ch[zone], cap[zone])
    rgba = np.dstack([out, alpha * 255]).round().clip(0, 255).astype(np.uint8)
    ys, xs = np.nonzero(rgba[..., 3] > 5)
    t, b = max(int(ys.min()) - TRIM_PAD, 0), min(int(ys.max()) + TRIM_PAD + 1, rgba.shape[0])
    left, r = max(int(xs.min()) - TRIM_PAD, 0), min(int(xs.max()) + TRIM_PAD + 1, rgba.shape[1])
    img = Image.fromarray(np.ascontiguousarray(rgba[t:b, left:r]), mode="RGBA")
    return img, {
        "background": [int(v) for v in bg],
        "coverage": round(float((alpha > 0.5).mean()), 4),
    }


def halo(img: Image.Image) -> float:
    """Share of edge pixels (soft + 2 px opaque band) where the key's dominant channels exceed the
    strongest other channel by > 20: the visible halo. Key taken as green unless magenta/blue fits."""
    a = np.asarray(img.convert("RGBA")).astype(np.int32)
    al = a[..., 3]
    near = al < 255
    band = np.zeros_like(near)
    for dy in range(-BAND_PX, BAND_PX + 1):
        for dx in range(-BAND_PX, BAND_PX + 1):
            band |= np.roll(np.roll(near, dy, 0), dx, 1)
    zone = band & (al > 25)
    rgb = a[..., :3][zone]
    exc = {
        "verde": rgb[:, 1] - np.maximum(rgb[:, 0], rgb[:, 2]),
        "magenta": np.minimum(rgb[:, 0], rgb[:, 2]) - rgb[:, 1],
        "azul": rgb[:, 2] - np.maximum(rgb[:, 0], rgb[:, 1]),
    }
    return {k: round(float((v > 20).mean()), 4) for k, v in exc.items()}


def pick_key(photo: Path) -> tuple[str, dict[str, float]]:
    im = Image.open(photo).convert("RGB")
    im.thumbnail((256, 256))
    px = np.asarray(im, dtype=np.float32)
    h, w = px.shape[:2]
    core = px[int(h * 0.2) : int(h * 0.8), int(w * 0.2) : int(w * 0.8)].reshape(-1, 3)
    score = {
        k: float(np.percentile(np.linalg.norm(core - np.array(v), axis=1), 2))
        for k, v in KEYS.items()
    }
    return max(score, key=score.get), {k: round(v, 1) for k, v in score.items()}


def cmd_rekey(a: argparse.Namespace) -> None:
    from qualify_creative.seasonal.kawaii import cut_out

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for p in a.paths:
        raw = Path(p).read_bytes()
        old = Image.open(io.BytesIO(cut_out(raw).data))
        new, st = key_cut(raw, shadow=a.shadow)
        stem = Path(p).name.replace(".raw.png", "")
        old.save(out / f"{stem}.antes.png")
        new.save(out / f"{stem}.despues.png")
        print(json.dumps({"photo": stem, "halo_antes": halo(old), "halo_despues": halo(new), **st}))


def cmd_pick(a: argparse.Namespace) -> None:
    for p in a.paths:
        k, s = pick_key(Path(p))
        print(json.dumps({"photo": Path(p).stem, "key": k, "p2_distance": s}))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["rekey", "pick-key", "run"])
    ap.add_argument("--out", default=".")
    ap.add_argument("--shadow", action="store_true", help="rekey: also key shadows in the key hue")
    ap.add_argument("paths", nargs="*")
    a, extra = ap.parse_known_args(argv)
    if a.cmd == "run":
        print(PAID_CLOSED, file=sys.stderr)
        return 2
    if extra or not a.paths:
        ap.error(f"unrecognized arguments: {extra}" if extra else "paths are required")
    {"rekey": cmd_rekey, "pick-key": cmd_pick}[a.cmd](a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
