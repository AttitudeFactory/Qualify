"""«+ Avatar» in «Arma tu video» (m-25112921, option B of ADR 50 §11): the pure rules and
the words of an avatar block chosen before the Clip's first «Crear», and of the Clip's
wait for it in «Por aprobar». No Reflex import: plain data in, plain data out.

The contract is `docs/contrato-avatar-primer-crear.md` §1. Every rule the server checks
is read from the server module itself (`qualify_api.creative.clip_avatar`): its limits
(30 s a block, 3 a video), its estimate of a script read aloud (`script_seconds`), its
words for each refusal (`owner_message` by `code`). The screen decides by `code` and shows
the server's text; it never writes a limit by hand.

**An avatar on the timeline.** The editor keeps each avatar as an entry
(`{uid, kind, script, voice, prompt, image_key, image_name, rights, brand, at}`, all
strings). Once its script is written it is a block of «Fotos y videos» (`media_item`):
kind `avatar`, its estimated seconds (`dur`), a placeholder key (`PLACEHOLDER_PREFIX`)
that no file has. The recipe the editor builds then carries that block as a stretch at its
estimate — exactly the timeline the server checks (`clip_avatar.virtual_brief`) — and
«Crear» takes the placeholders out again (`split_segments`): what is left are the owner's
stretches, and each avatar's `at` is how many of them go before it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from qualify_api.creative import clip_avatar as server
from qualify_creative.schemas import LOCAL_TOTAL_MIN_S

from . import editor_preview_contract as contract

# -- the block --------------------------------------------------------------------------

#: The block kind on the timeline.
KIND = "avatar"
#: «Agregar»'s flow and the side panel's tab.
FLOW = "avatar"
TAB_NAME = "Avatar"
TAB_ICON = "user-round"
QUESTION = "¿Quién habla en tu video?"
#: A block's id on the timeline, and the key of its placeholder stretch (never a file).
BLOCK_PREFIX = "avatar-"
PLACEHOLDER_PREFIX = "avatar-plan/"

PRESENTER = "presenter"
ANIMATED = "animated"
KINDS: tuple[str, ...] = (PRESENTER, ANIMATED)
#: The names the server's own words use («Presentador» y «Avatar animado», `KIND_CHANGE_TEXT`).
KIND_LABELS = {PRESENTER: "Presentador", ANIMATED: "Avatar animado"}
KIND_HELP = {
    PRESENTER: "Una persona que tú describes dice lo que escribas.",
    ANIMATED: "Tu personaje o el avatar de tu marca se mueve y dice lo que escribas.",
}
KIND_ICONS = {PRESENTER: "user-round", ANIMATED: "smile"}
#: A kind the server does not take yet (its switch is off).
SOON = "Próximamente"
#: Both switches off: «Avatar» itself is «Próximamente».
ALL_SOON_NOTE = "Pronto podrás poner un avatar que hable en tu video."
ADD_LABEL = "Avatar"
ADD_LABEL_SOON = f"Avatar · {SOON}"

#: The ticket's exact words (m-25112921, acceptance criteria).
SCRIPT_LABEL = "Escribe lo que dirá tu avatar"
#: Before «Crear», instead of the server's `TOO_LONG_TEXT` (which «Crear» still shows when
#: the server refuses with `too_long`).
TOO_LONG_LINE = (
    "El guion es muy largo: tu avatar puede hablar hasta "
    f"{server.AVATAR_BLOCK_MAX_SECONDS} segundos."
)
#: While the Clip waits for its avatars (the card in «Por aprobar», and the notice at
#: «Crear»): the screen's own words, in place of `clip_wait`'s `waiting_blocks` text.
LEARNING_LINE = "Tu avatar está aprendiendo a decirlo. Tarda unos minutos; te avisamos."
PROMPT_LABEL = "¿Cómo es tu presentador?"
PROMPT_HELP = "Ej.: una mujer joven y sonriente, con delantal de cocina."
BRAND_AVATAR_LABEL = "Usar el avatar de tu marca"
OWN_IMAGE_LABEL = "Subir la imagen de tu personaje"
VOICE_LABEL = "Elige la voz"
#: `voice_id` None: the platform's own voice.
VOICE_DEFAULT_ID = ""
VOICE_DEFAULT_NAME = "Voz recomendada"
#: The script's example (a placeholder, never sent).
SCRIPT_EXAMPLE = (
    "Ej.: ¡Hola! Hoy tenemos 2×1 en combos hasta las 9 p. m. Escríbenos para pedir el tuyo."
)
#: Under an avatar's panel: it plays at its own pace, it is not cut.
BLOCK_NOTE = "El avatar dura lo que tarda en decir su texto. No se corta ni se acelera."
EDIT = "Editar avatar"
#: The editor went away with avatars written (another kind, a replica, by parts).
DROPPED_LINE = "Tus avatares se quitaron: solo se pueden poner en «Arma tu video»."
#: …found at «Crear»: nothing is created this time; a second tap makes it without them.
DROPPED_AT_CREATE = f"{DROPPED_LINE} Toca «Crear» de nuevo para hacer tu video sin ellos."
#: The avatar's tab closed before its script: kept as a draft (never a block).
DRAFT_KEPT_LINE = "Guardamos lo que escribiste de tu avatar. Toca «Avatar» para seguir."


def add_option(presenter_on: bool, animated_on: bool) -> dict[str, object]:
    """«Agregar»'s «Avatar» option (Deivid, P1): with both switches off it reads «Avatar ·
    Próximamente» — label and accessible name alike, never «Próximamente» alone — and is
    disabled; with either on it is «Avatar» and works."""
    off = not (presenter_on or animated_on)
    label = ADD_LABEL_SOON if off else ADD_LABEL
    return {"label": label, "aria": label, "disabled": off}


def put_line(n: int) -> str:
    """A NEW avatar's tab closed with its script: «Pusiste Avatar 1 en tu video.»"""
    return f"Pusiste Avatar {int(n)} en tu video."


