"""The cutout of a REAL product photo (ADR 52 §2.8, m-25042551): the pure parts — no
network, no database. Measured in RECORTE-002/003 (spike m-25042530) and, on photos nobody
had seen, in RECORTE-004 (m-25192168), whose findings are `recorte-key-3`.

Two ways, in this order:

- **By key colour** (`seedream_key`): Seedream 5.0 pro repeats the product alone on a flat
  key colour (prompt `recorte-foto-v2`, 1K, US$0.045) and `cut` removes that colour in
  numpy, the stickers' path (`seasonal.kawaii`: Pillow only decodes and encodes). What this
  adds to the stickers' key:

  - **the key is chosen** (`choose_key`): green; magenta when more than 2 % of the centre of
    the photo is saturated green (a green bottle would be eaten); never blue (6 of 12 failed);
  - **painted shadows** in a darker tone of the key go too, where they touch the border;
  - **the edge follows the key colour**: soft pixels are un-mixed from it, and in a 2 px band
    its tint is taken off (`kawaii` corrects magenta only, and only on soft pixels);
  - **the edge is feathered and loose specks go** (`_softened`, `_without_specks`): taking a
    painted shadow out leaves a serrated edge;
  - **the result is judged** (`judge_cut`): refused when Seedream did not paint the key, or
    when over `KEY_LEFT_MAX` of the visible product still has the key's tone. Then ONE more
    try with the other key, unless that key would eat the product or the key shows THROUGH it
    (clear glass): those go to the outline.

- **By outline** (`claude_outline`, the second way): Claude writes one closed polygon per
  object and the real photo is masked by them. Remotion draws the piece from the photo and
  the polygons (`product.outline` of `brand_still`); `outline_cut` makes the image the owner
  looks at before approving.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from qualify_creative.pricing import SEEDREAM_PRO_MODEL, JsonPricingTable, seedream_image_cost
from qualify_creative.providers import PricingTable
from qualify_creative.seasonal.ai import first_frame_data_url
from qualify_creative.seasonal.kawaii import (
    KEY_HIGH,
    KEY_LOW,
    MAX_COVERAGE,
    MAX_IMAGE_BYTES,
    MIN_COVERAGE,
    TRIM_PAD,
    border_connected,
    lossless_webp,
)

#: The bare model id: the founder confirmed (2026-11-12) that it does not cede data. Never a
#: preset endpoint, and no other Seedream: lite changed the letters of a label (RECORTE-002).
CUTOUT_MODEL = SEEDREAM_PRO_MODEL
CUTOUT_SIZE = "1K"
CUTOUT_PRICING_VERSION = "v11"
CUTOUT_UNIT = "per_product_cutout"
#: Provenance of the request; bump with the prompt or the parameters.
CUTOUT_PROMPT_VERSION = "recorte-foto-v2"
#: Provenance of what is done with the vendor's image AND of the rule that judges it; bump
#: with either. `recorte-key-1+sombra` is the one RECORTE-004 did not confirm; 3 is what it
#: asked for: feathered edge, no specks, a new trigger, no magenta over purple. Not measured
#: on unseen photos yet.
CUTOUT_PIPELINE_VERSION = "recorte-key-3"

KEY_GREEN = "green"
KEY_MAGENTA = "magenta"
KEYS: dict[str, tuple[int, int, int]] = {KEY_GREEN: (0, 255, 0), KEY_MAGENTA: (255, 0, 255)}

#: A pixel has the key's TONE when the key's channels exceed the others by this much and by
#: this share of its brightness: the painted shadow (dark key) and a saturated green product.
#: One test for both, so the key that would eat the product is exactly the key not chosen.
TONE_EXCESS = 25.0
TONE_SHARE = 0.45
#: Share of the photo's centre in saturated green that rules green out. RECORTE-003: the
#: photos with a green bottle measure 6.7 %, the other 27 at most 0.3 %.
GREEN_CENTRE_MAX = 0.02
#: The centre: the middle 60 % of each side, read at 256 px.
CENTRE_MARGIN = 0.2
CENTRE_SIDE = 256
#: Enclosed pockets of key (the gap between two bottles): a tighter ramp than the border's.
INNER_LOW = 20.0
#: The edge correction reaches this many px into the product.
BAND_PX = 2
#: A pixel of that band whose tint was over this takes its neighbours' colour instead.
TINT_MIN = 12.0

#: Loose pieces of the cut smaller than this share of the largest one are specks.
SPECK_MAX = 0.002

#: The trigger (RECORTE-004 `proposed_trigger`): share of the product's visible pixels that
#: still have the key's tone, and how far the painted background may be from the key. The
#: earlier trigger, `halo` in the edge band, read 0 in 57 of 58 cuts, failures included.
KEY_LEFT_MAX = 0.01
BACKGROUND_FAR = 120.0
#: From this share on the key is seen through the product (clear glass): no key colour helps.
KEY_THROUGH = 0.10
#: Share of the photo's centre in purple or magenta over which magenta is not tried: it ate
#: the purple labels of RECORTE-004 (13 % and 11 %).
PURPLE_CENTRE_MAX = 0.10
#: A label's purple is less saturated than a painted key: a looser tone than `TONE_SHARE`.
PURPLE_SHARE = 0.20

#: The outline: the photo's largest side for Claude, and what an answer may hold.
OUTLINE_MAX_SIDE = 1568
OUTLINE_PREVIEW_SIDE = 1280
OUTLINE_MIN_AREA = 0.002
OUTLINE_MAX_POLYGONS = 40
OUTLINE_MAX_POINTS = 400

#: Failure codes (`product_media_cutouts.fail_reason`).
UNREADABLE_IMAGE = "unreadable_image"
NO_PRODUCT = "no_product"
BACKGROUND_NOT_KEY = "background_not_key"
KEY_LEFT = "key_left"
#: The product has the tone of both keys: no paid call, straight to the outline.
NO_KEY = "no_key"
BAD_OUTLINE = "bad_outline"


class CutoutError(Exception):
    """The image cannot be cut; `code` is one of the constants above."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass(frozen=True)
