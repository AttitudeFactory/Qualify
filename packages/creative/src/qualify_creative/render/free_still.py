"""Draw one free design («Diseño libre») and tell whether its price is seen.

The Python half of the `free_still` template (``packages/render/templates/free_still``). The HTML is
the one ``qualify_api`` already checked and wrote again; the service checks it once more and draws
it in a frame that runs nothing.

- **Job id** = ``uuid5`` over the template, its ``engine_revision``, the design, the content of its
  photos, the fonts, the port, what is measured and the attempt: same inputs, same job.
- **The price** is measured by comparing drawings (CONTRACT «free_still», ``measure``): the design,
  the same one with the price invisible, and the price alone. What must be seen is the ink of the
  third; what is seen is what changes between the first two. Rectangles alone would call visible a
  price under a photo, or white on white. Being there is not enough: it has to be read (big enough,
  with contrast, not turned over), with no other figure so close that both read as one.
- **Time.** The service ends by itself a design that draws for too long (`render.timeout_sec` of the
  manifest). A job that is not done when the wait ends is left alive (`RenderPending`): the service
  is busy, which says nothing of the design, and the same job id finds it later.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import cache
from typing import Any, Literal

import numpy as np
from PIL import Image, ImageChops

from qualify_creative.render.client import (
    JobStatus,
    RemotionRenderClient,
    RenderPending,
    RenderServiceError,
)

TEMPLATE_ID = "free_still"
TEMPLATE_VERSION = 1
PORT_FOR_FORMAT = {"4:5": "feed", "9:16": "story"}
SIZE_FOR_FORMAT = {"4:5": (1080, 1350), "9:16": (1080, 1920)}
#: x0, y0, x1, y1 where Instagram covers nothing (`layer_still`'s catalog; a test compares them)
SAFE_ZONE = {"4:5": (64, 64, 1016, 1286), "9:16": (64, 270, 1016, 1536)}
#: what is refused. The designer is asked for `SAFE_ZONE`, and designs that passed it by up to
#: 20 px were judged good to publish: on the sides that are only a margin 40 px is enough. Above and
#: below a story the zone is Instagram's own buttons: there it is the same
LIMIT_ZONE = {"4:5": (40, 40, 1040, 1310), "9:16": (40, 270, 1040, 1536)}

View = Literal["whole", "without", "alone"]

#: Fixed namespace of the job ids (never change it: ids would stop matching).
_JOB_NAMESPACE = uuid.UUID("6f0a2c1e-3b7d-4e58-9a41-c2d5e8f7b613")

#: Of 255: how much a pixel has to change for an eye to tell the price from what is behind it.
SEEN = 24
#: The part of each character that has to be seen. Under it, something covers it or cuts it
VISIBLE = 0.85
#: px of the canvas: how tall the digits of the price have to be drawn
MIN_DIGIT = 28
#: the contrast of each character with what is behind it, in the middle of its pixels: what WCAG
#: asks of large text
MIN_CONTRAST = 3.0
#: another figure closer than this part of the height of the digits reads as part of the price: on
#: its left; on its right, where cents go, also with a point drawn between them; and where the
#: symbol of the price, or a word («$ 5 x 2»), is between the two
NEAR_LEFT, NEAR_RIGHT, NEAR_CLOSED = 0.8, 1.2, 0.2
#: the same for a figure level with the price that only has its unit after it («$ 5  300 g»), and
#: for one as big as the price («$ 5 50 pesos»): the word comes too late to undo «$ 5 50»
NEAR_UNIT, NEAR_TWIN = 0.5, 0.7
#: of the height of the digits: how far from the middle of the price a figure is still level with it
LEVEL = 0.25
#: of the height of the text of the price: a figure from here on is as big as it
TWIN = 0.75
#: how far above or below the price a figure is still beside it: cents are drawn small and raised
RAISED = 0.5
#: two figures of different facts closer than this part of the width of a digit read as one
NEAR_FACTS = 0.5
#: a word beside a figure is read from this part of its height on, or from these px on
READ, READ_PX = 0.3, 28
#: of 255: how far from its colour the ink of a word is drawn, at most
INK = 48
#: the part of its box that the ink of a letter takes. Less, it is covered or cut; more, what is
#: behind has the same colour
INKED = (0.03, 0.65)
#: the part of a word that may be under a figure or the price: with more, they are not side by side
UNDER = 0.25
#: seconds that one drawing is waited for in one pass
DRAW_SECONDS = 60.0


@cache
def engine_revision() -> int:
    from qualify_creative.render.registry import TemplateRegistry

    block = TemplateRegistry.from_dir().get(TEMPLATE_ID, TEMPLATE_VERSION).free_still or {}
    return int(block["engine_revision"])


@cache
def bundled_families() -> frozenset[str]:
    """The font families the service can draw, as its manifest names them."""
    from qualify_creative.render.registry import default_templates_dir

    path = default_templates_dir() / "brand_still" / "fonts.bundle.json"
    return frozenset(json.loads(path.read_text("utf-8"))["files"])


@dataclass(frozen=True)
class FreeStillRequest:
    """One design to draw. ``images``: name in the design -> the bytes of the photo."""

    html: str
    images: Mapping[str, bytes]
    fonts: Sequence[str]
    format: str
    #: the price exactly as the design writes it; None = only its other figures are measured
    price: str | None = None
    view: View = "whole"
    attempt: int = 0

    @property
    def port(self) -> str:
        return PORT_FOR_FORMAT[self.format]

    def job_id(self) -> str:
        said = json.dumps(
            [
                f"{TEMPLATE_ID}@{TEMPLATE_VERSION}",
                engine_revision(),
                self.html,
                {name: hashlib.sha256(data).hexdigest() for name, data in self.images.items()},
                list(self.fonts),
                self.port,
                self.price,
                self.view,
                self.attempt,
            ],
            sort_keys=True,
        )
        return str(uuid.uuid5(_JOB_NAMESPACE, hashlib.sha256(said.encode()).hexdigest()))


class FreeStillRefused(RenderServiceError):
    """The service does not accept this design. The same one is refused again."""


class FreeStillFailed(RenderServiceError):
    """The job ran and failed: ``timeout`` and ``internal_error`` are, almost always, a design too
    heavy for Chrome; ``dependency_failed``, a photo or a font that did not load."""


@dataclass(frozen=True)
class FreeStill:
    job_id: str
    png: bytes
    #: what is wrong with the price (empty = seen, whole and in its place) and with the figures that
    #: the layout put together, for the model to fix
    price_problems: tuple[str, ...] = ()


def build_props(request: FreeStillRequest, refs: Mapping[str, str]) -> dict[str, Any]:
    props: dict[str, Any] = {
        "meta": {"templateId": TEMPLATE_ID, "version": TEMPLATE_VERSION, "port": request.port},
        "html": request.html,
        "images": dict(refs),
        "fonts": list(request.fonts),
    }
    props["measure"] = request.price or ""
    if request.view != "whole":
        props["view"] = request.view
    return props


def _draw(
    client: RemotionRenderClient,
    request: FreeStillRequest,
    refs: Mapping[str, str],
    timeout_seconds: float,
) -> tuple[bytes, Mapping[str, Any]]:
    job_id = request.job_id()
    try:
        job = client.render(
            job_id=job_id,
            template_id=TEMPLATE_ID,
            version=TEMPLATE_VERSION,
            props=build_props(request, refs),
            outputs=[request.port],
        )
    except RenderServiceError as exc:
        if exc.status == 422 or exc.code == "invalid_parameters":
            raise FreeStillRefused(exc.code, exc.status, exc.message) from exc
        raise
    if not job.status.terminal:
        with _lost():
            job = client.wait(job_id, timeout_seconds=timeout_seconds, cancel=False)
    state = job.outputs.get(request.port)
    if state is None or state.status is not JobStatus.COMPLETED:
        code = (state.failure_reason if state else None) or job.status.value
        message = (state.error_message if state else None) or f"free_still job {job_id} failed"
        if code == "invalid_parameters":
            raise FreeStillRefused(code, 422, message)
        raise FreeStillFailed(code, 500, message)
    with _lost():
        png, _mime = client.download(job_id, request.port)
    return png, state.report or {}


@contextmanager
def _lost() -> Iterator[None]:
    """The service started again and no longer knows a job it took: asking again makes it."""
    try:
        yield
    except RenderServiceError as exc:
        if exc.status == 404:
            raise RenderPending("lost", 503, exc.message) from exc
        raise


def draw_free_still(
    client: RemotionRenderClient,
    request: FreeStillRequest,
    *,
    timeout_seconds: float = DRAW_SECONDS,
) -> FreeStill:
    """The PNG of the design and what is wrong with its figures: the price, when it carries one, and
    two facts that read as one. Raises `RenderPending` while the service has not finished it."""
    refs = {
        name: client.upload_asset(data, filename=name, content_type=_mime_of(data)).ref
        for name, data in request.images.items()
    }
    png, report = _draw(client, request, refs, timeout_seconds)
    measured = report.get("measured") or {}
    figures = measured.get("figures")
    if figures is None or measured.get("words") is None:
        # the service says nothing of them, which is not that there are none
        return FreeStill(request.job_id(), png, (NOT_MEASURED,))
    words = _read(png, measured["words"], figures, measured.get("prices") or ())
    joined = (JOINED,) if _joined(figures, words) else ()
    if not request.price:
        return FreeStill(request.job_id(), png, joined)
    if not measured.get("prices"):
        return FreeStill(request.job_id(), png, (NOT_WRITTEN, *joined))
    others = [
        _draw(client, replace(request, view=view), refs, timeout_seconds)
        for view in ("without", "alone")
    ]
    if any((other[1].get("measured") or {}).get("moved", True) for other in others):
        return FreeStill(request.job_id(), png, (NOT_MEASURED, *joined))
    problems = price_problems(
        png,
        others[0][0],
        others[1][0],
        measured["prices"],
        request.price,
        request.format,
        figures=figures,
        words=words,
        turned=others[1][1]["measured"].get("turned") or (),
    )
    return FreeStill(request.job_id(), png, (*problems, *joined))


NOT_WRITTEN = "el precio no aparece escrito como texto normal en la pieza"
NOT_MEASURED = (
    "no se pudo comprobar que el precio y las cifras se ven bien: escribe cada uno solo en su "
    "propio elemento, sin overflow, filtros ni selectores que dependan de su posición"
)
HIDDEN = "el precio no se ve entero: algo lo tapa, lo corta o se confunde con el fondo"
OUTSIDE = "el precio se sale de la zona segura: x de {0} a {2}, y de {1} a {3}"
TURNED = "el precio está en espejo o al revés: escríbelo derecho"
SMALL = "el precio se ve muy pequeño: sus cifras miden {0} px de alto y necesitan al menos {1}"
PALE = "el precio no se lee bien: tiene poco contraste con lo que hay detrás"
JOINED = (
    "dos cifras de datos distintos quedaron pegadas y se leen como una sola: sepáralas o pon una "
    "palabra entre ellas"
)
CROWDED = "otra cifra está pegada al precio y se lee como parte de él: sepárala"
_SIDES = ("por la izquierda", "por arriba", "por la derecha", "por abajo")

Box = Sequence[float]
#: one written outside the price (measure.ts `Figure`)
Figure = Mapping[str, Any]
#: one character of a word (measure.ts `Word`)
Word = Mapping[str, Any]


@dataclass(frozen=True)
class _Seen:
    """The three drawings, as what `_problem` asks of them."""

    #: 255 where the price alone has ink
    ink: Image.Image
    #: 255 where that ink is told from what is behind it
    seen: Image.Image
    #: how much light each pixel gives, with the price and without it
    light: tuple[np.ndarray, np.ndarray]


def price_problems(
    whole: bytes,
    without: bytes,
    alone: bytes,
    prices: Sequence[Sequence[Box | None]],
    price: str,
    ratio: str,
    *,
    figures: Sequence[Figure] = (),
    words: Sequence[Word] = (),
    turned: Sequence[bool] = (),
) -> tuple[str, ...]:
    """Empty when at least one of the times the price is written is read well and in its place.
    `figures`: every one that is not of the price. `words`: the ones that are seen beside them
    (`_read`). `turned`: whether each price is drawn in a mirror or upside down."""
    images = [Image.open(io.BytesIO(data)).convert("RGB") for data in (whole, without, alone)]
    ink = images[2].convert("L").point(lambda value: 255 if value < 128 else 0)
    # the most changed of the three channels: a red on green changes little in grey
    bands = ImageChops.difference(images[0], images[1]).split()
    changed = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
    seen = ImageChops.multiply(ink, changed.point(lambda value: 255 if value >= SEEN else 0))
    drawn = _Seen(ink, seen, (_light(images[0]), _light(images[1])))
    found: list[str] = []
    for i, boxes in enumerate(prices):
        if i < len(turned) and turned[i]:
            problem: str | None = TURNED
        else:
            problem = _problem(boxes, price, drawn, ratio, figures, words)
        # a false figure is not repaired by another one that is right
        if problem == CROWDED:
            return (CROWDED,)
        found.append(problem or "")
    if "" in found:
        return ()
    # a price in its place but covered says more than one outside
    return (HIDDEN,) if HIDDEN in found else tuple(dict.fromkeys(found)) or (NOT_WRITTEN,)


def _light(image: Image.Image | np.ndarray) -> np.ndarray:
    """Relative luminance (WCAG 2)."""
    value = np.asarray(image, dtype=np.float32) / 255
    linear = np.where(value <= 0.04045, value / 12.92, ((value + 0.055) / 1.055) ** 2.4)
    return linear @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def _contrast(drawn: _Seen, area: tuple[int, int, int, int]) -> float:
    """Of the character in `area`, in the middle of its pixels."""
    x0, y0, x1, y1 = area
    mask = np.asarray(drawn.ink.crop(area)) > 0
    one, other = (light[y0:y1, x0:x1][mask] for light in drawn.light)
    return float(np.median((np.maximum(one, other) + 0.05) / (np.minimum(one, other) + 0.05)))


def _problem(
    boxes: Sequence[Box | None],
    price: str,
    drawn: _Seen,
    ratio: str,
    figures: Sequence[Figure],
    words: Sequence[Word],
) -> str | None:
    if len(boxes) != len(price):
        return HIDDEN
    ink = drawn.ink
    #: the ink of each character
    places: list[Box] = []
    tall, contrast = 0.0, math.inf
    for char, box in zip(price, boxes, strict=True):
        if char.isspace():
            continue
        if box is None:
            return HIDDEN
        area = (
            max(0, int(box[0])),
            max(0, int(box[1])),
            min(ink.width, int(box[2]) + 1),
            min(ink.height, int(box[3]) + 1),
        )
        if area[0] >= area[2] or area[1] >= area[3]:  # out of the canvas, no ink to measure
            places.append(box)
            continue
        there = ink.crop(area).getbbox()
        if there is None:
            return HIDDEN
        if ink.crop(area).histogram()[255] * VISIBLE > drawn.seen.crop(area).histogram()[255]:
            return HIDDEN
        x, y = area[:2]
        places.append((x + there[0], y + there[1], x + there[2], y + there[3]))
        if char.isdigit():
            tall = max(tall, there[2] - there[0], there[3] - there[1])
            contrast = min(contrast, _contrast(drawn, area))
    whole = _around(places)
    if any(_past(whole, LIMIT_ZONE[ratio])):
        # told against the zone the designer was asked for, so that the next one is well inside
        past = zip(_past(whole, SAFE_ZONE[ratio]), _SIDES, strict=True)
        by = ", ".join(f"{px} px {side}" for px, side in past if px)
        return f"{OUTSIDE.format(*SAFE_ZONE[ratio])} (se pasa {by})"
    size = max((box[3] - box[1] for box in boxes if box), default=0.0)
    if _crowded(whole, tall, size, price, figures, words):
        return CROWDED
    if tall < MIN_DIGIT:
        return SMALL.format(round(tall), MIN_DIGIT)
    return PALE if contrast < MIN_CONTRAST else None


def _past(box: Box, zone: Sequence[int]) -> list[int]:
    """How many px each side goes out."""
    past = (zone[0] - box[0], zone[1] - box[1], box[2] - zone[2], box[3] - zone[3])
    return [max(0, math.ceil(side)) for side in past]


def _read(
    png: bytes,
    words: Sequence[Word],
    figures: Sequence[Figure],
    prices: Sequence[Sequence[Box | None]],
) -> list[Word]:
    """The words that somebody sees beside the figures. One that is transparent, of the colour of
    what is behind it, covered, cut or under a figure tells nothing apart."""
    taken = [f["box"] for f in figures] + [box for price in prices for box in price if box]
    pixels = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(np.int16)

    def under(box: Box) -> bool:
        part = UNDER * (box[2] - box[0])
        return any(
            _same_row(box, t) and min(box[2], t[2]) - max(box[0], t[0]) > part for t in taken
        )

    return [w for w in words if not under(w["box"]) and _inked(pixels, w)]


def _inked(pixels: np.ndarray, word: Word) -> bool:
    """Whether the colour of a letter is drawn in its place, and is told from what is around it."""
    color, box = word["color"], word["box"]
    if color is None or color[3] < 0.5:
        return False
    x0, y0 = (max(0, math.floor(v)) for v in box[:2])
    area = pixels[y0 : max(0, math.ceil(box[3])), x0 : max(0, math.ceil(box[2]))]
    if area.size == 0:
        return False
    ink = np.abs(area - np.array(color[:3])).max(axis=2) <= INK
    if not INKED[0] <= ink.mean() <= INKED[1]:
        return False
    one = float(_light(np.array(color[:3])))
    other = float(np.median(_light(area[~ink])))
    return (max(one, other) + 0.05) / (min(one, other) + 0.05) >= MIN_CONTRAST


def _same_row(one: Box, other: Box) -> bool:
    shared = min(one[3], other[3]) - max(one[1], other[1])
    return shared >= min(one[3] - one[1], other[3] - other[1]) / 2


def _beside(words: Sequence[Word], box: Box) -> list[Word]:
    """The ones in the row of a figure that are big enough to be read with it."""
    least = min(READ * (box[3] - box[1]), READ_PX)
    return [w for w in words if _same_row(w["box"], box) and w["box"][3] - w["box"][1] >= least]


def _middle(box: Box) -> float:
    return (box[0] + box[2]) / 2


def _trailed(figure: Figure, figures: Sequence[Figure], words: Sequence[Word]) -> bool:
    """Whether a word or a unit comes right after it, and not after another figure: the «g» of «50»,
    «1» and «g» is of the «1»."""
    box = figure["box"]
    ends = [f["box"][0] for f in figures if _middle(f["box"]) > box[2] and _same_row(f["box"], box)]
    until = min([box[2] + figure["digit"], *ends])
    return any(
        w["starts"] and _middle(w["box"]) > box[2] and w["box"][0] <= until
        for w in _beside(words, box)
    )


def _crowded(
    price: Box,
    tall: float,
    size: float,
    written: str,
    figures: Sequence[Figure],
    words: Sequence[Word],
) -> bool:
    """Whether another figure reads as part of the price: beside it, with almost nothing between.
    `tall`: its digits. `size`: its line of text, which is what the box of a figure measures."""
    for figure in figures:
        box, line = figure["box"], figure["line"]
        left = box[0] + box[2] < price[0] + price[2]
        gap = price[0] - box[2] if left else box[0] - price[2]
        middle = (box[1] + box[3]) / 2
        led = not left and any(price[2] < _middle(w["box"]) < box[0] for w in _beside(words, box))
        near = NEAR_LEFT if left else NEAR_RIGHT
        if led or not written[0 if left else -1].isdigit():
            near = NEAR_CLOSED
        elif abs(middle - (price[1] + price[3]) / 2) <= LEVEL * tall and _trailed(
            figure, figures, words
        ):
            near = NEAR_TWIN if box[3] - box[1] >= TWIN * size else NEAR_UNIT
        level = price[1] <= middle <= price[3]
        # a row that runs over or under the price is another text, even where it goes past its end
        apart = min(line[2], price[2]) - max(line[0], price[0]) <= RAISED * tall
        beside = min(box[3], price[3]) - max(box[1], price[1]) > -RAISED * tall
        if gap < near * tall and (level or (apart and beside)):
            return True
    return False


def _joined(figures: Sequence[Figure], words: Sequence[Word]) -> bool:
    """Whether the layout put two facts together: «10» and «50» that read «1050». The figures of one
    text are its own («8:00 a 18:00», a phone number), and count as one. A word drawn between the
    two keeps them apart («2 x 1», each in its own box)."""
    rows: dict[tuple[float, ...], list[Figure]] = {}
    for figure in figures:
        rows.setdefault((figure["text"], *figure["line"]), []).append(figure)
    ends = [
        (key[0], _around([f["box"] for f in found]), max(f["digit"] for f in found))
        for key, found in rows.items()
    ]
    for text, one, wide in ends:
        for other, next_, digit in ends:
            if text == other or not _same_row(one, next_):
                continue
            between = (
                w["starts"] and one[2] < _middle(w["box"]) < next_[0]
                for w in _beside(_beside(words, one), next_)
            )
            if abs(next_[0] - one[2]) < NEAR_FACTS * max(wide, digit) and not any(between):
                return True
    return False


def _around(boxes: Sequence[Box]) -> tuple[float, float, float, float]:
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def _mime_of(data: bytes) -> str:
    with Image.open(io.BytesIO(data)) as image:
        return Image.MIME[image.format or "PNG"]


__all__ = [
    "LIMIT_ZONE",
    "PORT_FOR_FORMAT",
    "SAFE_ZONE",
    "SIZE_FOR_FORMAT",
    "FreeStill",
    "FreeStillFailed",
    "FreeStillRefused",
    "FreeStillRequest",
    "bundled_families",
    "draw_free_still",
    "engine_revision",
    "price_problems",
]