def block_use_line(seconds: int) -> str:
    """The ticket's line for ONE avatar, in its tab and its panel: «Este bloque usa 18
    segundos de tu cupo de video» (its estimate, `script_seconds`)."""
    count = int(seconds)
    unit = "segundo" if count == 1 else "segundos"
    return f"Este bloque usa {count} {unit} de tu cupo de video."


#: The server's ceilings, read from it (never by hand).
MAX_PER_VIDEO = server.BLOCKS_PER_CREATE
MAX_SECONDS = server.AVATAR_BLOCK_MAX_SECONDS
MAX_LINE = f"Puedes poner hasta {MAX_PER_VIDEO} avatares en un video."

#: What an avatar still lacks before «Crear» (the screen's own, the server never sees it).
PROMPT_MISSING = "Describe cómo es tu presentador."
IMAGE_MISSING = "Sube la imagen de tu personaje o usa el avatar de tu marca."
#: The same words the avatar video's own form uses (`creative_state`).
RIGHTS_MISSING = "Confirma que tienes derecho a animar esa imagen."


def block_id(uid: str) -> str:
    return f"{BLOCK_PREFIX}{uid}"


def uid_of(block: str) -> str:
    """The avatar's uid of a timeline id ("" = not an avatar's)."""
    return block[len(BLOCK_PREFIX) :] if block.startswith(BLOCK_PREFIX) else ""


def placeholder_key(uid: str) -> str:
    return f"{PLACEHOLDER_PREFIX}{uid}"


def is_placeholder(key: str) -> bool:
    return str(key or "").startswith(PLACEHOLDER_PREFIX)


def is_avatar(item: Mapping[str, object]) -> bool:
    return item.get("kind") == KIND


def script_seconds(script: str) -> int:
    """The server's estimate of a script read aloud (`clip_avatar.script_seconds`)."""
    return server.script_seconds(script or "")


def seconds_line(seconds: int) -> str:
    """The script's counter while it is written: «≈ 18 de 30 segundos»."""
    return f"≈ {int(seconds)} de {MAX_SECONDS} segundos"


def too_long(script: str) -> bool:
    return script_seconds(script) > MAX_SECONDS


def shown(entries: Sequence[Mapping[str, str]]) -> list[Mapping[str, str]]:
    """The avatars that are blocks: their script is written."""
    return [e for e in entries if str(e.get("script") or "").strip()]


def block_seconds(entry: Mapping[str, str]) -> int:
    """Its length on the timeline: the script's estimate, at least 1 s (the server's
    `seconds_estimate`)."""
    return max(1, script_seconds(str(entry.get("script") or "")))


def media_item(entry: Mapping[str, str]) -> dict[str, object]:
    """The avatar as a block of «Fotos y videos» (`ui.timeline_vm`'s raw media)."""
    uid = str(entry.get("uid") or "")
    return {
        "id": block_id(uid),
        "key": placeholder_key(uid),
        "kind": KIND,
        "dur": float(block_seconds(entry)),
        "avatar": uid,
        "avatar_kind": str(entry.get("kind") or PRESENTER),
    }


