"""The reference tracks of the Clip's timeline (m-25142725): pure — no Reflex, no database,
no network.

Under «Fotos y videos», and only while the Clip has AI parts, three tracks hold what the
AI LOOKS AT to make the parts above them — «Fotos de referencia», «Videos de referencia»
and «Audios de referencia» —, after a thin line «✦ Para la IA · no sale en tu video»
(Deivid, 2026-11-27, decision 1). Each reference has its own seconds of the final video and
a row of its track; it is moved and trimmed like a text or an effect, and references that
overlap stack in rows.

The server's contract is `docs/contrato-editor-unico.md` §3.4 (PR A, on `main`): the
brief's `MediaInputs.clip_references` (`ClipReference`) and `references_version` 1, and
`video_pipeline.ai_parts` — which part takes which reference (`references_for_parts`), the
caps of the active model (`reference_caps`, never a number written here), the notices
(`reference_notices`) and their words (`reference_text`). This module never decides any of
it again: it lays the tracks, keeps the screen's items and turns the contract's answer into
rows, columns and lines.

The state keeps each reference as ONE item (a block of a track):

    {"uid", "kind": "photo"|"video"|"audio", "keys": [...], "start", "end", "row",
     "origin": "owner"|"product"|"piece"|"gallery"|"stock"|"pinterest", "product_id",
     "source_id", "name", "whole": "1"|""}

- an owner's reference has one key; the chosen product's photos are ONE item with all its
  keys, «De tu producto», along the whole video (decision 2: `whole` "1" follows the
  video's length until the owner moves or trims it) — each key is one `ClipReference` of
  the brief, so each photo counts for the cap and is removed one by one in its panel;
- ``start``/``end`` are seconds of the final video, ``row`` the track's line (0-based,
  compact: rows come and go on their own, as «Efectos»);
- m-25143472: ``origin`` is where it came from (the contract's `ReferenceOrigin`) and
  ``source_id`` what names that source — a piece's id, the Galería file's, the stock
  file's Pixabay digits, the Pin's id (whose `SourcePinProvenance` the state keeps in
  `source_pins`). A stock key is always sent as `stock`, whatever the item says: the
  server judges it by its key.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence, Set
from functools import lru_cache
from typing import Any, Final
from uuid import UUID

from pydantic import ValidationError
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_creative.schemas import (
    AI_PART_KIND,
    CLIP_REFERENCES_MAX,
    ContentBrief,
    MediaInputs,
    SourcePinProvenance,
    SourceSegment,
    is_stock_reference_key,
)

from .ui import timeline_vm

# -- the kinds and their names ----------------------------------------------------------

KINDS: Final = ("photo", "video", "audio")
#: Each kind's block on the timeline (`data-tl-block`, its lane `.q-tl__lane--<kind>`).
TL_KINDS: Final[Mapping[str, str]] = {
    "photo": "refphoto",
    "video": "refvideo",
    "audio": "refaudio",
}
KIND_OF_TL: Final[Mapping[str, str]] = {tl: kind for kind, tl in TL_KINDS.items()}
#: A reference's id on the timeline: this and its uid.
ID_PREFIX: Final = "ref:"
#: At most this many references in a brief (one per photo of a product's block).
REFERENCES_MAX: Final = CLIP_REFERENCES_MAX
#: A reference lasts at least this long (as a text or an effect).
MIN_S: Final = timeline_vm.MIN_S
#: Its edges land on the ½ s magnet; near an AI part's edge they stick to it (notas §7).
STEP_S: Final = timeline_vm.STEP_S
EDGE_PULL_S: Final = 0.3
#: A reference that sat whole under one AI part follows it when it moves (contract §3.4).
_EPS: Final = 0.05

#: The track's names (decision 1) and their empty names.
TRACK_NAMES: Final[Mapping[str, str]] = {
    "photo": "Fotos de referencia",
    "video": "Videos de referencia",
    "audio": "Audios de referencia",
}
EMPTY_NAMES: Final[Mapping[str, str]] = {
    "photo": "Pista de fotos de referencia vacía",
    "video": "Pista de videos de referencia vacía",
    "audio": "Pista de audios de referencia vacía",
}
#: The thin line over the group (Deivid, 2026-11-27, decision 1).
SEPARATOR: Final = timeline_vm.REF_SEPARATOR
GROUP_LABEL: Final = timeline_vm.REF_GROUP_LABEL
#: A block's name, counted in its own kind (as «Foto n», «Video n»).
BLOCK_NAMES: Final[Mapping[str, str]] = {
    "photo": "Foto de referencia {n}",
    "video": "Video de referencia {n}",
    "audio": "Audio de referencia {n}",
}
#: (singular, plural, article «una»/«un»).
NOUNS: Final[Mapping[str, tuple[str, str, str]]] = {
    "photo": ("foto", "fotos", "una"),
    "video": ("video", "videos", "un"),
    "audio": ("audio", "audios", "un"),
}
#: The definite article of each kind («la foto», «el video»).
THE: Final[Mapping[str, str]] = {"photo": "la", "video": "el", "audio": "el"}
PRODUCT_TAG: Final = "De tu producto"
UNUSED_TAG: Final = "No se usa"
IGNORED_TAG: Final = "No se usa aquí"
#: The help of a reference block, read once from a hidden span (`aria-describedby`).
HELP: Final = timeline_vm.REF_HELP
HELP_ID: Final = timeline_vm.REF_HELP_ID

# -- the panel of a reference (notas §8) ------------------------------------------------

USED_ONE: Final = "Se usa en la parte con IA {n}."
#: Decision 7: in the plural.
USED_MANY: Final = "Se usa en las partes con IA {parts}."
WHAT_IT_IS: Final = (
    "La IA la mira para hacer las partes con IA que tiene encima. No sale en tu video."
)
DRAG_HINT: Final = (
    "Para cambiar en qué partes se usa, muévela o acórtala: se pega a los bordes de cada "
    "parte con IA."
)
UNUSED_HELP: Final = "Muévela debajo de una, o quítala."
TIMES_LABEL: Final = "Empieza {start} · Termina {end}"
USE_IN_VIDEO: Final = "Usar también en el video"
USE_IN_VIDEO_HELP: Final = "Pone una copia en «Fotos y videos». Gratis."
USE_AS_REF: Final = "Usar también como referencia"
USE_AS_REF_HELP: Final = "Pone una copia en «{track}» para que la IA la mire. Gratis."
PRODUCT_PHOTOS_TITLE: Final = "Fotos de tu producto"
REMOVE_PHOTO: Final = "Quitar esta foto"
#: UX review: each «Quitar» names its photo.
REMOVE_PHOTO_NAME: Final = "Quitar la foto {n} de {product}"

# -- «Agregar» → «Mostrar a la IA» (notas §9) -------------------------------------

ADD_KEY: Final = "ref"
ADD_ICON: Final = "scan-eye"
#: Deivid chose it (2026-11-27): the orbit's pill takes 16 characters (design system §5.9).
ADD_LABEL: Final = "Mostrar a la IA"
KIND_LABEL: Final = "Qué le mostramos"
KIND_OPTIONS: Final = (("photo", "Foto"), ("video", "Video"), ("audio", "Audio"))
#: UX review: the two sources one under the other, never a segmented menu.
FROM_PRODUCTS: Final = "De tus productos"
FROM_PHONE: Final = "De tu dispositivo"
PHONE_EXAMPLE: Final = "Ej.: una foto del local o de cómo sirves el plato."
WHERE_LINE: Final = (
    "Va debajo de la parte con IA {n}, donde está el cabezal, y dura lo mismo. La IA la mira "
    "para hacer esa parte; no sale en tu video."
)
NO_AI_PART: Final = "Primero agrega una parte con IA: las referencias son para ella."
UPLOAD_LABELS: Final[Mapping[str, str]] = {
    "photo": "Subir una foto",
    "video": "Subir un video",
    "audio": "Subir un audio",
}
PICK_LABEL: Final[Mapping[str, str]] = {
    "photo": "Agregar esta foto",
    "video": "Agregar este video",
    "audio": "Agregar este audio",
}
#: Proposed (the mockups have no words for it): a kind no product holds.
NO_PRODUCT_MEDIA: Final[Mapping[str, str]] = {
    "photo": "Tus productos aún no tienen fotos. Sube una desde tu dispositivo.",
    "video": "Tus productos aún no tienen videos. Sube uno desde tu dispositivo.",
    "audio": "Los audios se suben desde tu dispositivo, en MP3 o WAV.",
}
WRONG_TYPE: Final = contract_ai.REFERENCE_TEXTS["reference_type"]

# -- the cap (decision 4: the number is the active model's, `reference_caps`) -----------

CAP_TAG: Final = "⚠ {count} {noun} · máx. {cap}"
CAP_CARD: Final = (
    "La parte con IA {n} tiene {count} {noun} de referencia y la IA usa hasta {cap}. "
    "Quita {art} o {move} a otra parte para seguir."
)
CAP_FULL: Final = (
    "La parte con IA {n} ya tiene {cap} {noun}, lo más que usa la IA. Quita {art} para "
    "agregar {other}."
)

# -- the AI part's panel (notas §11) ----------------------------------------------------

BOX_TITLE: Final = "Lo que la IA mira aquí"
BOX_HELP: Final = (
    "Son las fotos, videos y audios que están debajo de esta parte. Para cambiarlos, "
    "muévelos o quítalos en la línea."
)
BOX_EMPTY: Final = "Nada todavía. La IA usa lo que escribiste arriba."
ADD_SHORTCUT: Final = "Agregar una referencia"
IGNORED_HELP: Final = (
    "Para que use el video o el audio, elige «Nueva» en «¿Cómo la hacemos?», más abajo."
)

# -- the live line --------------------------------------------------------------------

PRODUCT_LINE: Final = "Pusimos las fotos de {product} en «Fotos de referencia», en todo tu video."
ADDED_LINE: Final = "Agregaste {art} {noun} de referencia a la parte con IA {n}."
REMOVED_LINE: Final = "Quitaste {what}."
PHOTO_REMOVED_LINE: Final = "Quitaste una foto de {product}."
LAST_PHOTO_REMOVED_LINE: Final = "Quitaste la última foto de {product}."
#: UX review: after a move, where it is used now — «Ahora la foto de referencia 1 se usa
#: en la parte con IA 2.» / «Ahora las fotos de Combo se usan en las partes con IA 1 y 2.».
NOW_USED_LINE: Final = "Ahora {what} {verb} en {parts}."
NOW_UNUSED_LINE: Final = "Ahora {what} {verb} debajo de ninguna parte con IA: la IA no {it} usa."
FOLLOW_ONE_LINE: Final = "Las referencias de la parte con IA {n} se movieron con ella."
FOLLOW_LINE: Final = "Las referencias se movieron con su parte con IA."
#: UX review: only one stayed — it is named (`stayed_line`).
STAYED_ONE_LINE: Final = (
    "{what} {verb}: {was} debajo de las partes con IA {parts}. Revisa si {it} quieres en una sola."
)
#: UX review: ↑/↓ or a drop asked for a row the reference could not take.
#: code review: «se quedó en su fila» when it is back on its own row, «pasó a otra fila
#: libre» when that one was taken too in its new seconds.
ROW_PRODUCT_LINE: Final = "Esa fila es para las fotos de {product}: tu {noun} {where}."
ROW_TAKEN_LINE: Final = "Esa fila ya está ocupada en esos segundos: {what} {where}."
ROW_KEPT: Final = ("se quedó en su fila", "se quedaron en su fila")
ROW_ELSEWHERE: Final = ("pasó a otra fila libre", "pasaron a otra fila libre")
STAYED_LINE: Final = (
    "Las referencias que estaban debajo de varias partes con IA no se movieron. Revisa en "
    "qué partes se usan ahora."
)
COPIED_TO_VIDEO: Final = (
    "Copiamos {what} a «Fotos y videos», a las {clock}, como «{block}». Son copias "
    "aparte: si cambias una, la otra no cambia."
)
COPIED_TO_REFS: Final = (
    "Copiamos {what} a «{track}», justo debajo. Son copias aparte: si cambias una, la otra "
    "no cambia."
)
COPIED_UNUSED: Final = (
    "Esta referencia no está debajo de ninguna parte con IA: muévela debajo de una para que "
    "la IA la use."
)
ALREADY_IN_VIDEO: Final[Mapping[str, str]] = {
    "photo": "Esta foto ya está en tu video.",
    "video": "Este video ya está en tu video.",
}
TOO_MANY: Final = (
    f"Ya tienes {REFERENCES_MAX} referencias, lo más que cabe en un video. Quita una para "
    "agregar otra."
)
#: Proposed: «Usar también en el video» when the copy would pass 60 s.
NO_ROOM_IN_VIDEO: Final = "No cabe en tu video: pasaría de 60 s. Acorta o quita algo primero."
FOLDED: Final = "Sin {what} de referencia"
FOLDED_NONE: Final = "Sin referencias todavía"
#: The accessible name of a block over its part's cap (UX review).
OVER_NAME: Final = "Esta parte tiene más {noun} de las que usa la IA."
FOLDED_ADD: Final = timeline_vm.REF_FOLDED_ADD

#: The file types each kind takes (the contract's, `reference_type`).
SUFFIXES: Final[Mapping[str, tuple[str, ...]]] = contract_ai.REFERENCE_SUFFIXES
ACCEPT: Final[Mapping[str, dict[str, list[str]]]] = {
    "photo": {"image/jpeg": [".jpg", ".jpeg"], "image/png": [".png"]},
    "video": {"video/mp4": [".mp4"], "video/quicktime": [".mov"]},
    "audio": {"audio/mpeg": [".mp3"], "audio/wav": [".wav"]},
}


# ---------------------------------------------------------------------------------------
# ids, numbers and words
# ---------------------------------------------------------------------------------------


def ref_id(uid: str) -> str:
    return f"{ID_PREFIX}{uid}"


def is_ref(block_id: str) -> bool:
    return str(block_id or "").startswith(ID_PREFIX)


def uid_of(block_id: str) -> str:
    return block_id[len(ID_PREFIX) :] if is_ref(block_id) else ""


def new_uid(items: Sequence[Mapping[str, Any]]) -> str:
    """A uid none of `items` has: «r1», «r2»…"""
    taken = {str(i.get("uid")) for i in items}
    n = len(items) + 1
    while f"r{n}" in taken:
        n += 1
    return f"r{n}"


def kind_of_key(key: str) -> str:
    """The kind a file is by its type ("" = none the tracks take)."""
    lower = str(key or "").lower()
    return next((k for k in KINDS if lower.endswith(SUFFIXES[k])), "")


def parts_words(numbers: Sequence[int]) -> str:
    """«1», «1 y 2», «1, 2 y 3»."""
    shown = [str(n) for n in numbers]
    if len(shown) <= 1:
        return "".join(shown)
    return f"{', '.join(shown[:-1])} y {shown[-1]}"


def used_text(numbers: Sequence[int]) -> str:
    """Decision 7: «Se usa en la parte con IA 1.» / «Se usa en las partes con IA 1 y 2.»;
    under none, the contract's `reference_unused`."""
    if not numbers:
        return contract_ai.reference_text("reference_unused") or ""
    if len(numbers) == 1:
        return USED_ONE.format(n=numbers[0])
    return USED_MANY.format(parts=parts_words(numbers))


def folded_text(kinds: Sequence[str]) -> str:
    """«Sin videos ni audios de referencia» for the kinds with nothing ("" = none)."""
    words = [NOUNS[k][1] for k in KINDS if k in kinds]
    if not words:
        return ""
    if len(words) == len(KINDS):
        return FOLDED_NONE  # UX review: «Sin referencias todavía»
    what = words[0] if len(words) == 1 else f"{', '.join(words[:-1])} ni {words[-1]}"
    return FOLDED.format(what=what)


def cap_tag(kind: str, count: int, cap: int) -> str:
    return CAP_TAG.format(count=count, noun=NOUNS[kind][1], cap=cap)


def cap_card(kind: str, n: int, count: int, cap: int) -> str:
    noun, plural, art = NOUNS[kind]
    return CAP_CARD.format(
        n=n,
        count=count,
        noun=plural,
        cap=cap,
        art=art + ("" if art == "una" else "o"),
        move="muévela" if art == "una" else "muévelo",
    )


def cap_full(kind: str, n: int, cap: int) -> str:
    _noun, plural, art = NOUNS[kind]
    female = art == "una"
    return CAP_FULL.format(
        n=n,
        cap=cap,
        noun=plural,
        art=art + ("" if female else "o"),
        other="otra" if female else "otro",
    )


def first_folded_kind(kinds: Sequence[str]) -> str:
    """The kind the folded row's «Agregar» opens the tab on: the first it names."""
    return next((k for k in KINDS if k in kinds), "photo")