class ProductCut:
    """The product alone, trimmed: a lossless WebP with alpha."""

    data: bytes
    width: int
    height: int
    #: Share of the source image the product covers.
    coverage: float
    #: Where the product was in the source image: left, top, right, bottom, 0 to 1.
    bbox: tuple[float, float, float, float]
    #: Share of the visible product that still has the key's tone (None: cut by outline).
    key_left: float | None = None
    background: tuple[int, int, int] | None = None


# --- request and price ------------------------------------------------------------------


def decode_photo(data: bytes) -> Image.Image:
    """The photo upright (its EXIF turn applied, as a browser and Remotion show it), RGB."""
    if len(data) > MAX_IMAGE_BYTES:
        raise CutoutError(UNREADABLE_IMAGE, f"{len(data)} bytes")
    try:
        with Image.open(io.BytesIO(data)) as image:
            return ImageOps.exif_transpose(image).convert("RGB")
    except Exception as exc:  # noqa: BLE001 — anything Pillow cannot read
        raise CutoutError(UNREADABLE_IMAGE, type(exc).__name__) from exc


def _channels(key: str) -> tuple[list[int], list[int]]:
    """The key's own channels, and the others."""
    values = KEYS[key]
    return [i for i, v in enumerate(values) if v], [i for i, v in enumerate(values) if not v]


def _excess(rgb: np.ndarray, key: str) -> np.ndarray:
    """How much of the key's tint each pixel has: its weakest own channel over the strongest
    other one. A red product has none of magenta's, although red is one of its channels."""
    own, other = _channels(key)
    return rgb[..., own].min(axis=-1) - rgb[..., other].max(axis=-1)


def _tone(rgb: np.ndarray, key: str, share: float = TONE_SHARE) -> np.ndarray:
    """Which pixels (…×3 float) have the key's tone, at any brightness."""
    excess = _excess(rgb, key)
    return (excess > TONE_EXCESS) & (excess > share * rgb.max(axis=-1))