def _at(entry: Mapping[str, str]) -> int:
    try:
        return max(int(entry.get("at") or 0), 0)
    except (TypeError, ValueError):
        return 0


def with_avatars(
    media: Sequence[Mapping[str, object]], entries: Sequence[Mapping[str, str]]
) -> list[dict[str, object]]:
    """`media` (the owner's blocks) with each written avatar in its place (`position`: next
    to the same content it was put beside, else its `at`; equal places keep the list's
    order, as the server's `_ordered`). Each avatar carries `avatar_n`, its number AMONG
    the avatars (Deivid, option A: «Avatar 1» whatever its place on the track). Copies."""
    owner = [dict(item) for item in media if not is_avatar(item)]
    ids = [str(item.get("id") or "") for item in owner]
    blocks = [(position(e, ids), n, e) for n, e in enumerate(shown(entries))]
    blocks.sort(key=lambda b: (b[0], b[1]))
    out: list[dict[str, object]] = []
    count = 0
    for index in range(len(owner) + 1):
        for at, _n, entry in blocks:
            if at == index:
                count += 1
                out.append({**media_item(entry), "avatar_n": count})
        if index < len(owner):
            out.append(owner[index])
    return out


def position(entry: Mapping[str, str], ids: Sequence[str]) -> int:
    """Before which of the owner's blocks (`ids`, in order) the avatar goes now: right
    before the block it was put before (`next`), else right after the one it followed
    (`prev`) — so taking out, adding or cutting a photo or a video never moves it away
    from its content —, else its `at`, clamped."""
    # Two avatars side by side share their neighbours, so they keep the order they were
    # put in (the list's): dragging one past the other does not swap them (review nit,
    # documented — the server orders equal `at` by the list too).
    nxt, prev = str(entry.get("next") or ""), str(entry.get("prev") or "")
    if nxt and nxt in ids:
        return ids.index(nxt)
    if prev and prev in ids:
        return ids.index(prev) + 1
    if not nxt and prev == "" and "next" in entry:
        return 0 if entry.get("first") == "1" else min(_at(entry), len(ids))
    return min(_at(entry), len(ids))


def anchored(
    entries: Sequence[Mapping[str, str]], order: Sequence[Mapping[str, object]]
) -> list[dict[str, str]]:
    """Each avatar's place written down from a layout of the track (`order`, with its
    avatars): `at` (owner's blocks before it) and the owner's blocks right before
    (`prev`) and right after (`next`) it — what `position` follows later."""
    found: dict[str, dict[str, str]] = {}
    owner_seen: list[str] = []
    waiting: list[str] = []
    for item in order:
        if is_avatar(item):
            uid = str(item.get("avatar") or uid_of(str(item.get("id") or "")))
            found[uid] = {
                "at": str(len(owner_seen)),
                "prev": owner_seen[-1] if owner_seen else "",
                "next": "",
                "first": "" if owner_seen else "1",
            }
            waiting.append(uid)
        else:
            block = str(item.get("id") or "")
            for uid in waiting:
                found[uid]["next"] = block
            waiting = []
            owner_seen.append(block)
    return [{**e, **found[str(e.get("uid"))]} if str(e.get("uid")) in found else dict(e)
            for e in entries]  # fmt: skip


def remap(
    entries: Sequence[Mapping[str, str]], mapping: Mapping[str, Sequence[str]]
) -> list[dict[str, str]]:
    """The owner's blocks were renamed (`mapping`, old id → new ids: «Cortar» made two of
    one, a piece left, the pieces moved): each avatar keeps beside the same content —
    before the first block its `next` became, after the last its `prev` became."""
    out: list[dict[str, str]] = []
    for e in entries:
        entry = dict(e)
        nxt, prev = entry.get("next", ""), entry.get("prev", "")
        if nxt in mapping:
            entry["next"] = mapping[nxt][0] if mapping[nxt] else ""
        if prev in mapping:
            entry["prev"] = mapping[prev][-1] if mapping[prev] else ""
        out.append(entry)
    return out