def subject(item: Mapping[str, Any], numbers: Mapping[str, int]) -> tuple[str, bool]:
    """How the live line names a reference — «la foto de referencia 2», «el video de
    referencia 1», a product's «las fotos de Combo Vecino» (its name as written) — and
    whether that is plural."""
    if item.get("origin") == "product":
        name = str(item.get("name") or "").strip() or "tu producto"
        return f"las fotos de {name}", True
    kind = str(item["kind"])
    label = BLOCK_NAMES[kind].format(n=numbers.get(str(item["uid"]), 1))
    return f"{THE[kind]} {lower_label(label)}", False


def now_line(item: Mapping[str, Any], numbers: Mapping[str, int], used: Sequence[int]) -> str:
    """After a reference changed its time (UX review): «Ahora la foto de referencia 1 se
    usa en la parte con IA 2.», «…en las partes con IA 1 y 2.», or under none «Ahora el
    video de referencia 1 no está debajo de ninguna parte con IA: la IA no lo usa.»."""
    what, plural = subject(item, numbers)
    if not used:
        it = "las" if plural else ("la" if THE[str(item["kind"])] == "la" else "lo")
        return NOW_UNUSED_LINE.format(what=what, verb="no están" if plural else "no está", it=it)
    parts = (
        f"la parte con IA {used[0]}" if len(used) == 1 else f"las partes con IA {parts_words(used)}"
    )
    return NOW_USED_LINE.format(what=what, verb="se usan" if plural else "se usa", parts=parts)


def row_refused_line(
    item: Mapping[str, Any],
    numbers: Mapping[str, int],
    product: str | None = None,
    *,
    kept: bool = True,
) -> str:
    """UX review: ↑/↓ or a drop asked for a row the reference did not take. `product`:
    the name of the product whose block holds that row (None = another reference holds
    it there); `kept`: it is back on its own row (else it went to another free one) —
    «Esa fila es para las fotos de Combo: tu foto se quedó en su fila.» / «Esa fila ya
    está ocupada en esos segundos: la foto de referencia 2 pasó a otra fila libre.»."""
    words = ROW_KEPT if kept else ROW_ELSEWHERE
    if product is not None:
        name = product.strip() or "tu producto"
        return ROW_PRODUCT_LINE.format(
            product=name, noun=NOUNS[str(item["kind"])][0], where=words[0]
        )
    what, plural = subject(item, numbers)
    return ROW_TAKEN_LINE.format(what=what, where=words[1 if plural else 0])


def removed_line(item: Mapping[str, Any], numbers: Mapping[str, int]) -> str:
    return REMOVED_LINE.format(what=subject(item, numbers)[0])


def follow_line(numbers: Sequence[int]) -> str:
    """The references that followed their AI part(s)."""
    shown_n = list(dict.fromkeys(numbers))
    if len(shown_n) == 1:
        return FOLLOW_ONE_LINE.format(n=shown_n[0])
    return FOLLOW_LINE


def caps(model: str | None = None) -> dict[str, int]:
    """The active model's caps by kind (`ai_parts.reference_caps`); {} for a model whose
    caps nobody wrote down — never a number guessed here."""
    try:
        return dict(contract_ai.reference_caps(model))
    except ValueError:
        return {}


# ---------------------------------------------------------------------------------------
# the items
# ---------------------------------------------------------------------------------------