def _centre(photo: Image.Image) -> np.ndarray:
    small = photo.convert("RGB")
    small.thumbnail((CENTRE_SIDE, CENTRE_SIDE))
    pixels = np.asarray(small, dtype=np.float32)
    h, w = pixels.shape[:2]
    top, left = int(h * CENTRE_MARGIN), int(w * CENTRE_MARGIN)
    return pixels[top : max(h - top, top + 1), left : max(w - left, left + 1)]


def key_allowed(photo: Image.Image, key: str) -> bool:
    """Whether the product in the middle of the photo survives that key: not saturated green
    under green, not purple under magenta."""
    centre = _centre(photo)
    if key == KEY_GREEN:
        return float(_tone(centre, KEY_GREEN).mean()) <= GREEN_CENTRE_MAX
    return float(_tone(centre, KEY_MAGENTA, PURPLE_SHARE).mean()) <= PURPLE_CENTRE_MAX


def choose_key(photo: Image.Image) -> str | None:
    """Green; magenta when the product itself is saturated green; None when it is purple too
    (`NO_KEY`: the outline). Never blue."""
    return next((key for key in (KEY_GREEN, KEY_MAGENTA) if key_allowed(photo, key)), None)


def other_key(key: str) -> str:
    return KEY_MAGENTA if key == KEY_GREEN else KEY_GREEN


def cutout_prompt(key: str) -> str:
    """`recorte-foto-v2`, verbatim from RECORTE-003."""
    hexa = "#{:02X}{:02X}{:02X}".format(*KEYS[key])
    return (
        "Product photo isolation. Reproduce the real product from the reference photo EXACTLY "
        "as it is: same objects, same number of items, same shapes and proportions, same "
        "colours, same packaging and labels with the same printed text and logos, same "
        "arrangement and the same viewpoint. Do not redesign, beautify, add or remove anything;"
        " do not add any text. Remove hands, tables, walls and machines; keep a plate, bowl or "
        "tray only if the food is served on it. Show only the product, whole and centred with a"
        f" wide empty margin, on one flat solid pure {key} background ({hexa}), perfectly "
        "uniform, no gradient, no floor, no shadow and no reflection on the background, no "
        "other objects."
    )


def cutout_params(photo: Image.Image, key: str) -> dict[str, object]:
    """`SeedreamImageAdapter` params: the photo travels as a JPEG data URL, never a link."""
    return {
        "prompt": cutout_prompt(key),
        "model": CUTOUT_MODEL,
        "size": CUTOUT_SIZE,
        "images": [first_frame_data_url(photo)],
    }


def pricing_table(version: str = CUTOUT_PRICING_VERSION) -> PricingTable:
    return JsonPricingTable(version)


def cutout_quote_usd(pricing: PricingTable | None = None) -> Decimal:
    """What ONE attempt is quoted at: the second one is quoted again, on its own row."""
    return (pricing or pricing_table()).unit_price(model_id=CUTOUT_MODEL, unit=CUTOUT_UNIT)


def cutout_real_cost_usd(pieces: int, pricing: PricingTable | None = None) -> Decimal:
    """What one call billed, from its usage: images at 1K with one free input photo."""
    return seedream_image_cost(
        pricing or pricing_table(),
        model_id=CUTOUT_MODEL,
        size=CUTOUT_SIZE,
        references=1,
        pieces=max(pieces, 0),
    )


# --- the key ----------------------------------------------------------------------------


def _grown(mask: np.ndarray, px: int) -> np.ndarray:
    """`mask` grown `px` pixels to every side (never around the image's edge)."""
    out = mask
    for axis in (0, 1):
        reach = out.copy()
        for step in range(1, px + 1):
            ahead = [slice(None)] * 2
            behind = [slice(None)] * 2
            ahead[axis], behind[axis] = slice(step, None), slice(None, -step)
            reach[tuple(ahead)] |= out[tuple(behind)]
            reach[tuple(behind)] |= out[tuple(ahead)]
        out = reach
    return out