def anchor_at(media: Sequence[Mapping[str, object]], index: int) -> dict[str, str]:
    """A new avatar put at place `index` of the track WITH its avatars (where the marker
    is): its `at` among the owner's blocks only, and its neighbours."""
    before = [m for m in list(media)[: max(int(index), 0)] if not is_avatar(m)]
    after = [m for m in list(media)[max(int(index), 0) :] if not is_avatar(m)]
    return {
        "at": str(len(before)),
        "prev": str(before[-1].get("id") or "") if before else "",
        "next": str(after[0].get("id") or "") if after else "",
        "first": "" if before else "1",
    }


def owner_media(media: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    return [dict(item) for item in media if not is_avatar(item)]


def owner_ids(media: Sequence[Mapping[str, object]]) -> list[str]:
    """The owner's blocks only: the parts an effect is put on («¿En qué partes va?»
    never offers an avatar, ADR 50 §11 «Textos sí, efectos no»)."""
    return [str(item.get("id") or "") for item in media if not is_avatar(item)]


def places_after_move(order: Sequence[Mapping[str, object]]) -> dict[str, int]:
    """Each avatar's `at` in a new order of the track: how many of the owner's blocks go
    before it. Moving an avatar changes its `at`; moving a photo past it does too."""
    out: dict[str, int] = {}
    seen = 0
    for item in order:
        if is_avatar(item):
            out[str(item.get("avatar") or uid_of(str(item.get("id") or "")))] = seen
        else:
            seen += 1
    return out


def with_places(
    entries: Sequence[Mapping[str, str]], places: Mapping[str, int]
) -> list[dict[str, str]]:
    return [
        {**e, "at": str(places[str(e.get("uid"))])} if str(e.get("uid")) in places else dict(e)
        for e in entries
    ]


def timeline_segment(item: Mapping[str, object]) -> contract.SourceSegment:
    """The avatar's stretch in the recipe the editor checks: its estimate, at ×1, with no
    join of its own — the server's own placeholder (`clip_avatar._placeholder`) is a video
    stretch too."""
    seconds = round(float(item.get("dur") or 0.0), 2)  # type: ignore[arg-type]
    return contract.SourceSegment(str(item.get("key") or ""), 0.0, seconds, 1.0, 0, "video")


def split_segments(
    segments: Sequence[contract.SourceSegment],
) -> tuple[tuple[contract.SourceSegment, ...], list[tuple[str, int]]]:
    """«Crear»: the owner's stretches (what the brief carries) and, in the timeline's
    order, each avatar's `(uid, at)` — `at` the owner's stretches before it."""
    owner: list[contract.SourceSegment] = []
    places: list[tuple[str, int]] = []
    for segment in segments:
        if is_placeholder(segment.key):
            places.append((segment.key[len(PLACEHOLDER_PREFIX) :], len(owner)))
        else:
            owner.append(segment)
    return tuple(owner), places


def avatar_windows(segments: Sequence[contract.SourceSegment]) -> list[tuple[float, float]]:
    """Where each avatar plays on the timeline the owner sees (the server's
    `block_windows`, each block at its estimate)."""
    lengths = [s.output_seconds for s in segments]
    blocks = [n for n, s in enumerate(segments) if is_placeholder(s.key)]
    return server.block_windows(lengths, blocks)


def own_seconds(segments: Sequence[contract.SourceSegment]) -> float:
    """How long the owner's photos and videos last without the avatars."""
    return sum(s.output_seconds for s in segments if not is_placeholder(s.key))


def request_fields(entry: Mapping[str, str]) -> dict[str, Any]:
    """The entry as `AvatarBlockRequest`'s fields (only what its kind takes)."""
    kind = str(entry.get("kind") or PRESENTER)
    voice = str(entry.get("voice") or "")
    fields: dict[str, Any] = {
        "kind": kind,
        "script": str(entry.get("script") or "").strip(),
        "voice_id": voice or None,
    }
    if kind == PRESENTER:
        fields["avatar_prompt"] = str(entry.get("prompt") or "").strip()
    elif entry.get("brand") == "1":
        fields["use_brand_avatar"] = True
    else:
        fields["avatar_image_key"] = str(entry.get("image_key") or "") or None
        fields["avatar_rights_confirmed"] = entry.get("rights") == "1"
    return fields


def placements(
    entries: Sequence[Mapping[str, str]], places: Sequence[tuple[str, int]]
) -> list[dict[str, Any]]:
    """`ClipAvatarPlacement`'s fields in the timeline's order: `{"block": …, "at": …}`."""
    by_uid = {str(e.get("uid")): e for e in entries}
    return [{"block": request_fields(by_uid[uid]), "at": at} for uid, at in places if uid in by_uid]


# -- the avatar's tab in 3 steps (Deivid) -----------------------------------------------
# 1 who speaks · 2 what it says · 3 the voice. One step at a time (on a phone and on a
# desktop alike: the simplest, and the panel is narrow on both). «Siguiente» does not go on
# while the step lacks something, and says why.

STEPS = 3
STEP_TITLES = {1: "¿Quién habla?", 2: "¿Qué dice?", 3: VOICE_LABEL}
BACK = "Atrás"
NEXT = "Siguiente"
DONE = "Listo"
SCRIPT_MISSING = "Escribe lo que dirá tu avatar."
#: The first field of each step: the focus goes there when the step shows.
STEP_FIELD_IDS = {1: "q-avatar-step-1", 2: "q-avatar-step-2", 3: "q-avatar-step-3"}


def has_content(entry: Mapping[str, str]) -> bool:
    """Something of the avatar was written or put (who speaks, its image, its script)."""
    return any(str(entry.get(field) or "").strip() for field in ("prompt", "image_key", "script"))


def kept(entries: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """When its tab closes: the avatars with a script (blocks) and the drafts with
    something written (ux review: never lost while the editor is there); an empty one goes."""
    return [dict(e) for e in entries if has_content(e)]


def draft_of(entries: Sequence[Mapping[str, str]]) -> dict[str, str] | None:
    """The avatar left half done (no script yet), «+ Avatar» reopens it."""
    return next(
        (dict(e) for e in entries if not str(e.get("script") or "").strip() and has_content(e)),
        None,
    )


def step_of(entry: Mapping[str, str] | None) -> int:
    """The step a draft was left at (1 when unknown)."""
    try:
        step = int((entry or {}).get("step") or 1)
    except (TypeError, ValueError):
        return 1
    return min(max(step, 1), STEPS)


def step_label(step: int) -> str:
    return f"Paso {int(step)} de {STEPS}"


def step_problem(
    entry: Mapping[str, str], step: int, *, enabled: Mapping[str, bool], brand_ready: bool
) -> str:
    """What step `step` still lacks ("" = «Siguiente» goes on): 1, who speaks (the kind
    on, the presenter described, or the image with its rights / the brand's own avatar);
    2, the script, under 30 s; 3, nothing (the recommended voice is a voice)."""
    kind = str(entry.get("kind") or PRESENTER)
    if step == 1:
        if not enabled.get(kind):
            return server.FIRST_CREATE_SWITCHED_OFF_TEXT
        if kind == PRESENTER:
            return "" if str(entry.get("prompt") or "").strip() else PROMPT_MISSING
        if entry.get("brand") == "1":
            return "" if brand_ready else server.NO_BRAND_AVATAR_TEXT
        if not str(entry.get("image_key") or ""):
            return IMAGE_MISSING
        return "" if entry.get("rights") == "1" else RIGHTS_MISSING
    if step == 2:
        script = str(entry.get("script") or "")
        if not script.strip():
            return SCRIPT_MISSING
        return TOO_LONG_LINE if too_long(script) else ""
    return ""


def focus_id(element_id: str) -> str:
    """The focus on the element `element_id` (an `rx.call_script`), once it is on screen."""
    return (
        "window.setTimeout(function () { var f = document.getElementById("
        f"'{element_id}'); if (f) f.focus(); }}, 60)"
    )


def focus_script(step: int) -> str:
    """The focus on the step's first field once it shows (an `rx.call_script`)."""
    return focus_id(STEP_FIELD_IDS.get(int(step), STEP_FIELD_IDS[1]))


# -- what «+ Avatar» offers -------------------------------------------------------------


def kind_rows(enabled: Mapping[str, bool], chosen: str) -> list[dict[str, str]]:
    """The two kinds as the panel offers them: a kind whose switch is off is shown
    «Próximamente» and cannot be chosen."""
    return [
        {
            "kind": kind,
            "label": KIND_LABELS[kind],
            "help": KIND_HELP[kind],
            "icon": KIND_ICONS[kind],
            "off": "" if enabled.get(kind) else "1",
            "soon": "" if enabled.get(kind) else SOON,
            "chosen": "1" if kind == chosen else "",
        }
        for kind in KINDS
    ]


def first_enabled(enabled: Mapping[str, bool]) -> str:
    return next((kind for kind in KINDS if enabled.get(kind)), "")


def _avatars(count: int) -> str:
    return "1 avatar" if count == 1 else f"{count} avatares"


def daily_left_line(used: int, cap: int, planned: int = 0) -> str:
    """Today's cap as the server counts it (`avatar_daily_left`), less the avatars already
    on this video: «Hoy puedes crear 2 avatares más.»"""
    left = max(int(cap) - int(used), 0)
    if left <= 0:
        return f"Ya creaste tus {_avatars(int(cap))} de hoy. Mañana puedes crear más."
    free = left - int(planned)
    if free <= 0:
        if left == 1:
            return "Ya pusiste en tu video el avatar que te queda hoy."
        return f"Ya pusiste en tu video los {left} avatares que te quedan hoy."
    return f"Hoy puedes crear {_avatars(free)} más."


def add_reason(
    enabled: Mapping[str, bool], *, count: int, used: int, cap: int, read: bool = True
) -> str:
    """Why «+ Avatar» is off ("" = on): both kinds «Próximamente», 3 on this video, or
    today's cap reached (with the ones already on the video). Unread numbers never stop it
    (`read` False): the server still checks at «Crear»."""
    if not any(enabled.get(kind) for kind in KINDS):
        return f"{SOON}. {ALL_SOON_NOTE}"
    if count >= MAX_PER_VIDEO:
        return MAX_LINE
    if read and count >= max(int(cap) - int(used), 0):
        return daily_left_line(used, cap, count)
    return ""


# -- before «Crear» ---------------------------------------------------------------------


def entry_problem(
    entry: Mapping[str, str], *, enabled: Mapping[str, bool], brand_ready: bool
) -> str:
    """What one written avatar still needs ("" = nothing): its kind off (the server's
    `switched_off` words), too long (`too_long`), its presenter undescribed, its
    character missing or its rights unconfirmed, the brand's avatar not ready."""
    kind = str(entry.get("kind") or PRESENTER)
    if not enabled.get(kind):
        return server.FIRST_CREATE_SWITCHED_OFF_TEXT
    if too_long(str(entry.get("script") or "")):
        return TOO_LONG_LINE
    if kind == PRESENTER:
        return "" if str(entry.get("prompt") or "").strip() else PROMPT_MISSING
    if entry.get("brand") == "1":
        return "" if brand_ready else server.NO_BRAND_AVATAR_TEXT
    if not str(entry.get("image_key") or ""):
        return IMAGE_MISSING
    return "" if entry.get("rights") == "1" else RIGHTS_MISSING


def effects_crossing(
    effects: Sequence[contract.EffectUse], segments: Sequence[contract.SourceSegment]
) -> tuple[int, ...]:
    """The effects that cross an avatar (`clip_avatar.avatar_effect_problems`)."""
    windows = avatar_windows(segments)
    return server.avatar_effect_problems(effects, windows) if windows else ()


def plan_problem(
    entries: Sequence[Mapping[str, str]],
    segments: Sequence[contract.SourceSegment],
    effects: Sequence[contract.EffectUse],
    *,
    enabled: Mapping[str, bool],
    brand_ready: bool,
    used: int,
    cap: int,
    read: bool = True,
) -> tuple[str, str]:
    """Why «Crear» cannot take the avatars yet — `(words, uid)`; ("", "") when it can.
    The server checks the same before writing anything; here it is said before «Crear»,
    in its words: more than 3 (`too_many_blocks`), today's cap (`avatar_daily_cap_reached`,
    with how many are left), an avatar's own problem, the owner's photos and videos under
    3 s (`avatar_needs_own_media`), an effect over an avatar (`avatar_block_effect`)."""
    written = shown(entries)
    if not written:
        return "", ""
    if len(written) > MAX_PER_VIDEO:
        return server.TOO_MANY_BLOCKS_TEXT, ""
    left = max(int(cap) - int(used), 0)
    if read and len(written) > left:
        text = (
            server.FIRST_CREATE_DAILY_CAP_TEXT
            if left == 0
            else server.daily_left_text(left, len(written))
        )
        return text, ""
    for entry in written:
        problem = entry_problem(entry, enabled=enabled, brand_ready=brand_ready)
        if problem:
            return problem, str(entry.get("uid") or "")
    if own_seconds(segments) < LOCAL_TOTAL_MIN_S - 1e-6:
        return server.NEEDS_OWN_MEDIA_TEXT, ""
    if effects_crossing(effects, segments):
        return server.AVATAR_EFFECT_TEXT, ""
    return "", ""


# -- what the avatars use of the month ----------------------------------------------------


def _seconds(count: int) -> str:
    return "1 segundo" if count == 1 else f"{count} segundos"


def _videos(count: int) -> str:
    return "1 video" if count == 1 else f"{count} videos"


def cost_line(
    *,
    seconds: int,
    blocks: int,
    video_in_seconds: bool,
    left: int | None,
    free: int | None,
    pending_seconds: int,
    pending_blocks: int,
) -> tuple[str, bool]:
    """What the avatars use of the plan once the video is approved, and what other
    videos' avatars already hold (`avatar_quota`, `plan_seconds`) — `(words, short)`;
    `short` True when the server would refuse («Crear» waits). ("", False) with no avatar
    or a month with no limit."""
    if blocks <= 0 or left is None or free is None:
        return "", False
    # the app's own words for the month («segundos de video de este mes»); a plan that
    # counts videos says how many, with no «unos» (ux review)
    asked = seconds if video_in_seconds else blocks
    use = f"unos {_seconds(seconds)} de video" if video_in_seconds else _videos(blocks)
    held = pending_seconds if video_in_seconds else pending_blocks
    words = _seconds if video_in_seconds else _videos
    one = "Otro segundo ya está reservado" if video_in_seconds else "Otro video ya está reservado"
    reserved = (
        f" {one if held == 1 else f'Otros {words(held)} ya están reservados'} para videos "
        "que aún no apruebas."
        if held > 0
        else ""
    )
    # ux review: the use, then what is left AFTER it, then what others hold
    if asked > free:
        return (
            f"Tus avatares usan {use} de este mes y solo te quedan {words(free)} libres. "
            f"Quita un avatar o acorta lo que dice para crear tu video.{reserved}",
            True,
        )
    after = free - asked
    return (
        f"Tus avatares usan {use} de este mes cuando apruebes el video. Después te "
        f"{'quedará' if after == 1 else 'quedarán'} {words(after)} "
        f"{'libre' if after == 1 else 'libres'}.{reserved}",
        False,
    )


# -- «Crear» ----------------------------------------------------------------------------

#: Deivid: after «Crear» the owner goes to «Por aprobar» (no waiting screen in the editor).
AFTER_CREATE_ROUTE = "/drafts"
CREATED_TOAST = LEARNING_LINE


def refusal(
    code: str, owner_message: str, block: int | None, uids: Sequence[str]
) -> tuple[str, str]:
    """A refusal of `create_clip_with_blocks` (`ClipAvatarRefused` /
    `AvatarDailyCapReached`): the server's own words, and the avatar it is about when it
    says which (`block`, its place in the list sent) — `(words, uid)`."""
    uid = uids[block] if block is not None and 0 <= block < len(uids) else ""
    return (owner_message or server.BLOCK_FAILED_TEXT), uid


# -- «Por aprobar»: the Clip waiting for its avatars ------------------------------------

#: `clip_wait`'s states the card reads again every 3 s.
POLLING_STATES = frozenset({"waiting_blocks", "assembling"})
POLL_SECONDS = 3.0
ATTENTION = "Necesita tu atención"
RETRY = "Intentar de nuevo"
RETRY_CONFIRM_YES = "Sí, intentar"
RETRY_CONFIRM_NO = "Cancelar"
REMOVE = "Quitar avatar"
#: While an action runs on that avatar.
BUSY = "Un momento…"
#: Said once the action went through (the card reads again right after).
RETRIED_LINE = "Estamos creando tu avatar de nuevo."
REMOVED_LINE = "Quitaste el avatar. Armamos tu video con lo demás."
#: When the Clip leaves the wait while «Por aprobar» is open (toast + the browser's
#: notification, as a piece of the generator).
LANDED_READY = "Tu video con avatar está listo. Revísalo en Por aprobar."
LANDED_FAILED = "Tu video con avatar no se pudo armar. El detalle está en Por aprobar."
STATE_TONES = {
    "waiting_blocks": "info",
    "assembling": "info",
    "block_failed": "warn",
    "ready": "ok",
    "failed": "error",
}
STATE_LABELS = {
    "waiting_blocks": "Creando tu avatar",
    "assembling": "Armando tu video",
    "block_failed": ATTENTION,
    "ready": "Listo",
    "failed": "No se pudo crear",
}
_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def polls(state: str) -> bool:
    return state in POLLING_STATES


def wait_until_line(when: datetime | None) -> str:
    """With `block_failed`: until when the video waits for the owner's choice (in the
    business's zone, already converted) and what happens then: «Si no eliges antes del
    sábado 28 de noviembre a las 3:40 p. m., no armamos este video y no se cobran los
    avatares.»"""
    if when is None:
        return ""
    hour = when.hour % 12 or 12
    half = "a. m." if when.hour < 12 else "p. m."
    day = f"{_WEEKDAYS[when.weekday()]} {when.day} de {_MONTHS[when.month - 1]}"
    return (
        f"Si no eliges antes del {day} a las {hour}:{when.minute:02d} {half}, no armamos "
        "este video y no se cobran los avatares."
    )


def retry_note(cap: int) -> str:
    """Under «Intentar de nuevo» (P1: each try counts for today's cap, the server's)."""
    return f"Intentarlo de nuevo cuenta como uno de tus {int(cap)} avatares de hoy."


def retry_confirm(cap: int) -> str:
    """«Intentar de nuevo» spends one of today's avatars (P2), so it asks first."""
    return f"¿Lo intentamos de nuevo? Usa 1 de tus {int(cap)} avatares de hoy."


#: The same question with the server's daily cap (3 today, `AVATAR_DAILY_CAP`).
RETRY_CONFIRM = retry_confirm(server.AVATAR_DAILY_CAP)


def retry_spent(cap: int) -> str:
    """Today's cap is spent: «Intentar de nuevo» is off, and what the owner can do."""
    return (
        f"Ya creaste tus {_avatars(int(cap))} de hoy. Mañana puedes intentarlo de nuevo, o "
        "quítalo y armamos tu video con lo demás."
    )


def block_row(block: Any, clip_id: str, n: int) -> dict[str, str]:
    """One avatar of the card (`BlockWait`): «Avatar 1 · Presentador» (`n`: its number
    among the avatars, in their order in the video), its own words when it failed — not
    the generic «no se pudo crear», which the card's line already says — and the buttons
    the server offers (`actions`)."""
    kind = str(getattr(block, "kind", "") or PRESENTER)
    actions = tuple(getattr(block, "actions", ()) or ())
    state = str(getattr(block, "state", "") or "")
    words = str(getattr(block, "owner_text", "") or "") if state == "failed" else ""
    if words == server.BLOCK_FAILED_TEXT:
        words = ""
    return {
        "clip_id": clip_id,
        "block_id": str(getattr(block, "block_id", "") or ""),
        "name": f"Avatar {n} · {KIND_LABELS.get(kind, KIND_LABELS[PRESENTER])}",
        "state": state,
        "text": words,
        "retry": "1" if "retry" in actions else "",
        "remove": "1" if "remove" in actions else "",
    }


def wait_card(wait: Any, *, wait_until: datetime | None = None) -> dict[str, str]:
    """The card's line for a Clip with avatars (`ClipWait`): its state's tone and label,
    the server's `owner_text`, «Necesita tu atención» and, with `block_failed`, until when
    it waits (`wait_until`, already in the business's zone). While the avatars are being
    made (`waiting_blocks`) the ticket's own words replace the server's — they say the
    same, and the server's «Puedes salir: tu video te espera en Por aprobar» reads odd
    once the owner IS in «Por aprobar»."""
    state = str(getattr(wait, "state", "") or "")
    words = str(getattr(wait, "owner_text", "") or "")
    return {
        "clip_id": str(getattr(wait, "clip_id", "") or ""),
        "state": state,
        "label": STATE_LABELS.get(state, ""),
        "tone": STATE_TONES.get(state, "neutral"),
        "text": LEARNING_LINE if state == "waiting_blocks" else words,
        "attention": "1" if getattr(wait, "needs_attention", False) else "",
        "until": wait_until_line(wait_until) if state == "block_failed" else "",
        "polls": "1" if polls(state) else "",
    }


def action_refusal_text(exc: BaseException) -> str:
    """«Intentar de nuevo» / «Quitar avatar» refused: the server's words (`owner_message`,
    `block_not_failed`, `clip_not_waiting`, `kind_change`, the cap…), else a plain line."""
    words = getattr(exc, "owner_message", "")
    if isinstance(words, str) and words.strip():
        return words
    return ACTION_FAILED


ACTION_FAILED = "No pudimos hacerlo ahora. Inténtalo de nuevo en un momento."