def _f(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def new_item(
    items: Sequence[Mapping[str, Any]],
    kind: str,
    keys: Sequence[str],
    start: float,
    end: float,
    *,
    origin: str = "owner",
    product_id: str = "",
    name: str = "",
    whole: bool = False,
    source_id: str = "",
) -> dict[str, Any]:
    """A new reference over `start`…`end`, on the first row of its kind that is free
    there (a new row when none is: they stack, decision «se apilan en filas»).
    m-25143472: `origin` and `source_id` say where it came from."""
    item = {
        "uid": new_uid(items),
        "kind": kind,
        "keys": [str(k) for k in keys],
        "start": round(float(start), 2),
        "end": round(float(end), 2),
        "row": 0,
        "origin": origin,
        "product_id": product_id if origin == "product" else "",
        "name": name,
        "whole": "1" if whole else "",
        "source_id": str(source_id or "") if origin in SOURCED else "",
    }
    item["row"] = free_row(items, item)
    return item


def _same_kind(items: Sequence[Mapping[str, Any]], kind: str, but: str = "") -> list[Any]:
    return [i for i in items if i.get("kind") == kind and str(i.get("uid")) != but]


def _span(item: Mapping[str, Any]) -> tuple[float, float]:
    """The seconds `item` takes on its row: a product's block that follows the whole
    video (`whole`) takes every second, whatever its stored seconds say (m-25142725: it is
    stored at 0…0 and resolved to the video's length only when drawn)."""
    if item.get("whole"):
        return 0.0, math.inf
    return _f(item.get("start")), _f(item.get("end"))


def _clash(a: tuple[float, float], b: tuple[float, float]) -> bool:
    """Two spans overlap (meeting at a second is fine)."""
    return a[0] < b[1] - 1e-6 and b[0] < a[1] - 1e-6


def free_row(items: Sequence[Mapping[str, Any]], item: Mapping[str, Any]) -> int:
    """The upper row of `item`'s kind where its seconds are free (meeting at a second is
    fine), else a new one under the last. A `whole` block takes its whole row."""
    others = _same_kind(items, str(item.get("kind")), str(item.get("uid")))
    count = max((int(i.get("row") or 0) for i in others), default=-1) + 1
    rows: list[list[tuple[float, float]]] = [[] for _ in range(count)]
    for other in others:
        rows[int(other.get("row") or 0)].append(_span(other))
    found = timeline_vm.first_free_row(rows, _span(item))
    return count if found is None else found


def compact(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rows come and go on their own: each kind's rows renumbered from 0, in order."""
    out = [dict(i) for i in items]
    for kind in KINDS:
        used = sorted({int(i.get("row") or 0) for i in out if i.get("kind") == kind})
        renumber = {row: n for n, row in enumerate(used)}
        for item in out:
            if item.get("kind") == kind:
                item["row"] = renumber[int(item.get("row") or 0)]
    return out


def unstack(items: Sequence[Mapping[str, Any]], uid: str) -> list[dict[str, Any]]:
    """`uid` dropped on a row where it overlaps another: it goes to the first free row
    of its kind (its seconds stay), then the rows are compacted."""
    out = [dict(i) for i in items]
    item = next((i for i in out if str(i.get("uid")) == uid), None)
    if item is not None:
        row = int(item.get("row") or 0)
        clash = any(
            int(o.get("row") or 0) == row and _clash(_span(o), _span(item))
            for o in _same_kind(out, str(item.get("kind")), uid)
        )
        if clash:
            item["row"] = free_row(out, item)
    return compact(out)


def restack(
    items: Sequence[Mapping[str, Any]], total: float, movers: Set[str] | None = None
) -> list[dict[str, Any]]:
    """No two references of a kind over each other on a row (m-25142725): with the
    seconds as the video is now (`resolved`; a `whole` block takes its whole row), where
    two clash on a row one of them goes to the first row of its kind free for its
    seconds (a new one under the last when none is).

    The rule of who gives way (code review): what the SYSTEM moved gives way — `movers`,
    the uids a part dragged along, a shorter video cut, or that were already there when
    the owner put a new one —; what the owner put or nobody touched stays. Among the same
    (two movers, or no mover in the clash) the one that starts later goes.

    Stable: a reference that clashes with nothing keeps its row; only the rows change,
    never the stored seconds. Then the rows are compacted."""
    out = [dict(i) for i in items]
    fitted = resolved(out, total)
    spans = [_span(f) for f in fitted]
    moving = set(movers or ())
    for kind in KINDS:
        mine = [n for n, item in enumerate(out) if item.get("kind") == kind]
        # who keeps its row: walking each row — what nobody moved first, then by start (a
        # `whole` block first, then the items' order) —, one that clashes with a kept one
        # on its row has to go
        order = sorted(
            mine,
            key=lambda n: (
                int(out[n].get("row") or 0),
                1 if str(out[n].get("uid")) in moving else 0,
                spans[n][0],
                0 if out[n].get("whole") else 1,
                n,
            ),
        )
        placed: dict[int, list[tuple[float, float]]] = {}
        losers: list[int] = []
        for n in order:
            row = int(out[n].get("row") or 0)
            if any(_clash(spans[n], s) for s in placed.get(row, ())):
                losers.append(n)
            else:
                placed.setdefault(row, []).append(spans[n])
        # the ones that go, by start: each on the first row free for it
        for n in sorted(losers, key=lambda n: (spans[n][0], n)):
            count = max(placed, default=-1) + 1
            rows = [placed.get(r, []) for r in range(count)]
            found = timeline_vm.first_free_row(rows, spans[n])
            row = count if found is None else found
            out[n]["row"] = row
            placed.setdefault(row, []).append(spans[n])
    return compact(out)


def resolved(items: Sequence[Mapping[str, Any]], total: float) -> list[dict[str, Any]]:
    """The items as the video is now: a product's block along the whole video while it is
    `whole`, and every reference inside the video, never under `MIN_S` (as `_fit_overlays`
    fits texts and effects; `reference_out_of_clip` never comes from the screen)."""
    total = max(float(total), 0.0)
    out: list[dict[str, Any]] = []
    for item in items:
        fitted = dict(item)
        if item.get("whole"):
            start, end = 0.0, total
        else:
            end = min(_f(item.get("end")), total)
            start = min(_f(item.get("start")), max(end - MIN_S, 0.0))
        fitted["start"], fitted["end"] = round(max(start, 0.0), 2), round(end, 2)
        out.append(fitted)
    return out


def cut(items: Sequence[Mapping[str, Any]], total: float) -> set[str]:
    """The references a video of `total` seconds cuts or pushes in (`resolved` moves
    their seconds): what the system moved, the ones that give way in `restack`."""
    return {
        str(f.get("uid"))
        for item, f in zip(items, resolved(items, total), strict=True)
        if not item.get("whole")
        and (
            abs(_f(item.get("start")) - f["start"]) > 1e-6
            or abs(_f(item.get("end")) - f["end"]) > 1e-6
        )
    }


def shown(items: Sequence[Mapping[str, Any]], total: float) -> list[dict[str, Any]]:
    """`resolved` without what has no seconds left (a video of 0 s, keys all removed)."""
    return [i for i in resolved(items, total) if i["end"] - i["start"] > 1e-6 and i.get("keys")]


def set_time(
    items: Sequence[Mapping[str, Any]],
    uid: str,
    start: float,
    end: float,
    total: float,
    *,
    edges: Sequence[float] = (),
) -> list[dict[str, Any]]:
    """`uid` at `start`…`end` (seconds of the final video): on the ½ s magnet, pulled to
    an AI part's edge within `EDGE_PULL_S` (`edges`), inside the video and never shorter
    than `MIN_S`; it stops following the whole video. Then it stacks if it overlaps."""
    out = [dict(i) for i in resolved(items, total)]
    for item in out:
        if str(item.get("uid")) != uid:
            continue
        a, b = _pull(float(start), edges), _pull(float(end), edges)
        total = max(float(total), 0.0)
        if b - a < MIN_S:
            b = a + MIN_S
        if b > total:
            a, b = max(total - (b - a), 0.0), total
        a = max(a, 0.0)
        item["start"], item["end"], item["whole"] = round(a, 2), round(b, 2), ""
    return unstack(out, uid)


def _pull(t: float, edges: Sequence[float]) -> float:
    near = [e for e in edges if abs(e - t) <= EDGE_PULL_S + 1e-9]
    if near:
        return min(near, key=lambda e: abs(e - t))
    return timeline_vm.snap(t)


def shift(
    items: Sequence[Mapping[str, Any]],
    uid: str,
    start: float,
    total: float,
    *,
    edges: Sequence[float] = (),
    row: int | None = None,
) -> list[dict[str, Any]]:
    """The whole reference dragged to `start` (same length), on `row` when given (↑/↓ or
    dropped on another row of its kind). Its start sticks to an AI part's edge as its
    end does (whichever is nearer). A row asked for that is taken in its new seconds is
    refused: it goes back to its own row (code review), and only when that one is taken
    too in those seconds does it go to the first row free for it (`row_refusal` says
    which)."""
    span = _shifted(items, uid, start, total, edges)
    if span is None:
        return [dict(i) for i in items]
    a, b = span
    out = [dict(i) for i in resolved(items, total)]
    for item in out:
        if str(item.get("uid")) == uid:
            item["start"], item["end"], item["whole"] = a, b, ""
            if row is not None and not _row_taken(out, item, max(int(row), 0)):
                item["row"] = max(int(row), 0)
    return unstack(out, uid)


def _shifted(
    items: Sequence[Mapping[str, Any]],
    uid: str,
    start: float,
    total: float,
    edges: Sequence[float],
) -> tuple[float, float] | None:
    """`shift`'s new seconds for `uid` (None = no such reference)."""
    current = next((i for i in resolved(items, total) if str(i.get("uid")) == uid), None)
    if current is None:
        return None
    length = current["end"] - current["start"]
    a = float(start)
    # the start or the end sticks to an AI part's edge (the nearer one), else the ½ s magnet
    near = [(abs(e - a), e) for e in edges if abs(e - a) <= EDGE_PULL_S + 1e-9]
    near += [
        (abs(e - a - length), e - length)
        for e in edges
        if abs(e - a - length) <= EDGE_PULL_S + 1e-9
    ]
    a = min(near)[1] if near else timeline_vm.snap(a)
    a = min(max(a, 0.0), max(float(total) - length, 0.0))
    return round(a, 2), round(a + length, 2)


def _row_taken(items: Sequence[Mapping[str, Any]], item: Mapping[str, Any], row: int) -> bool:
    """Another reference of `item`'s kind holds `row` in `item`'s seconds."""
    return any(
        int(o.get("row") or 0) == row and _clash(_span(o), _span(item))
        for o in _same_kind(items, str(item.get("kind")), str(item.get("uid")))
    )


def row_refusal(
    items: Sequence[Mapping[str, Any]],
    uid: str,
    start: float,
    total: float,
    *,
    edges: Sequence[float] = (),
    row: int,
) -> tuple[str, str, bool]:
    """Whether `shift(..., row=row)` refuses that row, decided on the rows as they are
    BEFORE the move (never on where the others end up: rows are renumbered and
    restacked after it) — (why, product's name, kept):

    - why "" it takes it; "product" a product's block holds it; "taken" another
      reference holds it in the new seconds;
    - kept: refused, it stays on its own row (else that one is taken too in the new
      seconds and it goes to the first free one)."""
    span = _shifted(items, uid, start, total, edges)
    fitted = resolved(items, total)
    item = next((i for i in fitted if str(i.get("uid")) == uid), None)
    asked = max(int(row), 0)
    if span is None or item is None or int(item.get("row") or 0) == asked:
        return "", "", True
    moved = {**item, "start": span[0], "end": span[1], "whole": ""}
    if not _row_taken(fitted, moved, asked):
        return "", "", True
    kept = not _row_taken(fitted, moved, int(item.get("row") or 0))
    product = next(
        (
            o
            for o in _same_kind(fitted, str(item.get("kind")), uid)
            if o.get("whole") and int(o.get("row") or 0) == asked
        ),
        None,
    )
    if product is not None:
        return "product", str(product.get("name") or ""), kept
    return "taken", "", kept


def remove(items: Sequence[Mapping[str, Any]], uid: str) -> list[dict[str, Any]]:
    return compact([dict(i) for i in items if str(i.get("uid")) != uid])


def remove_key(items: Sequence[Mapping[str, Any]], uid: str, key: str) -> list[dict[str, Any]]:
    """One photo out of a product's block («Quitar esta foto»); the last one takes the
    block with it."""
    out: list[dict[str, Any]] = []
    for item in items:
        if str(item.get("uid")) == uid:
            keys = [k for k in item.get("keys") or () if k != key]
            if not keys:
                continue
            item = {**item, "keys": keys}
        out.append(dict(item))
    return compact(out)


def without_product(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The product changed or was let go: its block goes (an owner's stay)."""
    return compact([dict(i) for i in items if i.get("origin") != "product"])


def product_item(
    items: Sequence[Mapping[str, Any]], product_id: str, name: str, keys: Sequence[str]
) -> list[dict[str, Any]]:
    """Decision 2: the chosen product's photos as ONE block along the whole video,
    «De tu producto» — the old product's block replaced. No photo: nothing."""
    out = without_product(items)
    photos = [k for k in dict.fromkeys(str(k) for k in keys) if kind_of_key(k) == "photo"]
    if not photos or not product_id:
        return out
    item = new_item(
        out,
        "photo",
        photos,
        0.0,
        0.0,
        origin="product",
        product_id=product_id,
        name=name,
        whole=True,
    )
    item["row"] = 0
    # the product's block takes the first row; the owner's photos go under it
    for other in out:
        if other.get("kind") == "photo":
            other["row"] = int(other.get("row") or 0) + 1
    return compact([item, *out])


# Assumption shared by `own_spans`, `follow` and `whole_under` (fourth review): a join
# lasts less than `MIN_S`, so a reference — never shorter than `MIN_S` — never fits INSIDE
# a join; one over a join's stretch always reaches into one part's own seconds too.


def own_spans(spans: Mapping[str, Sequence[float]]) -> dict[str, tuple[float, float]]:
    """Each AI part's seconds less what it shares with the part before or after it (a
    join laid over both): the same rule for `follow` and `whole_under`."""
    ordered = sorted(spans.items(), key=lambda kv: (float(kv[1][0]), float(kv[1][1])))
    out: dict[str, tuple[float, float]] = {}
    for at, (pid, span) in enumerate(ordered):
        lo, hi = float(span[0]), float(span[1])
        if at > 0:
            lo = max(lo, min(hi, float(ordered[at - 1][1][1])))
        if at + 1 < len(ordered):
            hi = min(hi, max(lo, float(ordered[at + 1][1][0])))
        out[pid] = (lo, hi)
    return out


def _under(a: float, b: float, own: Mapping[str, Sequence[float]]) -> list[str]:
    """The AI parts whose own seconds (`own_spans`) `a`…`b` reaches into."""
    return [
        pid for pid, span in own.items() if _overlap(a, b, float(span[0]), float(span[1])) > _EPS
    ]


def follow_owner(
    items: Sequence[Mapping[str, Any]], spans: Mapping[str, Sequence[float]]
) -> dict[str, str]:
    """Which AI part each reference goes with when that part moves (`spans`: every part's
    id → (start, end) in seconds of the video): the one it sits WHOLE under, reaching into
    no other part's own seconds (`own_spans`: a join laid over a neighbour stays this
    part's). Never a product's block along the whole video. The one rule of `follow`,
    `whole_under` and the drag (`data-tl-follow`, `assets/timeline-drag.js`)."""
    own = own_spans(spans)
    out: dict[str, str] = {}
    for item in items:
        if item.get("whole"):
            continue
        a, b = _f(item.get("start")), _f(item.get("end"))
        under = _under(a, b, own)
        if len(under) != 1:
            continue
        pid = under[0]
        if a >= float(spans[pid][0]) - _EPS and b <= float(spans[pid][1]) + _EPS:
            out[str(item.get("uid"))] = pid
    return out


def follow(
    items: Sequence[Mapping[str, Any]],
    before: Mapping[str, Sequence[float]],
    after: Mapping[str, Sequence[float]],
    total: float,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Decision 3 (contract §3.4): an AI part changed place or length (`before`/`after`:
    its id → (start, end) in seconds of the video). A reference that sat WHOLE under one
    part that moved follows it — shifted by as much as the part's start, kept inside the
    part's new span; one that touched more than one part, or none, stays at its time.
    Returns (items, the ids of the parts whose references followed — one per reference —,
    the uids of the ones under a moved part that stayed). The ones that followed are the
    ones that give way on a row (`restack`'s `movers`): what stayed was not moved."""
    moved = {
        pid: (span, after[pid])
        for pid, span in before.items()
        if pid in after
        and (
            abs(float(after[pid][0]) - float(span[0])) > 1e-6
            or abs(float(after[pid][1]) - float(span[1])) > 1e-6
        )
    }
    if not moved:
        return [dict(i) for i in items], [], []
    out: list[dict[str, Any]] = []
    own = own_spans(before)
    # third review: a part's own seconds are its span less the join it shares with a
    # neighbour (a fade lays two parts over each other): a reference over that stretch
    # is still only its own part's (`follow_owner`)
    owner = follow_owner(items, before)
    went: list[str] = []
    movers: set[str] = set()
    stayed: list[str] = []
    # code review: the shift is reckoned on the seconds as they were (a shorter video
    # would cut a reference before it moves with its part); cut to the video only at the end
    for raw in items:
        item = dict(raw)
        if item.get("whole"):
            out.append(item)
            continue
        a, b = _f(item.get("start")), _f(item.get("end"))
        pid = owner.get(str(item.get("uid")), "")
        if pid in moved:
            (old_a, _old_b), (new_a, new_b) = moved[pid]
            delta = float(new_a) - float(old_a)
            length = b - a
            na = a + delta
            nb = min(na + length, float(new_b))
            if nb - na < MIN_S:
                na = max(float(new_a), nb - MIN_S)
            item = {**item, "start": round(na, 2), "end": round(nb, 2)}
            went.append(pid)
            movers.add(str(item.get("uid")))
        elif any(p in moved for p in _under(a, b, own)):
            stayed.append(str(item.get("uid")))
        out.append(item)
    if total > 0:
        movers |= cut(out, total)  # a shorter video cut it in: the system moved it too
        out = resolved(out, total)
    # code review: one that moved onto another on its row goes to the first free row
    # (m-25142725: `restack`, which also sees a product's block along the whole video; what
    # followed its part gives way, what nobody moved stays)
    return restack(out, total, movers), went, stayed


def parts_under(item: Mapping[str, Any], spans: Mapping[str, Sequence[float]]) -> list[str]:
    """The AI parts whose own seconds `item` reaches into (`own_spans`), in their order."""
    return _under(_f(item.get("start")), _f(item.get("end")), own_spans(spans))


def stayed_line(
    items: Sequence[Mapping[str, Any]], numbers: Mapping[str, int], parts: Sequence[int]
) -> str:
    """UX review: the live line for the references under a moved AI part that stayed.
    Only one, under two parts or more: it is named — «La foto de referencia 1 no se
    movió: estaba debajo de las partes con IA 1 y 2. Revisa si la quieres en una sola.» —;
    else `STAYED_LINE`."""
    if len(items) != 1 or len(parts) < 2:
        return STAYED_LINE
    what, plural = subject(items[0], numbers)
    return STAYED_ONE_LINE.format(
        what=what[:1].upper() + what[1:],
        verb="no se movieron" if plural else "no se movió",
        was="estaban" if plural else "estaba",
        parts=parts_words(sorted(parts)),
        it="las"
        if plural
        else ("la" if THE.get(str(items[0].get("kind")), "la") == "la" else "lo"),
    )


#: Deivid (2026-11-27, option A): removing an AI part removes the references WHOLE under
#: it; the ones that touch other parts stay. (Merging keeps them: they are still whole under
#: the joined part, `follow`.)
REMOVED_WITH_ONE: Final = "Quitaste la parte con IA {n} y su referencia."
REMOVED_WITH_MANY: Final = "Quitaste la parte con IA {n} y sus {k} referencias."
GO_WITH_PART: Final = "Sus referencias se quitan con ella."


def whole_under(
    items: Sequence[Mapping[str, Any]], spans: Mapping[str, Sequence[float]], pid: str
) -> list[str]:
    """The references that sit WHOLE under the AI part `pid` (`spans`: every part's
    seconds) and under no other part's own seconds — `follow`'s rule: the stretch of a
    join laid over a neighbour stays this part's. Never a product's block along the
    whole video."""
    if pid not in spans:
        return []
    return [uid for uid, owner in follow_owner(items, spans).items() if owner == pid]


def applies(a: float, b: float, lo: float, hi: float) -> bool:
    """A reference over `a`…`b` applies to an AI part over `lo`…`hi` (the contract's
    more than `REFERENCE_OVERLAP_MIN_S` of overlap)."""
    return _overlap(a, b, lo, hi) > contract_ai.REFERENCE_OVERLAP_MIN_S


#: A reference cut to a joined part shorter than this is taken out.
CUT_MIN_S: Final = 0.5


def fit_into(
    items: Sequence[Mapping[str, Any]], uids: Sequence[str], span: Sequence[float]
) -> list[dict[str, Any]]:
    """`uids` kept inside `span` (a joined AI part): cut to it, and taken out when less
    than `CUT_MIN_S` is left."""
    lo, hi = float(span[0]), float(span[1])
    out: list[dict[str, Any]] = []
    for item in items:
        if str(item.get("uid")) in uids:
            a, b = max(_f(item.get("start")), lo), min(_f(item.get("end")), hi)
            if b - a < CUT_MIN_S:
                continue
            item = {**item, "start": round(a, 2), "end": round(b, 2)}
        out.append(dict(item))
    return compact(out)


def removed_with_line(n: int, k: int) -> str:
    """The live line once an AI part went with `k` references ("" with none)."""
    if k <= 0:
        return ""
    return REMOVED_WITH_ONE.format(n=n) if k == 1 else REMOVED_WITH_MANY.format(n=n, k=k)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


# ---------------------------------------------------------------------------------------
# the AI parts on the track, and the contract's answer
# ---------------------------------------------------------------------------------------


def ai_spans(media: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each AI part on «Fotos y videos» (`ai_block_vm.timeline_items`' items, joins
    applied): ``{"id", "n", "entry", "start", "end"}`` in seconds of the final video, as
    the track lays it (`timeline_vm.media_blocks`)."""
    rows = timeline_vm.media_blocks([dict(m) for m in media])
    spans = []
    for row, item in zip(rows, media, strict=True):
        if item.get("kind") != timeline_vm.AI_KIND:
            continue
        start = float(row["start"])
        spans.append(
            {
                "id": str(item.get("id")),
                "n": int(item.get("ai_n") or 0),
                "entry": int(item.get("entry") or 0),
                "start": start,
                "end": round(start + float(row["length"]), 2),
            }
        )
    return spans


def edges_of(spans: Sequence[Mapping[str, Any]]) -> list[float]:
    """The AI parts' edges, where a dragged reference sticks."""
    return sorted({float(s["start"]) for s in spans} | {float(s["end"]) for s in spans})


def stock_digits(key: str) -> str:
    """The Pixabay id of a stock key (`t/<tenant>/stock/<provider>/<id>/…`): only its
    digits, as the contract keeps a stock reference's `source_id` (#882)."""
    parts = str(key or "").split("/")
    media_id = parts[4] if len(parts) > 4 else ""
    # code review: no digits — the key's own id as it is, never an invented «0»
    return "".join(ch for ch in media_id if ch.isdigit()) or media_id


def origin_of(item: Mapping[str, Any], key: str) -> tuple[str, str]:
    """m-25143472: the `origin` and `source_id` one key of `item` goes to the brief with
    (#882's contract). A stock key is always `stock`, named by its Pixabay digits — the
    server refuses a stock key under any other origin, so a copy marked `owner` goes as
    `stock` too —; a key that is not stock is never `stock`; `piece` and `pinterest`
    without their id go as the owner's; `gallery` may go without one. A product's block
    is ("product", "")."""
    origin = str(item.get("origin") or "owner")
    source_id = str(item.get("source_id") or "")
    if origin == "product" and item.get("product_id"):
        return "product", ""
    if is_stock_reference_key(key):
        return "stock", source_id if source_id.isdigit() else stock_digits(key)
    if origin == "gallery":
        return "gallery", source_id
    if origin in ("piece", "pinterest") and source_id:
        return origin, source_id
    return "owner", ""


def brief_references(items: Sequence[Mapping[str, Any]], total: float) -> list[dict[str, Any]]:
    """`MediaInputs.clip_references` (`ClipReference` as JSON): one per key, in the
    items' order — a product's block gives one per photo. m-25143472: each with its real
    `origin` and `source_id` (`origin_of`)."""
    out: list[dict[str, Any]] = []
    for item in shown(items, total):
        for key in item.get("keys") or ():
            origin, source_id = origin_of(item, str(key))
            ref: dict[str, Any] = {
                "kind": item["kind"],
                "key": str(key),
                "start_s": item["start"],
                "end_s": item["end"],
                "row": int(item.get("row") or 0),
                "origin": origin,
                "product_id": str(item["product_id"]) if origin == "product" else None,
            }
            if source_id:
                ref["source_id"] = source_id
            out.append(ref)
    return out[:REFERENCES_MAX]


def brief_pins(
    items: Sequence[Mapping[str, Any]],
    sources: Sequence[Mapping[str, Any]],
    total: float,
) -> list[dict[str, Any]]:
    """`MediaInputs.source_pins` of the tracks: the `SourcePinProvenance` of each Pin whose
    image goes as a reference of origin pinterest (the contract asks for it), once."""
    sent = {r["key"] for r in brief_references(items, total) if r["origin"] == "pinterest"}
    out: list[dict[str, Any]] = []
    for source in sources:
        key = str(source.get("image_key") or "")
        if key in sent:
            sent.discard(key)
            out.append(dict(source))
    return out


def pin_keys_of(items: Sequence[Mapping[str, Any]]) -> set[str]:
    """The keys of the Pins' images on the tracks."""
    return {
        str(key)
        for item in items
        if item.get("origin") == "pinterest"
        for key in item.get("keys") or ()
    }


def _owners(items: Sequence[Mapping[str, Any]], total: float) -> list[str]:
    return [str(item["uid"]) for item in shown(items, total) for _key in item.get("keys") or ()][
        :REFERENCES_MAX
    ]


def brief_of(
    segments: Sequence[Mapping[str, Any]],
    entries: Sequence[Mapping[str, Any]],
    references: Sequence[Mapping[str, Any]],
    pins: Sequence[Mapping[str, Any]] = (),
) -> ContentBrief:
    """The smallest brief the contract reads (`references_for_parts`, `reference_notices`):
    a normal `local` Clip with the timeline's blocks, its AI parts' entries and the
    tracks. Raises `ValidationError` while the timeline cannot be read yet (a video with
    no length)."""
    return ContentBrief.model_validate(
        {
            "brand_id": UUID(int=0),
            "objective": "sale",
            "content_type": "menu",
            "topic": "referencias",
            "image_route": "template_only",
            "variants_requested": 1,
            "kind": "clip",
            "format": "reels_9_16",
            "media": {
                "clip_reference_mode": "local",
                "segments": list(segments),
                "ai_parts": list(entries),
                "references_version": 1,
                "clip_references": list(references),
                "source_pins": list(pins),
            },
        }
    )


def plan(
    items: Sequence[Mapping[str, Any]],
    segments: Sequence[Mapping[str, Any]],
    entries: Sequence[Mapping[str, Any]],
    spans: Sequence[Mapping[str, Any]],
    total: float,
    *,
    model: str | None = None,
    pins: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """What each AI part takes, asked of the contract at every change
    (`references_for_parts(brief)` and `reference_notices(brief)`), keyed back to the
    screen's items:

    - ``parts``: per AI part (by its entry) ``{"entry", "n", "start", "end", "mode",
      "uses": {kind: [uid…]}, "counts": {kind: n}, "over": {kind: cap}}``;
    - ``used_by``: uid → the AI parts' numbers it applies to;
    - ``ignored``: uid → the AI parts' numbers that do not use it (`reference_mode_ignored`);
    - ``unused``: the uids under no AI part (`reference_unused`);
    - ``caps``: the active model's caps.

    While the brief cannot be read (a video with no length yet) the same rule is applied
    here — more than `REFERENCE_OVERLAP_MIN_S` of overlap, videos and audios only under
    «Nueva» — without caps."""
    cap = caps(model)
    refs = brief_references(items, total)
    owners = _owners(items, total)
    numbers = {int(s["entry"]): int(s["n"]) for s in spans}
    out: dict[str, Any] = {"parts": [], "used_by": {}, "ignored": {}, "unused": [], "caps": cap}
    if not spans:
        out["unused"] = list(dict.fromkeys(owners))
        return out
    try:
        if not cap:
            raise ValueError("no caps")
        brief = brief_of(segments, entries, refs, brief_pins(items, pins, total))
        parts = contract_ai.references_for_parts(brief, model=model)
        notices = contract_ai.reference_notices(brief, model=model)
    except (ValidationError, ValueError):
        return _plan_here(items, entries, spans, total, out)
    typed = list(brief.media.clip_references)
    for part in parts:
        n = numbers.get(part.entry_at, part.entry_at + 1)
        uses: dict[str, list[str]] = {}
        counts: dict[str, int] = {}
        over: dict[str, int] = {}
        for kind in KINDS:
            chosen = part.of(kind)  # type: ignore[arg-type]
            counts[kind] = len(chosen)
            # the contract counts the same file once per part (the first by start and
            # row): a copy of it stacked on another row under this part is still used —
            # matched by its file and its seconds, never by its row (m-25142725)
            files = {(ref.kind, ref.key) for ref in chosen}
            uids = [
                owners[i]
                for i, ref in enumerate(typed)
                if (ref.kind, ref.key) in files
                and _overlap(ref.start_s, ref.end_s, part.start_s, part.end_s)
                > contract_ai.REFERENCE_OVERLAP_MIN_S
            ]
            uses[kind] = list(dict.fromkeys(uids))
            for uid in uses[kind]:
                out["used_by"].setdefault(uid, [])
                if n not in out["used_by"][uid]:
                    out["used_by"][uid].append(n)
        for problem in part.problems:
            kind = (problem.field or "").rpartition(".")[2]
            if problem.code == "too_many_references" and kind in KINDS:
                over[kind] = cap.get(kind, 0)
        out["parts"].append(
            {
                "entry": part.entry_at,
                "n": n,
                "start": part.start_s,
                "end": part.end_s,
                "mode": part.mode,
                "uses": uses,
                "counts": counts,
                "over": over,
            }
        )
    for note in notices:
        at = _index(note.field)
        if at is None or at >= len(owners):
            continue
        uid = owners[at]
        if note.code == "reference_mode_ignored" and note.entry_at is not None:
            n = numbers.get(note.entry_at, note.entry_at + 1)
            out["ignored"].setdefault(uid, [])
            if n not in out["ignored"][uid]:
                out["ignored"][uid].append(n)
        elif note.code == "reference_unused" and uid not in out["unused"]:
            out["unused"].append(uid)
    for part in out["parts"]:
        for kind in KINDS:
            part["counts"].setdefault(kind, 0)
    return out


#: m-25188444 D9: the kinds whose picture can sit behind an AI part's description, in
#: the order an exact tie is broken (the photos' track comes first). Never an audio.
BACKDROP_KINDS: Final = ("photo", "video")


def first_reference(
    the_plan: Mapping[str, Any],
    items: Sequence[Mapping[str, Any]],
    entry: int,
    total: float,
    *,
    skip: Set[str] = frozenset(),
) -> str:
    """m-25188444 D9 (Deivid, 2026-11-30): the uid of the first reference AI part `entry`
    takes whose picture can sit behind its description in the preview — of the photos
    and videos the contract gave it (`plan(...)["parts"][…]["uses"]`; audios never), by
    `(start, row, photo before video)` as the video is now (`resolved`) — or "" (the
    product's photo, else the dark card, is the caller's). Not counted: the product's
    block (`origin == "product"`: it is D9's second step, along the whole video, and
    would always win), a reference the part ignores (`ignored`), and `skip` — the
    uids the screen has no picture for (a video without a poster), passed over like an
    audio. Pure."""
    part = next((p for p in the_plan.get("parts") or () if int(p["entry"]) == entry), None)
    if part is None:
        return ""
    n = int(part.get("n") or 0)
    ignored = the_plan.get("ignored") or {}
    by_uid = {str(i.get("uid")): i for i in resolved(items, total)}
    ranked: list[tuple[float, int, int, str]] = []
    for order, kind in enumerate(BACKDROP_KINDS):
        for uid in (part.get("uses") or {}).get(kind) or ():
            uid = str(uid)
            item = by_uid.get(uid)
            if item is None or item.get("origin") == "product" or not item.get("keys"):
                continue
            if uid in skip or n in (ignored.get(uid) or ()):
                continue
            ranked.append((float(item["start"]), int(item.get("row") or 0), order, uid))
    return min(ranked)[3] if ranked else ""


def _plain(value: Any) -> Any:
    """Plain JSON data out of the state's proxies (mappings and lists, recursively)."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)) or (
        isinstance(value, Sequence) and not isinstance(value, (str, bytes))
    ):
        return [_plain(v) for v in value]
    return value


@lru_cache(maxsize=64)
def _plan_json(payload: str, model: str | None) -> str:
    data = json.loads(payload)
    return json.dumps(
        plan(
            data["items"],
            data["segments"],
            data["entries"],
            data["spans"],
            data["total"],
            model=model,
            pins=data.get("pins") or (),
        )
    )


def plan_cached(
    items: Sequence[Mapping[str, Any]],
    segments: Sequence[Mapping[str, Any]],
    entries: Sequence[Mapping[str, Any]],
    spans: Sequence[Mapping[str, Any]],
    total: float,
    *,
    model: str | None = None,
    pins: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """`plan`, asked once per state of the timeline: every var of the screen reads the
    same answer (the caps are read again with the active model's name). `pins`: the
    state's `source_pins` (a Pin's image on the tracks needs its own)."""
    payload = json.dumps(
        _plain(
            {
                "items": items,
                "segments": segments,
                "entries": entries,
                "spans": spans,
                "total": float(total),
                "pins": pins,
            }
        ),
        sort_keys=True,
        default=str,
    )
    return json.loads(_plan_json(payload, model or contract_ai.active_video_model()))


def _index(field: str) -> int | None:
    head, _, rest = str(field or "").partition("[")
    if head != "clip_references" or "]" not in rest:
        return None
    number = rest.partition("]")[0]
    return int(number) if number.isdigit() else None


def _plan_here(
    items: Sequence[Mapping[str, Any]],
    entries: Sequence[Mapping[str, Any]],
    spans: Sequence[Mapping[str, Any]],
    total: float,
    out: dict[str, Any],
) -> dict[str, Any]:
    """The contract's rule, without its caps, for a timeline it cannot read yet."""
    out["caps"] = {}
    live = shown(items, total)
    for span in spans:
        entry = int(span["entry"])
        mode = str((entries[entry] if entry < len(entries) else {}).get("mode") or "reference")
        uses: dict[str, list[str]] = {k: [] for k in KINDS}
        for item in live:
            if (
                _overlap(item["start"], item["end"], span["start"], span["end"])
                <= contract_ai.REFERENCE_OVERLAP_MIN_S
            ):
                continue
            uid = str(item["uid"])
            if item["kind"] != "photo" and mode != "reference":
                out["ignored"].setdefault(uid, []).append(int(span["n"]))
                continue
            uses[item["kind"]].append(uid)
            out["used_by"].setdefault(uid, []).append(int(span["n"]))
        out["parts"].append(
            {
                "entry": entry,
                "n": int(span["n"]),
                "start": span["start"],
                "end": span["end"],
                "mode": mode,
                "uses": uses,
                "counts": {
                    k: sum(len(i.get("keys") or ()) for i in live if str(i["uid"]) in uses[k])
                    for k in KINDS
                },
                "over": {},
            }
        )
    seen = set(out["used_by"]) | set(out["ignored"])
    out["unused"] = [str(i["uid"]) for i in live if str(i["uid"]) not in seen]
    return out


def over_lines(the_plan: Mapping[str, Any]) -> list[str]:
    """The card under the line (and the «Siguiente» reason) for each part over a cap, in
    the parts' order: «La parte con IA 1 tiene 10 fotos de referencia y la IA usa hasta
    9. Quita una o muévela a otra parte.»."""
    lines = []
    for part in the_plan.get("parts") or ():
        for kind in KINDS:
            cap = (part.get("over") or {}).get(kind)
            if cap:
                lines.append(cap_card(kind, int(part["n"]), int(part["counts"][kind]), int(cap)))
    return lines


def part_problem(the_plan: Mapping[str, Any], entry: int) -> str:
    """The contract's words for an AI part over its caps (its panel): `reference_text`
    of `too_many_references`, with the model's number."""
    for part in the_plan.get("parts") or ():
        if int(part["entry"]) != int(entry):
            continue
        return " ".join(
            contract_ai.reference_text("too_many_references", kind=kind) or ""  # type: ignore[arg-type]
            for kind in KINDS
            if (part.get("over") or {}).get(kind)
        )
    return ""


def room_for(the_plan: Mapping[str, Any], entry: int, kind: str, adding: int = 1) -> str:
    """Why `adding` more of `kind` does not fit under the AI part `entry` ("" = it fits)."""
    cap = (the_plan.get("caps") or {}).get(kind)
    if not cap:
        return ""
    for part in the_plan.get("parts") or ():
        if int(part["entry"]) == int(entry):
            if int(part["counts"].get(kind, 0)) + adding > int(cap):
                return cap_full(kind, int(part["n"]), int(cap))
    return ""


# ---------------------------------------------------------------------------------------
# what the timeline draws
# ---------------------------------------------------------------------------------------


def _numbers(items: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Each owner's reference's number in its kind, by where it sits (start, row)."""
    out: dict[str, int] = {}
    for kind in KINDS:
        own = [i for i in items if i.get("kind") == kind and i.get("origin") != "product"]
        own.sort(key=lambda i: (_f(i.get("start")), int(i.get("row") or 0), str(i.get("uid"))))
        for n, item in enumerate(own, start=1):
            out[str(item["uid"])] = n
    return out


def label_of(item: Mapping[str, Any], numbers: Mapping[str, int]) -> str:
    """«Foto de referencia 2», or a product's «Combo Vecino · 2 fotos»."""
    if item.get("origin") == "product":
        count = len(item.get("keys") or ())
        what = "1 foto" if count == 1 else f"{count} fotos"
        name = str(item.get("name") or "").strip() or "Tu producto"
        return f"{name} · {what}"
    return BLOCK_NAMES[str(item["kind"])].format(n=numbers.get(str(item["uid"]), 1))


def _aria_label(item: Mapping[str, Any], numbers: Mapping[str, int]) -> str:
    """The block's accessible name before its times: a product's «Combo Vecino, 2 fotos de
    tu producto» (UX review), else its label."""
    if item.get("origin") == "product":
        count = len(item.get("keys") or ())
        what = "1 foto de tu producto" if count == 1 else f"{count} fotos de tu producto"
        name = str(item.get("name") or "").strip() or "Tu producto"
        return f"{name}, {what}"
    return BLOCK_NAMES[str(item["kind"])].format(n=numbers.get(str(item["uid"]), 1))


def numbers_of(items: Sequence[Mapping[str, Any]], total: float) -> dict[str, int]:
    """Each owner's reference's number in its kind, as the tracks show it now."""
    return _numbers(shown(items, total))


def lower_label(label: str) -> str:
    return label[:1].lower() + label[1:]


def rows(
    items: Sequence[Mapping[str, Any]],
    the_plan: Mapping[str, Any],
    total: float,
    *,
    thumbs: Mapping[str, str] | None = None,
    spans: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, str]]:
    """Every reference's row, in the timeline's row shape (`timeline_vm.overlay_blocks`'
    keys, so `ui.timeline` draws it as a text or an effect: moved and trimmed in time),
    with its kind (`refphoto`…), its tag and its use — and ``follow``, the AI part it
    moves with while that part is dragged (`follow_owner` over `spans`, the parts as
    `ai_spans` gives them; "" = none). Never two of a kind over each other on a row
    (`restack`: the state stores them so; this only keeps the drawing honest)."""
    thumbs = thumbs or {}
    live = shown(restack(items, total), total)
    numbers = _numbers(live)
    owners = follow_owner(live, {str(s["id"]): (s["start"], s["end"]) for s in spans})
    over_uids = {
        uid
        for part in the_plan.get("parts") or ()
        for kind, _cap in (part.get("over") or {}).items()
        for uid in (part.get("uses") or {}).get(kind, ())
    }
    over_words = {
        "photo": OVER_NAME.format(noun="fotos"),
        "video": OVER_NAME.format(noun="videos").replace("de las que", "de los que"),
        "audio": OVER_NAME.format(noun="audios").replace("de las que", "de los que"),
    }
    out: list[dict[str, str]] = []
    for item in live:
        uid = str(item["uid"])
        label = label_of(item, numbers)
        used = list((the_plan.get("used_by") or {}).get(uid, ()))
        ignored = list((the_plan.get("ignored") or {}).get(uid, ()))
        fake = {
            "id": ref_id(uid),
            "kind": "effect",
            "label": label,
            "start": item["start"],
            "end": item["end"],
            "lane": int(item.get("row") or 0),
        }
        row = timeline_vm.overlay_blocks([fake], "effect", total)[0]
        a, b = timeline_vm.clock(item["start"]), timeline_vm.clock(item["end"])
        use = (
            used_text(used)
            if used or not ignored
            else contract_ai.reference_text("reference_mode_ignored") or ""
        )
        use_tag = UNUSED_TAG if not used and not ignored else (IGNORED_TAG if not used else "")
        # m-25143472 (P8=A): only «De Inspiración» and «De Pinterest» name a source; Deivid
        # (2026-11-30): with its use beside it — «De Inspiración · No se usa»
        origin_tag = ORIGIN_TAGS.get(foreign_origin(item), "")
        tag = (
            PRODUCT_TAG
            if item.get("origin") == "product"
            else " · ".join(t for t in (origin_tag, use_tag) if t)
        )
        first = str((item.get("keys") or [""])[0])
        tl_kind = TL_KINDS[str(item["kind"])]
        row.update(
            {
                "kind": tl_kind,
                "track": tl_kind,
                "name": f"{_aria_label(item, numbers)}{_origin_words(item)}, de {a} a {b}. {use}"
                + (f" {over_words[str(item['kind'])]}" if uid in over_uids else ""),
                "panel": f"{label} · de {a} a {b}",
                "help": HELP,
                "help_id": HELP_ID,
                "thumb": thumbs.get(first, "") if item["kind"] != "audio" else "",
                "warn": "1" if uid in over_uids else "",
                "ref_tag": tag,
                "ref_kind": str(item["kind"]),
                "ref_use": use,
                "ref_off": "1" if not used else "",
                "follow": owners.get(uid, ""),
                "start_label": "Empieza",
                "end_label": "Termina",
            }
        )
        out.append(row)
    return out


def lanes(
    ref_rows: Sequence[Mapping[str, str]],
) -> tuple[list[list[dict[str, str]]], list[dict[str, str]], str]:
    """The tracks the timeline draws, kind after kind: each row of a kind that holds
    something (`lanes`, the rows' blocks) with its names (`names`: ``index`` — its row
    in its kind, the one a drag lands on —, ``kind``, ``name``, ``empty``), and the
    folded row for the kinds that hold nothing («Sin videos ni audios de referencia»;
    "" when every kind holds something)."""
    out_lanes: list[list[dict[str, str]]] = []
    names: list[dict[str, str]] = []
    empty: list[str] = []
    for kind in KINDS:
        tl_kind = TL_KINDS[kind]
        mine = [dict(r) for r in ref_rows if r.get("kind") == tl_kind]
        if not mine:
            empty.append(kind)
            continue
        count = max(int(r.get("lane") or 0) for r in mine) + 1
        for lane in range(count):
            out_lanes.append([r for r in mine if int(r.get("lane") or 0) == lane])
            title = TRACK_NAMES[kind] if count == 1 else f"{TRACK_NAMES[kind]} {lane + 1}"
            names.append(
                {
                    "index": str(lane),
                    "kind": tl_kind,
                    "name": title,
                    "empty": EMPTY_NAMES[kind],
                    "cls": f"q-tl__lane q-tl__lane--ref q-tl__lane--{tl_kind}",
                }
            )
    return out_lanes, names, folded_text(empty)


def columns(
    spans: Sequence[Mapping[str, Any]], the_plan: Mapping[str, Any]
) -> list[dict[str, str]]:
    """One column per AI part under it, across the reference tracks (notas §2): iris
    (`--q-ai-*`) — amber with its capsule «⚠ 10 fotos · máx. 9» when the part is over a
    cap —; `mode` "other" for a part that is not «Nueva» (its videos and audios are not
    used)."""
    by_entry = {int(p["entry"]): p for p in the_plan.get("parts") or ()}
    out = []
    for span in spans:
        part = by_entry.get(int(span["entry"]), {})
        over = part.get("over") or {}
        tag = " ".join(
            cap_tag(kind, int(part["counts"][kind]), int(cap)) for kind, cap in over.items()
        )
        start = float(part.get("start", span["start"]))
        end = float(part.get("end", span["end"]))
        out.append(
            {
                # the AI part's block id: its column moves with it while it is dragged
                "id": str(span["id"]),
                "start": timeline_vm.exact(start),
                "length": timeline_vm.exact(max(end - start, 0.0)),
                "n": str(span["n"]),
                "tone": "warn" if over else "",
                "cap": tag,
                "mode": "reference" if part.get("mode", "reference") == "reference" else "other",
            }
        )
    return out


def panel(
    item: Mapping[str, Any] | None,
    the_plan: Mapping[str, Any],
    total: float,
    *,
    thumbs: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The chosen reference's panel ({} = none): «Se usa en…» (or why not), what it is,
    its times, «Usar también en el video» (photos and videos: an audio never goes as a
    block of «Fotos y videos», decision 6) and, for a product's block, its photos."""
    if not item:
        return {}
    thumbs = thumbs or {}
    live = {str(i["uid"]): i for i in shown([item], total)}
    current = live.get(str(item.get("uid")))
    if current is None:
        return {}
    uid = str(current["uid"])
    used = list((the_plan.get("used_by") or {}).get(uid, ()))
    ignored = list((the_plan.get("ignored") or {}).get(uid, ()))
    lines = [used_text(used)] if used else []
    if ignored:
        lines.append(contract_ai.reference_text("reference_mode_ignored") or "")
    if not used and not ignored:
        lines = [used_text([]), UNUSED_HELP]
    product = current.get("origin") == "product"
    foreign = foreign_origin(current)
    return {
        "id": ref_id(uid),
        "kind": str(current["kind"]),
        "used": " ".join(w for w in lines if w),
        "off": "" if used else "1",
        "what": WHAT_IT_IS,
        "times": TIMES_LABEL.format(
            start=timeline_vm.clock(current["start"]), end=timeline_vm.clock(current["end"])
        ),
        "hint": DRAG_HINT,
        # m-25143472 (P8=A): an Inspiración or Pinterest file never goes in the video
        "copy": "" if current["kind"] == "audio" or product or foreign else "1",
        "foreign": FOREIGN_PANEL.format(source=FOREIGN_WORDS[foreign]) if foreign else "",
        "product": "1" if product else "",
        "photos": [
            {
                "key": str(k),
                "thumb": thumbs.get(str(k), ""),
                "remove": REMOVE_PHOTO_NAME.format(
                    n=n, product=str(current.get("name") or "").strip() or "tu producto"
                ),
            }
            for n, k in enumerate(current.get("keys") or (), start=1)
        ]
        if product
        else [],
    }


def ai_box(
    items: Sequence[Mapping[str, Any]],
    the_plan: Mapping[str, Any],
    entry: int,
    total: float,
    *,
    thumbs: Mapping[str, str] | None = None,
) -> list[dict[str, str]]:
    """«Lo que la IA mira aquí» of the AI part `entry`: the references it takes, then the
    videos and audios under it it does not use in its mode (struck through, with the
    contract's `reference_mode_ignored` words). Read-only: one place per action."""
    thumbs = thumbs or {}
    live = shown(items, total)
    numbers = _numbers(live)
    by_uid = {str(i["uid"]): i for i in live}
    part = next((p for p in the_plan.get("parts") or () if int(p["entry"]) == int(entry)), None)
    if part is None:
        return []
    n = int(part["n"])
    out: list[dict[str, str]] = []
    for kind in KINDS:
        for uid in (part.get("uses") or {}).get(kind, ()):
            item = by_uid.get(uid)
            if item is None:
                continue
            out.append(_box_row(item, numbers, thumbs, ignored=False))
    for uid, parts_n in (the_plan.get("ignored") or {}).items():
        if n in parts_n and uid in by_uid:
            out.append(_box_row(by_uid[uid], numbers, thumbs, ignored=True))
    return out


def _box_row(
    item: Mapping[str, Any],
    numbers: Mapping[str, int],
    thumbs: Mapping[str, str],
    *,
    ignored: bool,
) -> dict[str, str]:
    first = str((item.get("keys") or [""])[0])
    return {
        "id": ref_id(str(item["uid"])),
        "kind": str(item["kind"]),
        "name": label_of(item, numbers),
        "thumb": thumbs.get(first, "") if item["kind"] != "audio" else "",
        "ignored": "1" if ignored else "",
        "note": (contract_ai.reference_text("reference_mode_ignored") or "") if ignored else "",
        "tag": PRODUCT_TAG if item.get("origin") == "product" else "",
    }


def target_span(
    spans: Sequence[Mapping[str, Any]], playhead: float, block_id: str = ""
) -> Mapping[str, Any] | None:
    """Where a new reference goes: under the AI part `block_id` (its panel's «Agregar una
    referencia»), else the one under the playhead, else the nearest one (notas §9)."""
    if not spans:
        return None
    if block_id:
        found = next((s for s in spans if s["id"] == block_id), None)
        if found is not None:
            return found
    t = float(playhead)
    under = next((s for s in spans if s["start"] - 1e-6 <= t < s["end"] - 1e-6), None)
    if under is not None:
        return under
    return min(spans, key=lambda s: min(abs(s["start"] - t), abs(s["end"] - t)))


def nearest_join(media: Sequence[Mapping[str, Any]], t: float) -> int:
    """Decision 6: the join of «Fotos y videos» nearest `t` — the index a block put there
    takes (0 = before the first, len = after the last)."""
    rows = timeline_vm.media_blocks([dict(m) for m in media])
    bounds = [float(r["start"]) for r in rows]
    bounds.append(float(rows[-1]["start"]) + float(rows[-1]["length"]) if rows else 0.0)
    return min(range(len(bounds)), key=lambda i: (abs(bounds[i] - float(t)), i))


def slug(items: Sequence[Mapping[str, Any]], block_id: str, total: float) -> str:
    """The address's word for a reference: `referencia-foto-2`, `referencia-producto`."""
    live = shown(items, total)
    item = next((i for i in live if ref_id(str(i["uid"])) == block_id), None)
    if item is None:
        return ""
    if item.get("origin") == "product":
        return "referencia-producto"
    return f"referencia-{NOUNS[str(item['kind'])][0]}-{_numbers(live).get(str(item['uid']), 1)}"


def added_line(kind: str, n: int) -> str:
    _noun, _plural, art = NOUNS[kind]
    return ADDED_LINE.format(art=art, noun=NOUNS[kind][0], n=n)


# ---------------------------------------------------------------------------------------
# the folded group «Para la IA» (signed by Deivid 2026-11-30,
# docs/mockups/plegar-referencias/notas.md)
# ---------------------------------------------------------------------------------------

#: The toggle's id (it never remounts: the focus is asked back by it) and the rows' box.
TOGGLE_ID: Final = timeline_vm.REF_TOGGLE_ID
LANES_ID: Final = timeline_vm.REF_LANES_ID
#: The folded row's small label over its total (§3).
FOLD_KEY: Final = timeline_vm.REF_FOLD_KEY
#: Bubbles: the product selector's cap — up to 4, or 3 and «+N» (§2.3). A row narrower
#: than `NARROW_REM` (a 2 s part, or one that does not fit on a phone) shows ONE bubble and
#: «+N» of the rest (`more_narrow`): the CSS container query `q-tl-fold` decides it.
BUBBLES_MAX: Final = 4
NARROW_REM: Final = 10
#: The live line once folded (§3); unfolding says nothing.
FOLD_LINE: Final = "Lo que ve la IA quedó en una fila. La IA lo sigue usando igual."
#: The toggle's accessible names (§3), built here so a phone and a desktop read the same.
#: Deivid after the live test (2026-11-30): folded, ONE short row under each AI part, as
#: long as the part — each its own button, named with its part.
TOGGLE_OPEN_NAME: Final = timeline_vm.REF_TOGGLE_OPEN_NAME
TOGGLE_FOLDED_NAME: Final = "Para la IA en la parte con IA {n}: {summary}. {warn}Ver más"
#: Decided here (not specified): the references under no AI part keep a short row of their
#: own, over their seconds, dashed in amber — so they are never lost while folded.
TOGGLE_OFF_NAME: Final = "Para la IA, debajo de ninguna parte con IA: {summary}. {warn}Ver más"
#: Each short row's fixed id: its part's number, or its place among the rows under no part
#: (no user data). Folding asks the focus on the row of the part at the playhead.
ROW_ID: Final = "q-tl-refs-part-{n}"
OFF_ROW_ID: Final = "q-tl-refs-off-{n}"
#: Despliegue por parte (Deivid, 2026-11-30): what is unfolded is kept by a stable key of
#: the part — its block id (never its number) — and the rows under no part are one more
#: «part» with this fixed key.
OFF_KEY: Final = "sin-parte"
#: An unfolded part's short row: «Ver menos», which folds that part again.
LESS_PART_NAME: Final = "Ver menos de la parte con IA {n}"
LESS_OFF_NAME: Final = "Ver menos de lo que no está debajo de ninguna parte"
#: The header while some part is folded: it unfolds them all.
TOGGLE_MORE_NAME: Final = timeline_vm.REF_TOGGLE_MORE_NAME
TOGGLE_ONE_WARN: Final = "Aviso: {warn}. "
TOGGLE_WARNS: Final = "{warn}. "
#: The warnings in the folded row (§3): short on a phone, whole from 52rem up.
OVER_SHORT: Final = ("Sobra {n} {noun}", "Sobran {n} {noun}")
OVER_LONG: Final = "{short} en la parte con IA {part}"
OFF_SHORT: Final = ("{n} {noun} no se usa", "{n} {noun} no se usan")
UNUSED_LONG: Final = "{what} no está debajo de ninguna parte con IA"
IGNORED_LONG: Final = "{what} no se usa: la parte con IA {part} es «{mode}»"
IGNORED_SHORT: Final = "{what} no se usa"
WARNS_SHORT: Final = "{n} avisos"
WARNS_LONG: Final = "{n} avisos: {list}"
#: The balloon over an AI part dragged with the group folded (§3); `{hora}` is filled by
#: `assets/timeline-drag.js` with where the part lands.
TRAVEL_BALLOON: Final = "{hora} · sus referencias van con ella"
#: A drop with the group folded that left references in their seconds (§3).
STAYED_FOLDED_ONE: Final = (
    "Una referencia no se movió porque estaba debajo de varias partes con IA. Toca «Para "
    "la IA» para revisarla."
)
STAYED_FOLDED_MANY: Final = (
    "{n} referencias no se movieron porque estaban debajo de varias partes con IA. Toca "
    "«Para la IA» para revisarlas."
)
#: A part's way changed and one of its videos or audios is no longer used (§3).
MODE_IGNORED_LINE: Final = "Ahora {what}."
#: The cap card's way to the part (signed mockup 04): it unfolds the group and chooses
#: the part. Its videos' and audios' words follow the photos' (not in the mockups).
SEE_PART: Final[Mapping[str, str]] = {
    "photo": "Ver las fotos de esta parte",
    "video": "Ver los videos de esta parte",
    "audio": "Ver los audios de esta parte",
}
#: …and its accessible name, which names the part (UX review: never two alike).
SEE_PART_NAME: Final[Mapping[str, str]] = {
    "photo": "Ver las fotos de la parte con IA {n}",
    "video": "Ver los videos de la parte con IA {n}",
    "audio": "Ver los audios de la parte con IA {n}",
}


def focus_script(element_id: str) -> str:
    """The focus on `element_id` as soon as it is drawn (folding swaps the header for the
    short rows and back: the button the owner pressed is gone, so the focus is asked on
    the new one by its fixed id), trying each frame for up to ~1 s."""
    target = json.dumps(element_id)
    return (
        "(function go(left) {"
        f" var el = document.getElementById({target});"
        " if (el) { if (document.activeElement !== el) el.focus({preventScroll: true});"
        " return; }"
        " if (left > 0) window.requestAnimationFrame(function () { go(left - 1); });"
        " })(60);"
    )


#: The folded row's «Agregar» («Sin referencias todavía · Agregar», `ui.timeline`).
FOLD_ADD_SELECTOR: Final = ".q-tl__ref-fold-add"


def last_removed_focus_script(following: str | None) -> str:
    """The last reference removed (mockup 06): the focus on «Agregar» of the row «Sin
    referencias todavía» once it is drawn; if it never shows (the group went away), the
    focus goes where it went before — `window.__qTimeline.focusAfter(following)`, or
    nowhere when `following` is None (that path moved no focus)."""
    selector = json.dumps(FOLD_ADD_SELECTOR)
    fallback = (
        f" window.__qTimeline && window.__qTimeline.focusAfter({json.dumps(following)});"
        if following is not None
        else ""
    )
    return (
        "(function go(left) {"
        f" var el = document.querySelector({selector});"
        " if (el && !el.disabled) { el.focus({preventScroll: true}); return; }"
        " if (left > 0) { window.requestAnimationFrame(function () { go(left - 1); }); return; }"
        f"{fallback}"
        " })(60);"
    )


def _mode_names() -> Mapping[str, str]:
    from . import ai_block_vm  # noqa: PLC0415 — the badge's words, one place

    return ai_block_vm.MODE_SHORT


def _and(words: Sequence[str]) -> str:
    """«a», «a y b», «a, b y c»."""
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} y {words[-1]}"


def _count_words(counts: Mapping[str, int]) -> str:
    """«9 fotos, 2 videos y 1 audio» (kinds in the tracks' order, none with 0)."""
    return _and(
        [
            f"{counts[k]} {NOUNS[k][0] if counts[k] == 1 else NOUNS[k][1]}"
            for k in KINDS
            if counts.get(k)
        ]
    )


def _units(
    items: Sequence[Mapping[str, Any]],
    used: Set[str] | Sequence[str],
    thumbs: Mapping[str, str],
) -> list[dict[str, str]]:
    """Every reference the AI looks at, one by one — a product's block counts each photo
    (as the cap does) — as bubbles: what is not used first, then photos, videos and audios
    (the tracks' order), each kind by where it starts (§2.3)."""
    kind_at = {k: n for n, k in enumerate(KINDS)}
    ordered = sorted(
        items,
        key=lambda i: (
            str(i["uid"]) in used,
            kind_at.get(str(i.get("kind")), 9),
            _f(i.get("start")),
            int(i.get("row") or 0),
        ),
    )
    out: list[dict[str, str]] = []
    for item in ordered:
        kind = str(item["kind"])
        off = "" if str(item["uid"]) in used else "1"
        # m-25143472: «De Inspiración» / «De Pinterest» go with the bubble (`data-origin`)
        origin = foreign_origin(item)
        for key in item.get("keys") or ():
            out.append(
                {
                    "key": str(key),
                    "kind": kind,
                    "off": off,
                    "thumb": "" if kind == "audio" else str(thumbs.get(str(key), "")),
                    "origin": origin,
                }
            )
    return out


def _origin_count_words(units: Sequence[Mapping[str, str]]) -> str:
    """m-25143472: «, 2 de Inspiración y 1 de Pinterest» for a folded row's name ("" when
    none only guides the AI)."""
    words = [
        f"{count} {ORIGIN_TAGS[origin][:1].lower()}{ORIGIN_TAGS[origin][1:]}"
        for origin in ("stock", "pinterest")
        if (count := sum(1 for u in units if u.get("origin") == origin))
    ]
    return f", {_and(words)}" if words else ""


def _capped(units: Sequence[Mapping[str, str]], most: int) -> tuple[list[dict[str, str]], str]:
    """Up to `most` bubbles, or `most - 1` and the count of the rest («+N»'s N; "" = none)."""
    if len(units) <= most:
        return [dict(u) for u in units], ""
    shown_u = [dict(u) for u in units[: most - 1]]
    return shown_u, str(len(units) - len(shown_u))


def _count_of(units: Sequence[Mapping[str, str]], off: bool, kind: str) -> int:
    return sum(1 for u in units if u["kind"] == kind and (u["off"] == "1") == off)


def _row_warnings(
    units: Sequence[Mapping[str, str]],
    off_items: Sequence[Mapping[str, Any]],
    part: Mapping[str, Any] | None,
    numbers: Mapping[str, int],
) -> list[tuple[str, str, str]]:
    """Each warning of one short row as (short, whole, in a list): its part over a cap —
    «Sobra 1 foto» / «Sobra 1 foto en la parte con IA 1» —, and per kind what the AI does
    not use there — «1 video no se usa» / «El video de referencia 1 no se usa: la parte
    con IA 2 es «Igual al original»» (a row under no part: «… no está debajo de ninguna
    parte con IA»)."""
    out: list[tuple[str, str, str]] = []
    for kind in KINDS:
        cap = ((part or {}).get("over") or {}).get(kind)
        if not cap:
            continue
        extra = max(int(((part or {}).get("counts") or {}).get(kind, 0)) - int(cap), 1)
        short = OVER_SHORT[extra != 1].format(
            n=extra, noun=NOUNS[kind][0] if extra == 1 else NOUNS[kind][1]
        )
        whole = OVER_LONG.format(short=short, part=(part or {})["n"])
        out.append((short, whole, lower_label(whole)))
    mode = _mode_names().get(str((part or {}).get("mode") or ""), "") if part else ""
    for kind in KINDS:
        count = _count_of(units, True, kind)
        if not count:
            continue
        short = OFF_SHORT[count != 1].format(
            n=count, noun=NOUNS[kind][0] if count == 1 else NOUNS[kind][1]
        )
        whole = short
        mine = [i for i in off_items if i.get("kind") == kind]
        if count == 1 and len(mine) == 1 and mine[0].get("origin") != "product":
            what, _plural = subject(mine[0], numbers)
            what = what[:1].upper() + what[1:]
            if part is None:
                whole = UNUSED_LONG.format(what=what)
            elif mode:
                whole = IGNORED_LONG.format(what=what, part=part["n"], mode=mode)
        out.append((short, whole, short))
    return out


def _fold_row(
    mine: Sequence[Mapping[str, Any]],
    used: Set[str],
    thumbs: Mapping[str, str],
    numbers: Mapping[str, int],
    *,
    part: Mapping[str, Any] | None,
    span: Mapping[str, Any] | None,
    start: float,
    end: float,
    off_n: int = 0,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """One short row: its words, names and place, and its bubbles."""
    units = _units(mine, used, thumbs)
    bubbles, more = _capped(units, BUBBLES_MAX)
    counts = {k: sum(1 for u in units if u["kind"] == k) for k in KINDS}
    summary = _count_words(counts)
    off_items = [i for i in mine if str(i["uid"]) not in used]
    warns = _row_warnings(units, off_items, part, numbers)
    if not warns:
        warn_short = warn_long = name_warn = ""
    elif len(warns) == 1:
        warn_short, warn_long = warns[0][0], warns[0][1]
        name_warn = TOGGLE_ONE_WARN.format(warn=lower_label(warn_long))
    else:
        warn_short = WARNS_SHORT.format(n=len(warns))
        warn_long = WARNS_LONG.format(n=len(warns), list=_and([w[2] for w in warns]))
        name_warn = TOGGLE_WARNS.format(warn=warn_long)
    # m-25143472: the name also says which only guide the AI («…: 3 fotos, 2 de Inspiración»)
    spoken = summary + _origin_count_words(units)
    if span is not None:
        n = str(span["n"])
        row_id = ROW_ID.format(n=n)
        name = TOGGLE_FOLDED_NAME.format(n=n, summary=spoken, warn=name_warn)
    else:
        n = ""
        row_id = OFF_ROW_ID.format(n=off_n)
        name = TOGGLE_OFF_NAME.format(summary=spoken, warn=name_warn)
    row = {
        "id": row_id,
        # the AI part it slides with while that part is dragged ("" = none)
        "part": str(span["id"]) if span is not None else "",
        "n": n,
        "start": timeline_vm.exact(start),
        "length": timeline_vm.exact(max(end - start, 0.0)),
        "more": more,
        # a narrow row: one bubble and «+N» of all the rest
        "more_narrow": str(len(units) - 1) if len(units) > 1 else "",
        "summary": summary,
        "warn_short": warn_short,
        "warn_long": warn_long,
        "name": name,
        "off": "" if span is not None else "1",
        "balloon": TRAVEL_BALLOON if span is not None else "",
        # despliegue por parte: its stable key, its «Ver menos» name, whether it is
        # unfolded (filled by the screen) and the references it holds
        "key": str(span["id"]) if span is not None else OFF_KEY,
        "less_name": LESS_PART_NAME.format(n=n) if span is not None else LESS_OFF_NAME,
        "open": "",
        "uids": "\n".join(dict.fromkeys(str(i["uid"]) for i in mine)),
    }
    return row, bubbles


def open_uids(rows: Sequence[Mapping[str, str]], keys: Set[str] | Sequence[str]) -> set[str]:
    """The references of the parts unfolded (`keys`): what the unfolded rows show."""
    wanted = set(keys)
    return {u for r in rows if r.get("key") in wanted for u in str(r.get("uids") or "").split()}


def keys_of(rows: Sequence[Mapping[str, str]], uid: str) -> list[str]:
    """The parts (keys) a reference is folded into."""
    return list(dict.fromkeys(r["key"] for r in rows if uid in str(r.get("uids") or "").split()))


def first_ref(ref_rows: Sequence[Mapping[str, str]], uids: Set[str]) -> str:
    """The first reference of an unfolded part — the top-most row (photos, videos, audios
    and each kind's rows in order), then the left-most — or "" when it has none shown."""
    order = {kind: n for n, kind in enumerate(TL_KINDS.values())}
    mine = [r for r in ref_rows if uid_of(str(r["id"])) in uids]
    if not mine:
        return ""
    best = min(
        mine,
        key=lambda r: (
            order.get(str(r.get("kind")), 9),
            int(r.get("lane") or 0),
            float(r.get("start") or 0),
        ),
    )
    return str(best["id"])


def focus_ref_script(block_id: str, fallback_id: str) -> str:
    """The focus on a reference block (`data-tl-id`) once it is drawn, else on
    `fallback_id` (an unfolded part's «Ver menos»)."""
    selector = json.dumps(f'[data-tl-block][data-tl-id="{block_id}"]')
    fallback = json.dumps(fallback_id)
    return (
        "(function go(left) {"
        f" var el = document.querySelector({selector});"
        " if (el) { el.focus({preventScroll: true}); return; }"
        " if (left > 0) { window.requestAnimationFrame(function () { go(left - 1); }); return; }"
        f" var f = document.getElementById({fallback}); if (f) f.focus({{preventScroll: true}});"
        " })(60);"
    )


def fold_rows(
    items: Sequence[Mapping[str, Any]],
    the_plan: Mapping[str, Any],
    total: float,
    *,
    thumbs: Mapping[str, str] | None = None,
    spans: Sequence[Mapping[str, Any]] = (),
) -> tuple[list[dict[str, str]], list[list[dict[str, str]]]]:
    """The folded group (Deivid after the live test, 2026-11-30): ONE short row under
    each AI part that takes something, as long as the part (``start``/``length``, the
    blocks' `--b-start`/`--b-len`) — what applies to it (the product's block counted in
    each part it is under, photo by photo), what it does not use first and dashed —, and
    (decided here) a row of its own over the seconds of the references under no AI part,
    amber and dashed. Returns the rows (``id``, ``part``, ``n``, ``start``, ``length``,
    ``more``, ``more_narrow``, ``summary``, ``warn_short``, ``warn_long``, ``name``,
    ``off``, ``balloon``, ``room`` — the seconds up to the next row or the video's end)
    and, in the same order, each row's bubbles."""
    thumbs = thumbs or {}
    live = shown(restack(items, total), total)
    numbers = _numbers(live)
    by_entry = {int(p["entry"]): p for p in the_plan.get("parts") or ()}
    ignored = the_plan.get("ignored") or {}
    seen = set((the_plan.get("used_by") or {}).keys()) | set(ignored.keys())
    rows: list[dict[str, str]] = []
    bubbles: list[list[dict[str, str]]] = []
    for span in spans:
        part = by_entry.get(int(span["entry"]))
        n = int(span["n"])
        uses = {
            str(uid) for kind in KINDS for uid in ((part or {}).get("uses") or {}).get(kind, ())
        }
        off_here = {str(uid) for uid, ns in ignored.items() if n in ns and uid not in uses}
        mine = [i for i in live if str(i["uid"]) in uses | off_here]
        if not mine:
            continue
        row, bub = _fold_row(
            mine,
            uses,
            thumbs,
            numbers,
            part=part or {"n": n},
            span=span,
            start=float(span["start"]),
            end=float(span["end"]),
        )
        rows.append(row)
        bubbles.append(bub)
    # the references under no AI part: one row per run of them that overlap in time
    loose = sorted(
        (i for i in live if str(i["uid"]) not in seen), key=lambda i: (_f(i["start"]), i["uid"])
    )
    runs: list[list[Mapping[str, Any]]] = []
    for item in loose:
        if runs and _f(item["start"]) < max(_f(i["end"]) for i in runs[-1]) - 1e-6:
            runs[-1].append(item)
        else:
            runs.append([item])
    for k, run in enumerate(runs, start=1):
        row, bub = _fold_row(
            run,
            set(),
            thumbs,
            numbers,
            part=None,
            span=None,
            start=min(_f(i["start"]) for i in run),
            end=max(_f(i["end"]) for i in run),
            off_n=k,
        )
        rows.append(row)
        bubbles.append(bub)
    # code review: each row's room — the seconds up to the next row (a part's or one under
    # no part) or to the video's end, `--b-room`. The CSS draws a row
    # `min(max(its length, 44px), its room)`, so a short part on a long video (30 px on a
    # desktop) never covers the row after it
    starts = sorted(float(r["start"]) for r in rows)
    for row in rows:
        a = float(row["start"])
        after = [s for s in starts if s > a + 1e-6]
        end = min(after) if after else max(float(total), a + float(row["length"]))
        row["room"] = timeline_vm.exact(max(end - a, 0.0))
    return rows, bubbles


def fold_focus_id(rows: Sequence[Mapping[str, str]], playhead: float) -> str:
    """Folding: the focus on the short row of the part at the playhead, else the first."""
    t = float(playhead)
    for row in rows:
        a = float(row["start"])
        if row.get("part") and a - 1e-6 <= t < a + float(row["length"]) - 1e-6:
            return row["id"]
    return rows[0]["id"] if rows else TOGGLE_ID


def stayed_folded_line(count: int) -> str:
    """The drop's words for the references that stayed, with the group folded (§3)."""
    if count <= 1:
        return STAYED_FOLDED_ONE
    return STAYED_FOLDED_MANY.format(n=count)


def mode_ignored_line(
    items: Sequence[Mapping[str, Any]],
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    total: float,
    *,
    short: bool = False,
) -> str:
    """A part's way changed: the one video or audio of it that is no longer used, said
    (§3, «Ahora el video de referencia 1 no se usa: la parte con IA 2 es «Igual al
    original».»); "" when none or several (each shows on its block). `short`: after the
    mode's own line («Cambiaste cómo se hace la parte con IA 2: «Igual al original».»),
    without saying the way again — «Ahora el video de referencia 1 no se usa.» (UX review)."""
    was = before.get("ignored") or {}
    now = after.get("ignored") or {}
    used = set((after.get("used_by") or {}).keys())
    fresh = [
        uid for uid, parts in now.items() if uid not in used and set(parts) - set(was.get(uid, ()))
    ]
    if len(fresh) != 1:
        return ""
    live = shown(items, total)
    item = next((i for i in live if str(i["uid"]) == fresh[0]), None)
    if item is None or item.get("origin") == "product":
        return ""
    numbers = _numbers(live)
    what, _plural = subject(item, numbers)
    part = list(now[fresh[0]])[0]
    modes = {int(p["n"]): str(p.get("mode") or "") for p in after.get("parts") or ()}
    mode = _mode_names().get(modes.get(int(part), ""), "")
    if not mode:
        return ""
    if short:
        return MODE_IGNORED_LINE.format(what=IGNORED_SHORT.format(what=what))
    return MODE_IGNORED_LINE.format(what=IGNORED_LONG.format(what=what, part=part, mode=mode))


def over_cards(
    the_plan: Mapping[str, Any], spans: Sequence[Mapping[str, Any]]
) -> list[dict[str, str]]:
    """`over_lines` with the way to each part: ``text``, ``part`` (its block id), ``n``
    (its number), ``see`` («Ver las fotos de esta parte») and ``see_name`` — the button's
    own name, so two cards never have two buttons named alike («Ver las fotos de la parte
    con IA 1», UX review)."""
    ids = {int(s["entry"]): str(s["id"]) for s in spans}
    out = []
    for part in the_plan.get("parts") or ():
        for kind in KINDS:
            cap = (part.get("over") or {}).get(kind)
            if cap:
                out.append(
                    {
                        "text": cap_card(kind, int(part["n"]), int(part["counts"][kind]), int(cap)),
                        "part": ids.get(int(part["entry"]), ""),
                        "n": str(part["n"]),
                        "see": SEE_PART[kind],
                        "see_name": SEE_PART_NAME[kind].format(n=part["n"]),
                    }
                )
    return out


# ---------------------------------------------------------------------------------------
# m-25143472 (PR A): the new sources of «Mostrar a la IA», several at once, where each
# one came from, and «Pasar a referencias». Words: docs/mockups/fuentes-referencias §3.
# ---------------------------------------------------------------------------------------

#: The origins that name their source (`source_id`; `gallery` may leave it out).
SOURCED: Final = frozenset({"piece", "gallery", "stock", "pinterest"})
#: P8=A: the only sources a reference's tag names, besides «De tu producto».
ORIGIN_TAGS: Final[Mapping[str, str]] = {"stock": "De Inspiración", "pinterest": "De Pinterest"}
FOREIGN_WORDS: Final[Mapping[str, str]] = {"stock": "Inspiración", "pinterest": "Pinterest"}
FOREIGN_PANEL: Final = (
    "Es de {source}: solo sirve para guiar a la IA, por eso no puede ir en tu video."
)

# -- the sources, in their signed order (§2.2) and by kind (§2.3) ----------------------

SRC_PRODUCTS: Final = "products"
SRC_PHONE: Final = "phone"
SRC_PIECES: Final = "pieces"
SRC_GALLERY: Final = "gallery"
SRC_STOCK: Final = "stock"
SRC_PINTEREST: Final = "pinterest"
SOURCES: Final = (SRC_PRODUCTS, SRC_PHONE, SRC_PIECES, SRC_GALLERY, SRC_STOCK, SRC_PINTEREST)
SOURCES_LABEL: Final = "¿De dónde?"
SOURCE_TITLES: Final[Mapping[str, str]] = {
    SRC_PRODUCTS: "De tus productos",
    SRC_PHONE: "De tu dispositivo",
    SRC_PIECES: "De tus publicaciones",
    SRC_GALLERY: "De tu Galería",
    SRC_STOCK: "Inspiración gratis",
    SRC_PINTEREST: "De Pinterest",
}
#: Each source's line, by kind — a kind without a source's line does not offer it. Audio
#: offers «De tu dispositivo» and, PR B (P3=B), «De tus publicaciones»: the sound of the
#: videos already created in Qualify.
SOURCE_LINES: Final[Mapping[str, Mapping[str, str]]] = {
    "photo": {
        SRC_PRODUCTS: "Las fotos de tu catálogo",
        SRC_PHONE: "Sube fotos que tengas a mano",
        SRC_PIECES: "Lo que ya creaste en Qualify",
        SRC_GALLERY: "Las fotos de tu negocio que guardaste",
        SRC_STOCK: "Fotos gratis, sin personas. Solo para guiar a la IA",
        SRC_PINTEREST: "Las ideas de tus tableros. Solo para guiar a la IA",
    },
    "video": {
        SRC_PRODUCTS: "Los videos de tu catálogo",
        SRC_PHONE: "Sube videos de 2 a 15 s",
        SRC_PIECES: "Los videos que ya creaste en Qualify",
        SRC_GALLERY: "Los videos de tu negocio que guardaste",
        SRC_STOCK: "Videos gratis de hasta 15 s. Solo para guiar a la IA",
    },
    "audio": {
        SRC_PHONE: "Sube una música o un sonido",
        SRC_PIECES: "El sonido de los videos que ya creaste",
    },
}
SOURCE_ICONS: Final[Mapping[str, str]] = {
    SRC_PRODUCTS: "package",
    SRC_PHONE: "upload",
    SRC_PIECES: "layout-grid",
    SRC_GALLERY: "images",
    SRC_STOCK: "sparkles",
    SRC_PINTEREST: "pin",
}
#: §2.9: the Pixabay credit, always under the results.
STOCK_CREDIT: Final = ("Fotos gratis de Pixabay", "Videos gratis de Pixabay")
STOCK_CREDIT_URL: Final = "https://pixabay.com/"
#: The sources that only guide the AI: their icon goes in iris (§2.1).
GUIDE_SOURCES: Final = frozenset({SRC_STOCK, SRC_PINTEREST})
#: The picker targets the reused selectors take for the tracks (`CreativeState._pick`).
PICK_TARGETS: Final[Mapping[str, str]] = {"photo": "ref_photo", "video": "ref_video"}
KIND_OF_TARGET: Final[Mapping[str, str]] = {t: k for k, t in PICK_TARGETS.items()}
#: Where each picker source comes from, as the item's `origin`.
ORIGIN_OF_SOURCE: Final[Mapping[str, str]] = {
    "catalog": "owner",
    "upload": "owner",
    "pieces": "piece",
    "gallery": "gallery",
    "inspiration": "stock",
    "pinterest": "pinterest",
}


def sources_for(kind: str, *, product_videos: bool = True) -> list[str]:
    """§2.3: the sources a kind offers — a photo the six, a video five (no Pinterest:
    a Pin is an image; «De tus productos» only when a product has a video), an audio
    «De tu dispositivo» and «De tus publicaciones» (the sound of the pieces, PR B)."""
    lines = SOURCE_LINES.get(kind, {})
    out = [s for s in SOURCES if s in lines]
    if kind == "video" and not product_videos:
        out = [s for s in out if s != SRC_PRODUCTS]
    return out


def open_source(kind: str, last: str, *, has_catalog: bool, product_videos: bool = True) -> str:
    """§2.4: the source that opens by itself — the last one used, when the kind offers
    it; else «De tus productos» (or «De tu dispositivo» without a catalog), else the first."""
    offered = sources_for(kind, product_videos=product_videos)
    if last in offered:
        return last
    first = SRC_PRODUCTS if has_catalog else SRC_PHONE
    return first if first in offered else offered[0]


# -- several at once, up to the cap (P2=B) ---------------------------------------------

WHERE_MANY: Final = (
    "Van debajo de la parte con IA {n}, donde está el cabezal, y duran lo mismo. La IA las "
    "mira para hacer esa parte; no salen en tu video."
)
ONLY_AI_NOTE: Final = "Solo para guiar a la IA: no van dentro de tu video."
FOOT_NONE: Final = "Elige una o varias. Caben {m} {noun} más en la parte con IA {n}."
FOOT_ROOM: Final = "{chosen}. Caben {m} {noun} más en la parte con IA {n}."
FOOT_FULL: Final = "{chosen}. Ya no caben más en esta parte."
ADD_NONE: Final = "Agregar"
ADD_MANY: Final = "Agregar {count} {noun}"
CAP_REACHED: Final[Mapping[str, str]] = {
    "photo": (
        "Llegaste a {cap} fotos, el máximo para la parte con IA {n}. Para cambiar una, toca "
        "una elegida y suéltala."
    ),
    "video": (
        "Llegaste a {cap} videos, el máximo para la parte con IA {n}. Para cambiar uno, toca "
        "uno elegido y suéltalo."
    ),
    "audio": (
        "Llegaste a {cap} audios, el máximo para la parte con IA {n}. Para cambiar uno, toca "
        "uno elegido y suéltalo."
    ),
}
RELEASED: Final[Mapping[str, tuple[str, str]]] = {
    "photo": ("la foto", "las {count} fotos"),
    "video": ("el video", "los {count} videos"),
    "audio": ("el audio", "los {count} audios"),
}
RELEASED_LINE: Final = "Soltamos {what} que habías elegido."
CHOSEN_NAME: Final = "{name}, {chosen}, número {k}"
ALREADY_HERE: Final = "Ya está"
#: UX review: a file already under the part — its tile's name and the tab's note.
ALREADY_HERE_NAME: Final = ", ya está debajo de esta parte"
ALREADY_HERE_LINE: Final[Mapping[str, str]] = {
    "photo": "Esa foto ya está debajo de la parte con IA {n}.",
    "video": "Ese video ya está debajo de la parte con IA {n}.",
    "audio": "Ese audio ya está debajo de la parte con IA {n}.",
}
#: UX review: «De tu dispositivo» takes several files at once.
UPLOAD_MANY_LABELS: Final[Mapping[str, str]] = {
    "photo": "Subir fotos",
    "video": "Subir videos",
    "audio": "Subir audios",
}
#: UX review (opcional 4): a block of «Fotos y videos» that only guides the AI names it.
NFV_LABEL: Final = "{label} · {source}"
NFV_NAME: Final = ", es de {source} y no puede ir en tu video"
ADDED_MANY_LINE: Final = "Agregaste {count} {noun} de referencia a la parte con IA {n}."


def _chosen_word(kind: str, count: int) -> str:
    """«elegida(s)» for photos, «elegido(s)» for videos and audios (§3)."""
    word = "elegida" if kind == "photo" else "elegido"
    return word if count == 1 else f"{word}s"


def held_keys(
    items: Sequence[Mapping[str, Any]], span: Mapping[str, Any], kind: str, total: float
) -> set[str]:
    """The files of `kind` already under the AI part `span` (the contract's rule: more
    than `REFERENCE_OVERLAP_MIN_S` of overlap), each key ONCE — the same file twice under
    a part counts once, as `plan_references` counts it."""
    lo, hi = float(span["start"]), float(span["end"])
    return {
        str(key)
        for item in shown(items, total)
        if item.get("kind") == kind and applies(item["start"], item["end"], lo, hi)
        for key in item.get("keys") or ()
    }


def room_left(
    items: Sequence[Mapping[str, Any]],
    span: Mapping[str, Any],
    kind: str,
    total: float,
    cap: int | None,
) -> int:
    """How many more files of `kind` fit under the AI part `span`: the active model's
    cap (`reference_caps`, never a number written here) less what is already under it
    (`held_keys`), and never past the brief's 40 references."""
    under = len(held_keys(items, span, kind, total))
    everything = sum(len(i.get("keys") or ()) for i in items)
    limit = int(cap) if cap else REFERENCES_MAX
    return max(min(limit - under, REFERENCES_MAX - everything), 0)


def pending_of(pending: Sequence[Mapping[str, Any]], kind: str) -> list[dict[str, Any]]:
    """What is chosen of `kind`, in the order it was chosen (its numbers)."""
    return [dict(p) for p in pending if p.get("kind") == kind]


def toggle_pending(
    pending: Sequence[Mapping[str, Any]],
    pick: Mapping[str, Any],
    *,
    room: int,
    held: Set[str] = frozenset(),
) -> tuple[list[dict[str, Any]], str]:
    """A tap on a file: chosen → let go (the numbers after it close up); not chosen →
    chosen last, unless it is already under the part ("held": «Ya está») or the part is
    full ("cap"). Returns the new list and why it did not go in ("" = it did)."""
    key, kind = str(pick.get("key") or ""), str(pick.get("kind") or "")
    current = [dict(p) for p in pending]
    if any(p.get("key") == key and p.get("kind") == kind for p in current):
        return [p for p in current if not (p.get("key") == key and p.get("kind") == kind)], ""
    if not key or kind not in KINDS:
        return current, ""
    if key in held:
        return current, "held"
    if len(pending_of(current, kind)) >= room:
        return current, "cap"
    return [*current, dict(pick)], ""


def pending_numbers(pending: Sequence[Mapping[str, Any]], kind: str) -> dict[str, str]:
    """Each chosen file's number («1», «2»…) — the disc of `choice_card_number`."""
    return {str(p["key"]): str(n) for n, p in enumerate(pending_of(pending, kind), start=1)}


def keep_kind(pending: Sequence[Mapping[str, Any]], kind: str) -> tuple[list[dict[str, Any]], str]:
    """Changing the kind lets go what was chosen of another kind, and says so (§2.5:
    «Soltamos las 2 fotos que habías elegido.»); changing the source keeps it all."""
    gone = [p for p in pending if p.get("kind") != kind]
    if not gone:
        return [dict(p) for p in pending], ""
    old = str(gone[0].get("kind") or "photo")
    one, many = RELEASED[old]
    what = one if len(gone) == 1 else many.format(count=len(gone))
    return [dict(p) for p in pending if p.get("kind") == kind], RELEASED_LINE.format(what=what)


def foot_line(kind: str, count: int, left: int, n: int, cap: int) -> str:
    """The foot's live line (`role="status"`): what is chosen and how much more fits
    under the part — or, nothing chosen and the part already full when the tab opened,
    the signed «La parte con IA 1 ya tiene 9 fotos…»."""
    noun = NOUNS[kind][1]
    more = left - count
    if count <= 0:
        if left <= 0:
            return cap_full(kind, n, cap)
        return FOOT_NONE.format(m=left, noun=noun, n=n)
    chosen = (
        f"1 {NOUNS[kind][0]} {_chosen_word(kind, 1)}"
        if count == 1
        else f"{count} {noun} {_chosen_word(kind, count)}"
    )
    if more <= 0:
        return FOOT_FULL.format(chosen=chosen)
    return FOOT_ROOM.format(chosen=chosen, m=more, noun=noun, n=n)


def foot_button(kind: str, count: int) -> str:
    """«Agregar» (off), «Agregar esta foto», «Agregar 3 fotos»."""
    if count <= 0:
        return ADD_NONE
    if count == 1:
        return PICK_LABEL[kind]
    return ADD_MANY.format(count=count, noun=NOUNS[kind][1])


def cap_reached_line(kind: str, cap: int, n: int) -> str:
    return CAP_REACHED[kind].format(cap=cap, n=n)


def chosen_label(kind: str, name: str, k: int) -> str:
    """A chosen file's accessible name: «Combo Vecino, elegida, número 2»."""
    return CHOSEN_NAME.format(name=name, chosen=_chosen_word(kind, 1), k=k)


def added_many_line(kind: str, count: int, n: int) -> str:
    """«Agregaste 3 fotos de referencia a la parte con IA 1.»; one, the signed line."""
    if count == 1:
        return added_line(kind, n)
    return ADDED_MANY_LINE.format(count=count, noun=NOUNS[kind][1], n=n)


def add_pending(
    items: Sequence[Mapping[str, Any]],
    pending: Sequence[Mapping[str, Any]],
    kind: str,
    span: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    """«Agregar N fotos»: one block per chosen file, as long as the AI part `span`, in
    the order of their numbers — each on the first row of its kind free there, so they
    stack one under the other (§2.5). Returns the items and the new uids."""
    out = [dict(i) for i in items]
    uids: list[str] = []
    for pick in pending_of(pending, kind):
        item = new_item(
            out,
            kind,
            [str(pick["key"])],
            float(span["start"]),
            float(span["end"]),
            origin=str(pick.get("origin") or "owner"),
            source_id=str(pick.get("source_id") or ""),
            name=str(pick.get("name") or ""),
        )
        item["source"] = str(pick.get("source") or "upload")
        out.append(item)
        uids.append(str(item["uid"]))
    return out, uids


# -- «De tus publicaciones»: one tile per publication, a carousel opens (P4=A) ----------

PIECES_NOTES: Final[Mapping[str, str]] = {
    "photo": "Solo las que tienen fotos. Los videos están en «Video».",
    "video": (
        "La IA mira videos de 2 a 15 s. Los más largos se ven apagados: córtalos primero en "
        "tu video."
    ),
}
PIECES_EMPTY: Final[Mapping[str, str]] = {
    "photo": "Aún no tienes publicaciones con fotos. Crea una y vuelve aquí.",
    # proposed (§3 names only the photos' empty state)
    "video": "Aún no tienes publicaciones con videos. Crea una y vuelve aquí.",
}
CAROUSEL_LINE: Final = "{name} · carrusel de {n} fotos"
CAROUSEL_HELP: Final = "Toca las que quieras. Cada foto cuenta por separado."
_PIECE_MEDIA: Final[Mapping[str, str]] = {"photo": "image", "video": "video"}


def piece_tiles(
    piece_items: Sequence[Mapping[str, Any]],
    kind: str,
    pending: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, str]]:
    """The publications with a file of `kind`, one tile each (its cover, how many files
    of that kind, `carousel` "1" when it opens to choose its photos one by one) — and
    `chosen`, how many of its files are chosen now."""
    media = _PIECE_MEDIA.get(kind, "")
    order: list[str] = []
    files: dict[str, list[Mapping[str, Any]]] = {}
    for item in piece_items:
        if item.get("media_type") != media or not item.get("key"):
            continue
        piece = str(item.get("piece") or item.get("key"))
        if piece not in files:
            order.append(piece)
            files[piece] = []
        files[piece].append(item)
    chosen = {str(p.get("key")) for p in pending_of(pending, kind)}
    tiles = []
    for piece in order:
        rows = sorted(files[piece], key=lambda i: int(i.get("position") or 0))
        cover = rows[0]
        tiles.append(
            {
                "piece": piece,
                "key": str(cover.get("key") or ""),
                "label": str(cover.get("label") or "Publicación"),
                "view": str(cover.get("view") or ""),
                "count": str(len(rows)),
                "carousel": "1" if len(rows) > 1 else "",
                "chosen": str(sum(1 for r in rows if str(r.get("key")) in chosen)),
            }
        )
    return tiles


def piece_files(
    piece_items: Sequence[Mapping[str, Any]], piece: str, kind: str
) -> list[dict[str, str]]:
    """A publication's files of `kind`, in its own order (a carousel opened)."""
    media = _PIECE_MEDIA.get(kind, "")
    rows = [
        i
        for i in piece_items
        if str(i.get("piece") or i.get("key")) == piece and i.get("media_type") == media
    ]
    rows.sort(key=lambda i: int(i.get("position") or 0))
    return [
        {"key": str(r.get("key") or ""), "view": str(r.get("view") or ""), "n": str(n)}
        for n, r in enumerate(rows, start=1)
        if r.get("key")
    ]


def carousel_line(name: str, count: int) -> str:
    return CAROUSEL_LINE.format(name=name or "Publicación", n=count)


# -- what only guides the AI, inside the video (P5, P7, P9) ----------------------------

#: The words of a block of «Fotos y videos» that only guides the AI (§3).
NFV_CARD_AI: Final[Mapping[str, str]] = {
    "photo": (
        "La foto {n} de «Fotos y videos» es de {source}: solo sirve para guiar a la IA y no "
        "puede ir dentro de tu video. Pásala a «Fotos de referencia» o cámbiala por una foto "
        "tuya."
    ),
    "video": (
        "El video {n} de «Fotos y videos» es de {source}: solo sirve para guiar a la IA y no "
        "puede ir dentro de tu video. Pásalo a «Videos de referencia» o cámbialo por un "
        "video tuyo."
    ),
}
NFV_CARD: Final[Mapping[str, str]] = {
    "photo": (
        "La foto {n} es de {source}: solo sirve para guiar a la IA y no puede ir dentro de "
        "tu video. Quítala o cámbiala por una foto tuya."
    ),
    "video": (
        "El video {n} es de {source}: solo sirve para guiar a la IA y no puede ir dentro de "
        "tu video. Quítalo o cámbialo por un video tuyo."
    ),
}
NFV_FOOT: Final[Mapping[str, str]] = {
    "photo": "La foto {n} es de {source} y no puede ir en tu video.",
    "video": "El video {n} es de {source} y no puede ir en tu video.",
}
NFV_PANEL: Final[Mapping[str, str]] = {
    "photo": (
        "Esta foto es de {source}: solo sirve para guiar a la IA y no puede ir dentro de tu video."
    ),
    # proposed: the video's form of the signed photo's words
    "video": (
        "Este video es de {source}: solo sirve para guiar a la IA y no puede ir dentro de tu video."
    ),
}
NFV_PANEL_NO_AI: Final[Mapping[str, str]] = {
    "photo": "Quítala o cámbiala por una foto tuya.",
    "video": "Quítalo o cámbialo por un video tuyo.",
}
NFV_NO_AI_HINT: Final[Mapping[str, str]] = {
    "photo": "Para que la IA la mire, primero agrega una parte con IA.",
    "video": "Para que la IA lo mire, primero agrega una parte con IA.",
}
MOVE_LABEL: Final = "Pasar a referencias"
MOVE_HELP: Final[Mapping[str, str]] = {
    "photo": (
        "La quita de tu video y la pone en «Fotos de referencia», debajo de la parte con IA "
        "{n}. Gratis."
    ),
    "video": (
        "Lo quita de tu video y lo pone en «Videos de referencia», debajo de la parte con IA "
        "{n}. Gratis."
    ),
}
SEE_BLOCK: Final[Mapping[str, str]] = {"photo": "Ver la foto {n}", "video": "Ver el video {n}"}
MOVED_LINE: Final[Mapping[str, str]] = {
    "photo": (
        "Pasamos la foto {n} a «Fotos de referencia», debajo de la parte con IA {m}. Ya no "
        "está en tu video: lo que venía después se corrió {s} s."
    ),
    "video": (
        "Pasamos el video {n} a «Videos de referencia», debajo de la parte con IA {m}. Ya no "
        "está en tu video: lo que venía después se corrió {s} s."
    ),
}
#: Proposed: a file the timeline never drew (a tile of «¿Con qué lo armamos?») moved.
MOVED_TILE_LINE: Final[Mapping[str, str]] = {
    "photo": (
        "Pasamos la foto de {source} a «Fotos de referencia», debajo de la parte con IA {m}."
    ),
    "video": (
        "Pasamos el video de {source} a «Videos de referencia», debajo de la parte con IA {m}."
    ),
}
TILE_ONLY_AI: Final = "{source}: solo para la IA"
#: P6=A: «Foto o video» with AI parts — the box at the end that leads to the tracks.
MEDIA_TO_REFS: Final = (
    "¿Buscas fotos de Inspiración o de Pinterest? Son solo para guiar a la IA: agrégalas en "
    "«Mostrar a la IA»."
)
MEDIA_TO_REFS_BUTTON: Final = "Ir a «Mostrar a la IA»"


def _pins_media(pin_keys: Set[str]) -> MediaInputs:
    """A `MediaInputs` holding only the Pins' image keys — what `not_for_video` reads —
    built without its validators (it is never sent anywhere)."""
    return MediaInputs.model_construct(
        source_pins=tuple(SourcePinProvenance.model_construct(image_key=k) for k in pin_keys)
    )


def guide_only(key: str, pin_keys: Set[str] = frozenset()) -> str:
    """m-25143472 (coordinator): whether a file only guides the AI, decided BY ITS KEY as
    the server decides it (`ai_parts.not_for_video`: a stock key, or a Pin's image named
    in `source_pins`) — "stock", "pinterest" or "" — whatever source the screen gave it:
    a stock copy marked `owner` is still stock."""
    if not key or not contract_ai.not_for_video(_pins_media(pin_keys), key):
        return ""
    return "stock" if is_stock_reference_key(key) else "pinterest"


def foreign_origin(item: Mapping[str, Any]) -> str:
    """A reference that only guides the AI: "stock" (a stock key, by its key), "pinterest"
    (a Pin's image) or ""."""
    keys = [str(k) for k in item.get("keys") or ()]
    if any(is_stock_reference_key(k) for k in keys):
        return "stock"
    return "pinterest" if item.get("origin") == "pinterest" else ""


def _origin_words(item: Mapping[str, Any]) -> str:
    """«, de Inspiración» in a reference's accessible name (its tag is hidden)."""
    tag = ORIGIN_TAGS.get(foreign_origin(item), "")
    return f", {tag[:1].lower()}{tag[1:]}" if tag else ""


def not_for_video_blocks(
    segments: Sequence[Mapping[str, Any]], pin_keys: Set[str] = frozenset()
) -> list[int]:
    """The blocks `j` of «Fotos y videos» the server refuses with `reference_not_for_video`
    (`segments[j].key`): the contract's own `not_for_video_problems`, never a copy of its
    rule. A block the type cannot read is judged alone (`not_for_video`)."""
    media = _pins_media(pin_keys)
    fields = set(SourceSegment.model_fields)
    try:
        typed = [
            SourceSegment.model_validate(
                {k: v for k, v in s.items() if k in fields and v is not None}
            )
            for s in segments
        ]
    except ValidationError:
        return [
            at
            for at, s in enumerate(segments)
            if s.get("kind") != AI_PART_KIND
            and contract_ai.not_for_video(media, str(s.get("key") or ""))
        ]
    out = []
    for problem in contract_ai.not_for_video_problems(media, typed):
        at = _segment_index(problem.field)
        if at is not None:
            out.append(at)
    return out


def _segment_index(field: str | None) -> int | None:
    head, _, rest = str(field or "").partition("[")
    number = rest.partition("]")[0]
    return int(number) if head == "segments" and number.isdigit() else None


def nfv_row(row: Mapping[str, str], source: str) -> dict[str, str]:
    """The amber block's label and accessible name name its source: «Foto 3 ·
    Inspiración», «…, es de Inspiración y no puede ir en tu video»."""
    words = FOREIGN_WORDS.get(source, "Inspiración")
    return {
        "label": NFV_LABEL.format(label=row.get("label", ""), source=words),
        "name": f"{row.get('name', '')}{NFV_NAME.format(source=words)}",
    }


def nfv_card(kind: str, n: int, source: str, *, ai_parts: bool) -> str:
    """P9=A: the card under the line for block `n` of «Fotos y videos» («La foto 3 de
    «Fotos y videos» es de Inspiración…»); without AI parts, the shorter one."""
    words = (NFV_CARD_AI if ai_parts else NFV_CARD)[_media_kind(kind)]
    return words.format(n=n, source=FOREIGN_WORDS.get(source, "Inspiración"))


def nfv_foot(kind: str, n: int, source: str, *, ai_parts: bool) -> str:
    """The same, short, beside «Siguiente» (without AI parts the card's own words)."""
    if not ai_parts:
        return nfv_card(kind, n, source, ai_parts=False)
    return NFV_FOOT[_media_kind(kind)].format(n=n, source=FOREIGN_WORDS.get(source, "Inspiración"))


def nfv_panel(kind: str, source: str, *, n_part: int) -> dict[str, str]:
    """The panel of a block of «Fotos y videos» that only guides the AI: what it is,
    and «Pasar a referencias» with where it lands (`n_part`, the nearest AI part); with
    no AI part (0), only how to fix it and that an AI part comes first."""
    kind = _media_kind(kind)
    what = NFV_PANEL[kind].format(source=FOREIGN_WORDS.get(source, "Inspiración"))
    if n_part <= 0:
        return {
            "text": f"{what} {NFV_PANEL_NO_AI[kind]}",
            "hint": NFV_NO_AI_HINT[kind],
            "move": "",
            "move_help": "",
        }
    return {
        "text": what,
        "hint": "",
        "move": "1",
        "move_help": MOVE_HELP[kind].format(n=n_part),
    }


def _media_kind(kind: str) -> str:
    return "video" if kind == "video" else "photo"


def nearest_span(
    spans: Sequence[Mapping[str, Any]], start: float, end: float
) -> Mapping[str, Any] | None:
    """P5=A: the AI part nearest a block over `start`…`end` — the one it overlaps most,
    else the one whose edge is closest (the earlier one on a tie)."""
    if not spans:
        return None
    a, b = float(start), float(end)

    def distance(s: Mapping[str, Any]) -> tuple[float, float, float]:
        lo, hi = float(s["start"]), float(s["end"])
        overlap = _overlap(a, b, lo, hi)
        gap = 0.0 if overlap > 0 else min(abs(lo - b), abs(a - hi))
        return (-overlap, gap, lo)

    return min(spans, key=distance)


def landing(span: Mapping[str, Any]) -> tuple[float, float]:
    """Where a block passed to the references lands (P5=A, mockup 03 B): under the AI
    part `span`, as long as the part — from a block of the video and from a tile alike."""
    return round(float(span["start"]), 2), round(float(span["end"]), 2)


def moved_origin(key: str, pins: Sequence[Mapping[str, Any]] = ()) -> tuple[str, str]:
    """The origin a file passed to the references takes, by its key: stock → its
    Pixabay digits; a Pin's image → the Pin's id; else the owner's."""
    if is_stock_reference_key(key):
        return "stock", stock_digits(key)
    pin = next((p for p in pins if str(p.get("image_key") or "") == key), None)
    if pin is not None and pin.get("pin_id"):
        return "pinterest", str(pin["pin_id"])
    return "owner", ""


def moved_line(kind: str, n: int, m: int, seconds: float) -> str:
    return MOVED_LINE[_media_kind(kind)].format(n=n, m=m, s=timeline_vm.amount(seconds))


# ---------------------------------------------------------------------------------------
# m-25143472 (PR B, P3=B): «Audio» · «De tus publicaciones» — the sound of each video the
# owner already created in Qualify. The rows are the server's (`creative_provider.
# load_piece_sounds`, every value text); this only turns them into what a row shows and
# says. Words: docs/mockups/fuentes-referencias/notas.md §2.6 and §3.
# ---------------------------------------------------------------------------------------

#: §3, «Publicaciones (Audio)»: under the list.
SOUNDS_NOTE: Final = (
    "Escucha antes de elegir. La IA sigue su música o su voz; las imágenes no se usan."
)
#: §3, «Audio vacío»: no video created yet (screen 2 G).
SOUNDS_EMPTY: Final = "Aún no tienes videos creados en Qualify."
SOUNDS_EMPTY_HELP: Final = (
    "Cuando crees uno con sonido, aparece aquí para que la IA lo siga. Mientras, puedes "
    "subir un audio desde tu dispositivo."
)
#: Proposed (#913): every video measured, none can be chosen, and not all for lack of
#: sound (some could not be checked, or are too short).
SOUNDS_NONE_USABLE: Final = (
    "Ninguno de tus videos creados tiene un sonido que la IA pueda usar. Sube un audio "
    "desde tu dispositivo."
)
#: Proposed: a row off because the part is full — its accessible name says it.
FULL_NAME: Final = ", ya no caben más audios en esta parte"
#: §2.6 / §3: videos, every one measured, none with sound.
SOUNDS_SILENT: Final = "Tus videos creados no tienen sonido. Sube un audio desde tu dispositivo."
#: A row's short state (§3: «Con sonido / Sonando… / Sin sonido»; the brief of PR B:
#: «Revisando su sonido…» while the server has not measured it yet).
SOUND_ON: Final = "Con sonido"
SOUND_OFF: Final = "Sin sonido"
SOUND_CHECKING: Final = "Revisando su sonido…"
#: Signed (§3): while its ▶ plays (shown by CSS, `.q-ref-sound__playing`).
SOUND_PLAYING: Final = "Sonando…"
#: Proposed (code review 11): a video still unmeasured after the list stopped changing.
SOUND_UNREADABLE: Final = "No pudimos revisar su sonido"
#: ▶'s names (§3).
SOUND_PLAY: Final = "Escuchar el sonido de {title}"
SOUND_PAUSE: Final = "Pausar el sonido de {title}"
#: Proposed: while the first list is read, and when it cannot be read.
SOUNDS_LOADING: Final = "Buscando tus videos…"
SOUNDS_FAILED: Final = (
    "No pudimos traer tus videos. Prueba de nuevo o sube un audio desde tu dispositivo."
)
SOUNDS_RETRY: Final = "Probar de nuevo"
#: UX review, option A (Deivid to confirm): the foot's second line, the seconds of sound
#: still free under the part (the status line above says how many audios fit).
SECONDS_LEFT: Final = "Quedan {s} segundos de sonido."
#: Proposed: «Agregar» while the sounds are being cut (it takes a few seconds).
ADDING_SOUNDS: Final = "Preparando el sonido…"
#: Proposed: a sound refused at «Agregar» (and, with several added, a shortened one)
#: names its video.
SOUND_REFUSED: Final = "{title}: {why}"
#: UX review: the AI part went away while the sounds were being cut.
SOUNDS_PART_GONE: Final = (
    "La parte con IA cambió mientras preparábamos el sonido. No agregamos nada; toca "
    "«Agregar» otra vez."
)
#: The waits between two readings while a row is not measured yet: 4, 8, 16 and then
#: 30 s each (code review 11), at most `SOUNDS_POLL_ROUNDS` readings; the asking stops
#: sooner when the rows not measured stay the same for `SOUNDS_STALE_ROUNDS` readings.
SOUNDS_POLL_S: Final = 4.0
SOUNDS_POLL_MAX_S: Final = 30.0
SOUNDS_POLL_ROUNDS: Final = 12
SOUNDS_STALE_ROUNDS: Final = 3


def _sound_no_room() -> str:
    """The server's own words when no more seconds fit («Ya no caben más audios en esta
    parte con IA.»)."""
    from qualify_api.creative.piece_sounds import PIECE_SOUND_TEXTS  # noqa: PLC0415

    return PIECE_SOUND_TEXTS["no_room"]


def sound_failed() -> str:
    """The server's words when a sound could not be cut («No pudimos sacar el sonido de
    este video. Prueba de nuevo.»)."""
    from qualify_api.creative.piece_sounds import PIECE_SOUND_TEXTS  # noqa: PLC0415

    return PIECE_SOUND_TEXTS["failed"]


def trimmed_line(seconds: float) -> str:
    """The server's «La IA usa solo los primeros 15 segundos de este sonido.» (when an
    answer says `trimmed` without its `notice`)."""
    from qualify_api.creative.piece_sounds import trimmed_notice  # noqa: PLC0415

    return trimmed_notice(seconds)


def sound_no_room() -> str:
    """«Ya no caben más audios en esta parte con IA.» (the server's `no_room`)."""
    return _sound_no_room()


def sound_room_gone(left: float, minimum: float) -> bool:
    """Less than the model's shortest audio is free under the part."""
    return left < minimum - _EPS


def poll_wait(rounds: int) -> float:
    """The wait before reading again after `rounds` readings: 4, 8, 16, 30, 30… s."""
    return min(SOUNDS_POLL_S * (2 ** max(rounds, 0)), SOUNDS_POLL_MAX_S)


def unmeasured_keys(rows: Sequence[Mapping[str, Any]]) -> frozenset[str]:
    """The keys of the rows not measured yet."""
    return frozenset(str(r.get("key") or "") for r in rows if not str(r.get("measured") or ""))


def mark_unreadable(rows: Sequence[Mapping[str, Any]], keys: Set[str]) -> list[dict[str, str]]:
    """The rows still not measured once the asking stopped: «No pudimos revisar su
    sonido», not chosen (`problem`)."""
    return [
        {**r, "problem": SOUND_UNREADABLE} if str(r.get("key") or "") in keys else dict(r)
        for r in rows
    ]


def trimmed_named(title: str, notice: str) -> str:
    """With several audios added, a shortened one is named: «Promo: la IA usa solo los
    primeros 15 segundos de este sonido.»"""
    if not notice:
        return ""
    return SOUND_REFUSED.format(title=title or "Publicación", why=notice[:1].lower() + notice[1:])


def seconds_label(seconds: float) -> str:
    """«4,5» / «15»: seconds as a piece's sound key writes them, with a comma."""
    from qualify_api.creative.piece_sound_keys import sound_seconds_label  # noqa: PLC0415

    return sound_seconds_label(max(float(seconds), 0.0)).replace(".", ",")


def sounds_unmeasured(rows: Sequence[Mapping[str, Any]]) -> bool:
    """Some row is not measured yet: the screen asks for the list again."""
    return any(not str(r.get("measured") or "") for r in rows)


def sound_unchecked(row: Mapping[str, Any]) -> bool:
    """#913: the server could never check this video's sound (gone, or a file it cannot
    read) — `selectable` «»; it says why in `problem` and never reads it again. A row
    from a server without the field is not one."""
    return "selectable" in row and str(row.get("selectable") or "") != "1"


def sounds_empty(rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """The empty state (§2.6, screen 2 G) as `(line, help)`, ("", "") when the list
    shows. No video at all → «Aún no tienes videos creados en Qualify.»; once every
    video is measured and NONE can be chosen (#913): all without sound → «Tus videos
    creados no tienen sonido…», else (some could not be checked, or are too short) the
    proposed «Ninguno de tus videos creados tiene un sonido que la IA pueda usar…».
    Never while a row is still being measured (it may turn out to have sound)."""
    if not rows:
        return SOUNDS_EMPTY, SOUNDS_EMPTY_HELP
    if sounds_unmeasured(rows) or any(sound_pickable(r) for r in rows):
        return "", ""
    if all(str(r.get("has_audio") or "") == "0" and not sound_unchecked(r) for r in rows):
        return SOUNDS_SILENT, ""
    return SOUNDS_NONE_USABLE, ""


def sound_pickable(row: Mapping[str, Any]) -> bool:
    """A row can be chosen: the server says it is (`selectable`, #913), it has sound
    and no problem (one not measured yet can — the server measures it when added)."""
    return (
        not sound_unchecked(row)
        and str(row.get("has_audio") or "") != "0"
        and not str(row.get("problem") or "")
    )


def sound_rows(
    rows: Sequence[Mapping[str, Any]],
    pending: Sequence[Mapping[str, Any]],
    *,
    held_pieces: Set[str] = frozenset(),
    full: bool = False,
) -> list[dict[str, str]]:
    """What each row of «De tus publicaciones» shows: `line` («0:12 · Con sonido»,
    «0:10 · Sin sonido», «Revisando su sonido…» or the server's problem), `notice` under
    it (the server's «La IA usa solo los primeros 15 segundos…»), `off` "1" when it
    cannot be chosen (no sound, a problem, already under the part, or the part full and
    it is not chosen), its number when chosen, ▶'s names and the checkbox's name."""
    numbers = pending_numbers(pending, "audio")
    out: list[dict[str, str]] = []
    for row in rows:
        key = str(row.get("key") or "")
        title = str(row.get("label") or "Publicación")
        clock = str(row.get("duration_label") or "")
        problem = str(row.get("problem") or "")
        unchecked = sound_unchecked(row)
        silent = str(row.get("has_audio") or "") == "0" and not unchecked
        held = str(row.get("piece") or "") in held_pieces
        if unchecked:
            state = problem or SOUND_UNREADABLE  # #913: why it could not be checked
        elif silent:
            state = SOUND_OFF
        elif problem:
            state = problem
        elif not str(row.get("measured") or ""):
            state = SOUND_CHECKING
        else:
            state = SOUND_ON
        line = f"{clock} · {state}" if clock and state in (SOUND_ON, SOUND_OFF) else state
        if held:
            line = f"{line} · {ALREADY_HERE}"
        number = numbers.get(key, "")
        off = not sound_pickable(row) or held or (full and not number)
        # an off row stays in the reading order (`aria-disabled`) and its name says why
        if number:
            name = chosen_label("audio", f"{title}, {clock}" if clock else title, int(number))
        elif silent:
            name = f"{title}, {SOUND_OFF.lower()}"
        elif unchecked:
            name = f"{title}, {state}"
        else:
            name = ", ".join(p for p in (title, clock, problem) if p)
            if held:
                name += ALREADY_HERE_NAME
            elif off and not problem:
                name += FULL_NAME
        out.append(
            {
                "key": key,
                "piece": str(row.get("piece") or ""),
                "label": title,
                "view": str(row.get("view") or ""),
                "src": str(row.get("src") or ""),
                "line": line,
                "notice": str(row.get("notice") or "") if sound_pickable(row) else "",
                "off": "1" if off else "",
                "number": number,
                "name": name,
                "play": SOUND_PLAY.format(title=title),
                "pause": SOUND_PAUSE.format(title=title),
            }
        )
    return out


def sound_measures(
    rows: Sequence[Mapping[str, Any]], pending: Sequence[Mapping[str, Any]]
) -> dict[str, float]:
    """The seconds the AI would use of each chosen piece's sound, by its VIDEO key (what
    is chosen until «Agregar» cuts it): `used_s` once measured; not measured → absent
    (it counts 0 until then, as the server counts an audio it cannot measure)."""
    used = {str(r.get("key") or ""): str(r.get("used_s") or "") for r in rows}
    out: dict[str, float] = {}
    for pick in pending_of(pending, "audio"):
        value = used.get(str(pick.get("key") or ""), "")
        if value:
            out[str(pick["key"])] = _f(value)
    return out


def seconds_line(left: float) -> str:
    """The foot's second line (UX review, option A): «Quedan 7,5 segundos de sonido.»
    (the caller shows only the cap's line when less than the minimum is free)."""
    return SECONDS_LEFT.format(s=seconds_label(left))


def sound_key_seconds(key: str) -> float:
    """The seconds a piece's sound key says its file holds (0 for any other key)."""
    from qualify_api.creative.piece_sound_keys import piece_sound_seconds  # noqa: PLC0415

    return float(piece_sound_seconds(key) or 0.0)


def piece_of_sound_key(key: str) -> str:
    """The piece a piece's sound key was cut from ("" for any other key)."""
    from qualify_api.creative.piece_sound_keys import piece_sound_provenance  # noqa: PLC0415

    found = piece_sound_provenance(key)
    return str(found["piece"]) if found else ""


def sound_refused(title: str, why: str) -> str:
    """«Promo del martes: Este video no tiene sonido. Elige otro.»"""
    return SOUND_REFUSED.format(title=title or "Publicación", why=why)


__all__ = [
    "ACCEPT",
    "ADD_KEY",
    "ADD_LABEL",
    "BACKDROP_KINDS",
    "KINDS",
    "SEPARATOR",
    "TL_KINDS",
    "ai_box",
    "ai_spans",
    "brief_of",
    "brief_references",
    "columns",
    "first_reference",
    "follow",
    "follow_owner",
    "lanes",
    "new_item",
    "panel",
    "plan",
    "product_item",
    "restack",
    "rows",
    "set_time",
    "shift",
]