def _box(plane: np.ndarray) -> np.ndarray:
    """The 3×3 mean."""
    padded = np.pad(plane, 1, mode="edge")
    h, w = plane.shape
    parts = [padded[y : y + h, x : x + w] for y in range(3) for x in range(3)]
    return np.sum(parts, axis=0) / 9


def _softened(
    rgb: np.ndarray, alpha: np.ndarray, tinted: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """One pixel of the edge feathered inwards, its colour and that of the `tinted` pixels
    under it taken from the clean solid ones beside them (RECORTE-004 `soften_edge`, which
    left a pink rim where magenta had tinted deeper). It never adds a visible pixel."""
    solid = (_box((alpha > 0.99).astype(np.float32)) > 0.999) & ~_grown(tinted, 1)
    feathered = np.minimum(alpha, np.clip((_box(alpha) - 0.33) / 0.5, 0, 1))
    colour, weight = rgb * solid[..., None], solid.astype(np.float32)
    for _ in range(BAND_PX + 3):
        colour = np.dstack([_box(colour[..., c]) for c in range(3)])
        weight = _box(weight)
    edge = ~solid & (alpha > 0) & (weight > 0.02)
    near = colour / np.maximum(weight, 1e-6)[..., None]
    return np.where(edge[..., None], near, rgb), feathered


def _without_specks(alpha: np.ndarray) -> np.ndarray:
    """The alpha without its loose pieces under `SPECK_MAX` of the largest one."""
    visible = alpha > 0
    h, w = visible.shape
    flat = np.zeros((h, w + 2), dtype=np.int8)
    flat[:, 1:-1] = visible
    step = np.diff(flat, axis=1)
    rows, starts = np.nonzero(step == 1)
    _, ends = np.nonzero(step == -1)
    if len(rows) < 2:
        return alpha
    parent = list(range(len(rows)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = np.searchsorted(rows, np.arange(h + 1)).tolist()
    left, right = starts.tolist(), ends.tolist()
    for y in range(1, h):  # runs of one row that touch runs of the row above are one piece
        i, j = first[y - 1], first[y]
        while i < first[y] and j < first[y + 1]:
            if left[i] < right[j] and left[j] < right[i]:
                parent[root(j)] = root(i)
            if right[i] < right[j]:
                i += 1
            else:
                j += 1
    roots = np.array([root(i) for i in range(len(rows))])
    sizes = np.bincount(roots, weights=ends - starts, minlength=len(rows))
    out = alpha.copy()
    for run in np.nonzero(sizes[roots] < SPECK_MAX * sizes.max())[0]:
        out[rows[run], starts[run] : ends[run]] = 0
    return out


def _trimmed(rgba: np.ndarray) -> tuple[Image.Image, tuple[float, float, float, float]]:
    h, w = rgba.shape[:2]
    ys, xs = np.nonzero(rgba[..., 3] > 5)
    top, bottom = max(int(ys.min()) - TRIM_PAD, 0), min(int(ys.max()) + TRIM_PAD + 1, h)
    left, right = max(int(xs.min()) - TRIM_PAD, 0), min(int(xs.max()) + TRIM_PAD + 1, w)
    image = Image.fromarray(np.ascontiguousarray(rgba[top:bottom, left:right]), mode="RGBA")
    return image, (
        round(left / w, 4),
        round(top / h, 4),
        round(right / w, 4),
        round(bottom / h, 4),
    )


def _checked_coverage(alpha: np.ndarray) -> float:
    coverage = float((alpha > 0.5).mean())
    if not MIN_COVERAGE <= coverage <= MAX_COVERAGE:
        raise CutoutError(NO_PRODUCT, f"coverage {coverage:.3f}")
    return round(coverage, 4)


def cut(data: bytes, key: str) -> ProductCut:
    """The vendor's image → the product alone (see the module docstring). Raises `CutoutError`
    when there is nothing to show; whether what it returns may be shown is `judge_cut`."""
    rgb = np.asarray(decode_photo(data), dtype=np.float32)
    if min(rgb.shape[:2]) < 8:
        raise CutoutError(UNREADABLE_IMAGE, f"shape {rgb.shape}")
    background = np.median(np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]), axis=0)
    far = float(np.linalg.norm(background - np.array(KEYS[key]))) > BACKGROUND_FAR
    if far or not bool(_tone(background[None], key)[0]):
        raise CutoutError(BACKGROUND_NOT_KEY, str([int(v) for v in background]))
    distance = np.linalg.norm(rgb - background, axis=2)
    tone = _tone(rgb, key)
    outside = border_connected((distance < KEY_HIGH) | tone)
    soft = np.clip((distance - KEY_LOW) / (KEY_HIGH - KEY_LOW), 0.0, 1.0)
    pocket = np.clip((distance - INNER_LOW) / (KEY_LOW - INNER_LOW), 0.0, 1.0)
    alpha = _without_specks(np.where(outside, np.where(tone, 0.0, soft), pocket))
    coverage = _checked_coverage(alpha)

    out = rgb.copy()
    edge = (alpha > 0) & (alpha < 1)
    share = alpha[edge][:, None]
    out[edge] = np.clip((rgb[edge] - (1 - share) * background) / np.maximum(share, 0.05), 0, 255)
    near = _grown(alpha < 1, BAND_PX) & (alpha > 0)
    own, _ = _channels(key)
    tint = np.where(near, np.maximum(_excess(out, key), 0), 0)
    out[..., own] -= tint[..., None]
    out, alpha = _softened(out, alpha, tint > TINT_MIN)
    seen = alpha > 0.5
    key_left = float((_tone(out, key) & seen).sum() / max(int(seen.sum()), 1))
    rgba = np.dstack([out, alpha * 255]).round().clip(0, 255).astype(np.uint8)
    image, bbox = _trimmed(rgba)
    return ProductCut(
        data=lossless_webp(image),
        width=image.width,
        height=image.height,
        coverage=coverage,
        bbox=bbox,
        key_left=round(key_left, 4),
        background=(int(background[0]), int(background[1]), int(background[2])),
    )


# --- the rule ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CutVerdict:
    """What `CUTOUT_PIPELINE_VERSION` says of one image of Seedream."""

    key: str
    #: None when nothing could be cut out of it.
    cut: ProductCut | None
    #: None: it may be shown to the owner. Else a failure code.
    problem: str | None = None
    #: The key worth ONE more try; None: go to the outline.
    retry_key: str | None = None


def judge_cut(photo: Image.Image | bytes, vendor_image: bytes, key: str) -> CutVerdict:
    """The WHOLE rule on a pair (the owner's photo, what Seedream answered for `key`): cut,
    edge, specks, trigger and what to do next. The worker calls this and nothing else, so an
    evaluation that replays stored pairs measures exactly what production does. Offline."""
    upright = decode_photo(photo) if isinstance(photo, bytes) else photo
    result: ProductCut | None = None
    problem: str | None = None
    try:
        result = cut(vendor_image, key)
    except CutoutError as exc:
        problem = exc.code
    left = (result.key_left or 0.0) if result is not None else 0.0
    if left > KEY_LEFT_MAX:
        problem = KEY_LEFT
    other = other_key(key)
    # Back to green is always tried: over `GREEN_CENTRE_MAX` it can still be the better one
    # (N06). Magenta over purple never is.
    worth_it = left <= KEY_THROUGH and (other == KEY_GREEN or key_allowed(upright, other))
    return CutVerdict(key, result, problem, other if problem and worth_it else None)


def best_attempt(key_left: Sequence[float | None]) -> int | None:
    """Which refused attempt to keep in case the outline gives nothing either: the one that
    kept less of its key, the first on a tie, never simply the last (RECORTE-004: the second
    try spoiled a good cut). None: nothing was cut, or the key shows through all of them."""
    usable = [(left, i) for i, left in enumerate(key_left) if left is not None]
    if not usable or min(usable)[0] > KEY_THROUGH:
        return None
    return min(usable)[1]


# --- the outline ------------------------------------------------------------------------

Outline = tuple[tuple[tuple[float, float], ...], ...]


def outline_photo_jpeg(photo: Image.Image) -> bytes:
    """What Claude looks at: the upright photo at its largest useful side."""
    small = photo.convert("RGB")
    small.thumbnail((OUTLINE_MAX_SIDE, OUTLINE_MAX_SIDE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _area(points: Sequence[tuple[float, float]]) -> float:
    pairs = zip(points, [*points[1:], points[0]], strict=True)
    return 0.5 * abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairs))


def validate_outline(answer: Any) -> Outline:
    """The usable polygons of a model's answer: coordinates clamped to the photo, at least 3
    points and `OUTLINE_MIN_AREA`. None left, or numbers that are not numbers: refused."""
    outline: list[tuple[tuple[float, float], ...]] = []
    try:
        for polygon in answer["polygons"][:OUTLINE_MAX_POLYGONS]:
            points = tuple(
                (
                    round(min(max(float(point["x"]), 0.0), 1.0), 5),
                    round(min(max(float(point["y"]), 0.0), 1.0), 5),
                )
                for point in polygon["points"][:OUTLINE_MAX_POINTS]
            )
            if any(value != value for point in points for value in point):
                raise ValueError("not a number")
            if len(points) >= 3 and _area(points) >= OUTLINE_MIN_AREA:
                outline.append(points)
    except (KeyError, TypeError, ValueError) as exc:
        raise CutoutError(BAD_OUTLINE, type(exc).__name__) from exc
    if not outline:
        raise CutoutError(BAD_OUTLINE, "no usable polygon")
    return tuple(outline)


def _inside(points: Sequence[tuple[float, float]], h: int, w: int) -> np.ndarray:
    """Which of h×w pixel centres are inside the polygon (winding number, as SVG fills)."""
    turns = np.zeros((h, w + 1), dtype=np.int32)
    rows = np.arange(h) + 0.5
    for (x0, y0), (x1, y1) in zip(points, [*points[1:], points[0]], strict=True):
        ax, ay, bx, by = x0 * w, y0 * h, x1 * w, y1 * h
        if ay == by:
            continue
        hit = np.nonzero((rows >= min(ay, by)) & (rows < max(ay, by)))[0]
        x = ax + (rows[hit] - ay) * (bx - ax) / (by - ay)
        start = np.clip(np.ceil(x - 0.5), 0, w).astype(int)
        np.add.at(turns, (hit, start), 1 if by > ay else -1)
    return np.cumsum(turns, axis=1)[:, :w] != 0


def outline_cut(photo: Image.Image, outline: Outline) -> ProductCut:
    """The real photo masked by the polygons, at most `OUTLINE_PREVIEW_SIDE` px: what the
    owner compares with the original. The piece itself is masked by Remotion."""
    small = photo.convert("RGB")
    small.thumbnail((OUTLINE_PREVIEW_SIDE, OUTLINE_PREVIEW_SIDE), Image.Resampling.LANCZOS)
    rgb = np.asarray(small, dtype=np.uint8)
    h, w = rgb.shape[:2]
    mask = np.zeros((h * 2, w * 2), dtype=bool)
    for polygon in outline:
        mask |= _inside(polygon, h * 2, w * 2)
    alpha = mask.reshape(h, 2, w, 2).mean(axis=(1, 3))  # 2×2 samples per pixel: a soft edge
    coverage = float((alpha > 0.5).mean())
    if coverage <= 0:
        raise CutoutError(BAD_OUTLINE, "empty mask")
    rgba = np.dstack([rgb, (alpha * 255).round().astype(np.uint8)])
    image, bbox = _trimmed(rgba)
    return ProductCut(
        data=lossless_webp(image),
        width=image.width,
        height=image.height,
        coverage=round(coverage, 4),
        bbox=bbox,
    )
