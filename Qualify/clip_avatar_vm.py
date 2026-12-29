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
strings). From the moment it is added it is a block of «Fotos y videos» (`track_item`):
kind `avatar`, the seconds the owner gave it with its bars (`dur`, the screen's only),
and a placeholder key (`PLACEHOLDER_PREFIX`) that no file has — also its id and its token
in the Clip's order. The recipe the editor builds then carries that block as a stretch at its
estimate — exactly the timeline the server checks (`clip_avatar.virtual_brief`) — and
«Crear» takes the placeholders out again (`split_segments`): what is left are the owner's
stretches, and each avatar's `at` is how many of them go before it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from qualify_api.creative import clip_avatar as server
from qualify_api.creative.video_pipeline.ai_parts import AI_CHILDREN_MAX
from qualify_api.creative.voice_access import default_public_voice
from qualify_creative.adapters.byteplus_speech import PUBLIC_SPANISH_VOICES, PUBLIC_VOICE_IDS
from qualify_creative.schemas import LOCAL_TOTAL_MIN_S

from . import clip_text_ai_vm as ai_vm
from . import editor_preview_contract as contract
from . import reel_parts_vm
from .creative_vm import PREVIEW_RECOVERING_TEXT

# -- the block --------------------------------------------------------------------------

#: The block kind on the timeline.
KIND = "avatar"
#: «Agregar»'s flow and the side panel's tab.
FLOW = "avatar"
TAB_NAME = "Avatar"
TAB_ICON = "user-round"
QUESTION = "¿Quién habla en tu video?"
#: A block's id on the timeline, its token in the Clip's order and the key of its
#: placeholder stretch (never a file) are all this one string.
PLACEHOLDER_PREFIX = "avatar-plan/"

PRESENTER = "presenter"
ANIMATED = "animated"
KINDS: tuple[str, ...] = (PRESENTER, ANIMATED)
#: The names the server's own words use («Presentador» y «Avatar animado», `KIND_CHANGE_TEXT`).
KIND_LABELS = {PRESENTER: "Presentador", ANIMATED: "Avatar animado"}
KIND_HELP = {
    PRESENTER: "Una persona que tú describes dice lo que escribas.",
    ANIMATED: "El avatar de tu marca se mueve y dice lo que escribas.",
}
KIND_ICONS = {PRESENTER: "user-round", ANIMATED: "smile"}
#: A kind the server does not take yet (its switch is off).
SOON = "Pronto"
#: Both switches off: «Avatar» itself is «Pronto».
ALL_SOON_NOTE = "Pronto podrás poner un avatar que hable en tu video."
ADD_LABEL = "Avatar"
ADD_LABEL_SOON = f"Avatar · {SOON}"

#: The ticket's exact words (m-25112921, acceptance criteria).
SCRIPT_LABEL = "Escribe lo que dirá tu avatar"
#: What `step_problem` says of a text past 30 s, instead of the server's `TOO_LONG_TEXT`. No
#: screen calls it today (only a test does): the panel and «Crear» say `long_line` and
#: `long_line_of`.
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
#: The select's value for the recommended voice (an item cannot be ""): the screen's only.
VOICE_PICK_DEFAULT = "recommended"
VOICE_FIELD_ID = "q-avatar-voice"
VOICE_HELP = (
    "Si tu avatar es hombre, elige una voz de hombre. La escucharás cuando el avatar esté creado."
)
#: `(gender, group heading)`, in the order the select lists them.
VOICE_GENDERS = (("female", "Mujer"), ("male", "Hombre"))
#: The script's example (a placeholder, never sent).
SCRIPT_EXAMPLE = "Ej.: ¡Hola! Hoy hay 2×1 en combos. Escríbenos y pide el tuyo."
#: Under an avatar's panel: it plays at its own pace, it is not cut.
BLOCK_NOTE = "Tu avatar dura lo que tarde en decir tu texto, sin pasar de este tiempo."
EDIT = "Editar avatar"
#: The editor went away with avatars written (another kind, a replica, by parts).
DROPPED_LINE = "Tus avatares se quitaron: solo se pueden poner en «Arma tu video»."
#: …found at «Crear»: nothing is created this time; a second tap makes it without them.
DROPPED_AT_CREATE = f"{DROPPED_LINE} Toca «Crear» de nuevo para hacer tu video sin ellos."
#: The avatar's tab closed before its script: kept as a draft (never a block).
DRAFT_KEPT_LINE = "Guardamos lo que escribiste de tu avatar. Toca «Avatar» para seguir."


def add_option(presenter_on: bool, animated_on: bool) -> dict[str, object]:
    """«Agregar»'s «Avatar» option (Deivid, P1): with both switches off it reads «Avatar ·
    Pronto» — label and accessible name alike, never «Pronto» alone — and is
    disabled; with either on it is «Avatar» and works."""
    off = not (presenter_on or animated_on)
    label = ADD_LABEL_SOON if off else ADD_LABEL
    return {"label": label, "aria": label, "disabled": off}


def put_line(n: int) -> str:
    """A NEW avatar's tab closed with its script: «Pusiste Avatar 1 en tu video.»"""
    return f"Pusiste Avatar {int(n)} en tu video."


def block_use_line(seconds: int) -> str:
    """The ticket's line for ONE avatar, in its panel: «Este bloque usa unos 18 segundos
    de tu cupo de video» (its estimate, `script_seconds`: the voice made may differ)."""
    count = int(seconds)
    amount = "1 segundo" if count == 1 else f"unos {count} segundos"
    return f"Este bloque usa {amount} de tu cupo de video."


#: The server's ceilings, read from it (never by hand).
MAX_PER_VIDEO = server.BLOCKS_PER_CREATE
MAX_SECONDS = server.AVATAR_BLOCK_MAX_SECONDS
MAX_LINE = f"Puedes poner hasta {MAX_PER_VIDEO} avatares en un video."

#: What an avatar still lacks before «Crear» (the screen's own, the server never sees it).
PROMPT_MISSING = "Describe cómo es tu presentador."
IMAGE_MISSING = "Sube la imagen de tu personaje o usa el avatar de tu marca."
#: The same words the avatar video's own form uses (`creative_state`).
RIGHTS_MISSING = "Confirma que tienes derecho a animar esa imagen."


def placeholder_key(uid: str) -> str:
    return f"{PLACEHOLDER_PREFIX}{uid}"


def is_placeholder(key: str) -> bool:
    return str(key or "").startswith(PLACEHOLDER_PREFIX)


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


def voice_of(entry: Mapping[str, str]) -> str:
    """The avatar's own public voice ("" = the recommended one, also for an entry without a
    voice or with one that is no longer listed)."""
    voice = str(entry.get("voice") or "")
    return voice if voice in PUBLIC_VOICE_IDS else VOICE_DEFAULT_ID


def _with_gender(name: str, gender: str) -> str:
    """«Name (mujer)» / «Name (hombre)», from the voice's own data."""
    return f"{name} ({dict(VOICE_GENDERS)[gender].lower()})"


def recommended_voice_label() -> str:
    """«Voz recomendada · Nombre (mujer)»: the voice the server reads with when none is sent
    (`default_public_voice`)."""
    voice_id = default_public_voice()
    voice = next(v for v in PUBLIC_SPANISH_VOICES if v["id"] == voice_id)
    return f"{VOICE_DEFAULT_NAME} · {_with_gender(voice['name'], voice['gender'])}"


def voice_groups(
    voices: Sequence[Mapping[str, str]],
) -> list[tuple[str, list[dict[str, str]]]]:
    """The public voices (`creative_provider.public_voices`) under «Mujer» and «Hombre»,
    each naming its gender: the closed select shows only the chosen option's words."""
    return [
        (
            label,
            [
                {**v, "name": _with_gender(v["name"], v["gender"])}
                for v in voices
                if v["gender"] == gender
            ],
        )
        for gender, label in VOICE_GENDERS
    ]


def request_fields(entry: Mapping[str, str]) -> dict[str, Any]:
    """The entry as `AvatarBlockRequest`'s fields (only what its kind takes)."""
    kind = str(entry.get("kind") or PRESENTER)
    voice = voice_of(entry)
    fields: dict[str, Any] = {
        "kind": kind,
        "script": str(entry.get("script") or "").strip(),
        "voice_id": voice or None,
    }
    mark = ai_vm.provenance(entry, fields["script"])
    if mark:
        fields["script_suggested"] = True
        fields["script_prompt_version"] = mark[0] or None
        fields["script_model_id"] = mark[1] or None
    if kind == PRESENTER:
        fields["avatar_prompt"] = str(entry.get("prompt") or "").strip()
    else:
        fields["use_brand_avatar"] = True  # PR A: the animated avatar is the brand's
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
        return "" if brand_ready else NO_BRAND_LINE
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


#: The avatar panel's text field.
SCRIPT_FIELD_ID = "q-avatar-script"


def focus_script_field() -> str:
    """The focus on «Escribe lo que dirá tu avatar» as soon as the panel has drawn it: it
    tries again each frame, for up to ~2 s, until the field exists."""
    return (
        "(function () { var tries = 0; (function go() {"
        f" var el = document.getElementById('{SCRIPT_FIELD_ID}');"
        " if (el) { el.focus(); return; }"
        " if (++tries < 120) window.requestAnimationFrame(go); })(); })()"
    )


def focus_script(step: int) -> str:
    """The focus on the step's first field once it shows (an `rx.call_script`)."""
    return focus_id(STEP_FIELD_IDS.get(int(step), STEP_FIELD_IDS[1]))


# -- what «+ Avatar» offers -------------------------------------------------------------


def kind_rows(enabled: Mapping[str, bool], chosen: str) -> list[dict[str, str]]:
    """The two kinds as the panel offers them: a kind whose switch is off is shown
    «Pronto» and cannot be chosen."""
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
    """Why «+ Avatar» is off ("" = on): both kinds «Pronto», 3 on this video, or
    today's cap reached (with the ones already on the video). Unread numbers never stop it
    (`read` False): the server still checks at «Crear»."""
    if not any(enabled.get(kind) for kind in KINDS):
        return ALL_SOON_NOTE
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
    `switched_off` words), its presenter undescribed, its character missing or its rights
    unconfirmed, the brand's avatar not ready. A text past 30 s is `text_problem`'s."""
    kind = str(entry.get("kind") or PRESENTER)
    if not enabled.get(kind):
        return server.FIRST_CREATE_SWITCHED_OFF_TEXT
    if kind == PRESENTER:
        return "" if str(entry.get("prompt") or "").strip() else PROMPT_MISSING
    # PR A: an animated avatar is always the brand's (no upload of its own yet), so the
    # only thing it can lack is that the brand has none — never «sube la imagen»
    return "" if brand_ready else NO_BRAND_LINE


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


# -- what the month says of the avatars (m-25420979): approved texts, all here -------------

#: Beside «Crear» when the month's free video does not cover the avatars.
FOOT_NO_VIDEO_SECONDS = "No te alcanzan los segundos de video."
#: «Intentar de nuevo» refused for the month's video.
NOT_ENOUGH_SECONDS_TEXT = (
    "No te alcanzan los segundos de video de este mes para crear este avatar. No usamos "
    "ninguna vista previa. Quítalo y armamos tu video con lo demás."
)


def _day(renews: str) -> str:
    return renews or "próximo mes"


def _several_cost(uses: int, parts: int, tried: bool = False) -> str:
    """The cost of a «Crear» that uses more than one vista previa (before «Te quedan»)."""
    part = "cada parte que no probaste" if tried else "cada parte con IA"
    what = f"cada avatar y {part}" if parts else "cada avatar"
    return f"Ahora, al crear: {uses} vistas previas, una por {what}."


def _short_previews(
    uses: int, left: int, avatars: int, parts: int, renews: str, tried: bool = False
) -> str:
    """The vistas previas reach some of what «Crear» makes, not all."""
    drop = uses - left
    if parts:
        named = "que no probaste" if tried else "con IA"
        remove = (
            f"Quita un avatar o una parte {named},"
            if drop == 1
            else f"Quita {drop} entre avatares y partes {named},"
        )
    else:
        remove = "Quita 1 avatar" if drop == 1 else f"Quita {drop} avatares"
    have = "te queda 1" if left == 1 else f"te quedan {left}"
    return (
        f"Crear tu video usa {uses} vistas previas y este mes {have}. {remove} o espera al "
        f"{_day(renews)}."
    )


def _no_previews(
    quota: int, avatars: int, parts: int, renews: str, own_media: bool, tried: bool = False
) -> str:
    """No vista previa left: the month's words and the way to make the video today."""
    who = "el avatar" if avatars == 1 else "los avatares"
    if parts:
        named = "que no probaste" if tried else "con IA"
        who += f" y la parte {named}" if parts == 1 else f" y las partes {named}"
    if not own_media and parts:
        way = f"Cambia {who} por fotos o videos tuyos para crear tu video ahora."
    else:
        way = f"Quita {who} para crear tu video ahora."
    if quota == 1:
        used = f"Ya usaste tu vista previa de este mes. Vuelve el {_day(renews)}."
    else:
        used = f"Ya usaste tus {quota} vistas previas de este mes. Vuelven el {_day(renews)}."
    return f"{used} {way}"


def _short_video(avatars: int, seconds: int, free: int, renews: str) -> str:
    """The month's free video does not cover the avatars (only theirs are checked at
    «Crear»)."""
    one = avatars == 1
    if free <= 0:
        who = "el avatar" if one else "los avatares"
        return (
            f"Este mes no te quedan segundos de video libres. Vuelven el {_day(renews)}. "
            f"Quita {who} para crear tu video ahora."
        )
    subject = "Tu avatar usa" if one else "Tus avatares usan"
    have = "te queda 1 s libre" if free == 1 else f"te quedan {free} s libres"
    way = "Acorta lo que dice o quítalo" if one else "Acorta lo que dicen o quita uno"
    return f"{subject} unos {seconds} s de video y este mes {have}. {way} para crear tu video."


def _held_video(avatars: int, seconds: int, free: int, left: int, held: int) -> str:
    """The month's balance covers more than what is free: other videos' avatars, not
    approved yet, hold the rest. `left` is the balance the side panel says."""
    one = avatars == 1
    have = "te queda 1 s" if left == 1 else f"te quedan {left} s"
    if free <= 0 or held >= left:
        kept = "está apartado" if left == 1 else "están apartados"
        who = "el avatar" if one else "los avatares"
        return (
            f"Este mes {have} de video, pero {kept} para otros videos que aún no apruebas. "
            f"Quita {who} para crear tu video ahora."
        )
    subject = "Tu avatar usa" if one else "Tus avatares usan"
    kept = "1 s está apartado" if held == 1 else f"{held} s están apartados"
    way = "Acorta lo que dice o quítalo" if one else "Acorta lo que dicen o quita uno"
    return (
        f"{subject} unos {seconds} s de video. Este mes {have}, pero {kept} para otros videos "
        f"que aún no apruebas. {way} para crear tu video."
    )


def approval_warning(quota: Any, seconds: int, avatars: int) -> str:
    """A Clip with avatars and AI parts that «Crear» accepts but could not be approved
    today: `seconds` (its parts' and avatars') pass `AvatarQuota.left`, what approval
    checks (`creations.py`, `_charge_videos`: `video_shortfall` of this Clip's sum against
    `videos_left`; what other videos hold is not taken off). "" when it fits, with no
    limit or unread, or in a plan that counts videos. It never turns «Crear» off."""
    if quota is None or quota.left is None or not quota.video_in_seconds:
        return ""
    if seconds <= quota.left:
        return ""
    have = "te queda 1 s" if quota.left == 1 else f"te quedan {quota.left} s"
    whose = "tu avatar" if avatars == 1 else "tus avatares"
    says = "dice" if avatars == 1 else "dicen"
    return (
        f"Este video usa unos {seconds} s y este mes {have}: todavía no te alcanza para "
        f"aprobarlo. Quita un avatar o una parte con IA, o acorta lo que {says} {whose}."
    )


def approve_line(
    head: str,
    *,
    avatars: int,
    seconds: int,
    month: str,
    parts: int = 0,
    parts_seconds: int = 0,
    parts_note: str = "",
) -> str:
    """«Después, al aprobar» with avatars: their seconds are charged then too. `month` is
    « Este mes te quedan 40 s.» or "" (no limit, or unknown)."""
    whose = "tu avatar" if avatars == 1 else "tus avatares"
    mine = "tu parte con IA" if parts == 1 else "tus partes con IA"
    if not parts:
        return f"{head}: unos {seconds} s de video, los de {whose}.{month}"
    return (
        f"{head}: unos {parts_seconds + seconds} s de video: {parts_seconds} s de "
        f"{mine}{parts_note} y unos {seconds} s de {whose}.{month}"
    )


# -- the vistas previas each avatar uses (m-25420979) -----------------------------------


@dataclass(frozen=True)
class Previews:
    """The month's vistas previas (`ClipAvatarService.create_preview_use`). `left` —
    «te quedan» — is what is left BEFORE the tap that spends; `renews` the day as the
    owner reads it («1 de enero», "" when unknown)."""

    left: int
    quota: int
    unlimited: bool = False
    renews: str = ""

    @property
    def counted(self) -> bool:
        """There is a number to say and to block on."""
        return not self.unlimited and self.quota > 0


#: Under the cost, before «Crear».
AVATAR_NOT_COUNTED_LINE = "Si un avatar no se puede crear, te devolvemos su vista previa."


def create_uses(avatars: int, parts: int = 0) -> int:
    """What this «Crear» uses: one per avatar (the server's price) and per AI part it
    makes."""
    return avatars * server.clip_avatar_block_price().videos + parts


def create_cost_line(
    previews: Previews | None, avatars: int, parts: int = 0, *, tried: bool = False
) -> str:
    """Before «Crear», with an avatar on the video ("" without one). The count of what is
    left is said only when it is known and there is something left. `parts`: the AI parts it
    makes; `tried`: at least one more is already paid by a live try."""
    if avatars <= 0:
        return ""
    uses = create_uses(avatars, parts)
    line = "Usa 1 vista previa." if uses == 1 else _several_cost(uses, parts, tried)
    if previews is None or not previews.counted or previews.left <= 0:
        return line
    left = "Te queda 1." if previews.left == 1 else f"Te quedan {previews.left}."
    return f"{line} {left}"


def create_block(
    previews: Previews | None,
    avatars: int,
    parts: int = 0,
    *,
    own_media: bool = True,
    tried: bool = False,
) -> tuple[str, str]:
    """Why «Crear» is off for the vistas previas with an avatar on the video — (body, beside
    the button); ("", "") when they reach, when the number is unknown (the server still
    checks) or without an avatar.
    `parts`: the AI parts it makes; `tried`: at least one more is paid by a live try."""
    if avatars <= 0 or previews is None or not previews.counted:
        return "", ""
    uses = create_uses(avatars, parts)
    if uses <= previews.left:
        return "", ""
    if previews.left > 0:
        body = _short_previews(uses, previews.left, avatars, parts, previews.renews, tried)
        return body, reel_parts_vm.FOOT_SHORT
    body = _no_previews(previews.quota, avatars, parts, previews.renews, own_media, tried)
    return body, reel_parts_vm.FOOT_NO_PREVIEWS


def seconds_block(
    quota: Any, avatars: int, seconds: int, renews: str = "", left: int | None = None
) -> tuple[str, str]:
    """Why «Crear» is off for the month's video — (body, beside the button). The server's
    own count at «Crear» (`_refuse_without_quota`): the avatars' seconds against
    `AvatarQuota.free`, what is left minus what other avatars not approved yet hold. AI
    parts are not checked at «Crear», so they are not here: the screen is never stricter
    than the server. `quota` None or `free` None (unread, no limit) never blocks, nor does
    a plan that counts videos (no words for it: the server checks at «Crear»). `left` is
    the balance to name when something is held (default: `quota.left`)."""
    if avatars <= 0 or quota is None or quota.free is None or not quota.video_in_seconds:
        return "", ""
    if seconds <= quota.free:
        return "", ""
    balance = quota.left if left is None else left
    if quota.pending_seconds > 0 and balance > 0:
        body = _held_video(avatars, seconds, quota.free, balance, quota.pending_seconds)
    else:
        body = _short_video(avatars, seconds, quota.free, renews)
    return body, FOOT_NO_VIDEO_SECONDS


# -- «Crear» ----------------------------------------------------------------------------

#: Deivid: after «Crear» the owner goes to «Por aprobar» (no waiting screen in the editor).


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
#: The server's own words say «toca «Quitar avatar»» (`KIND_CHANGE_TEXT`): the button matches.
REMOVE = "Quitar avatar"
#: Beside «Quitar avatar», on its row, as the cost is beside «Intentar de nuevo».
REMOVE_NOTE = "Gratis. Armamos tu video con lo demás."
#: In its place when the avatar came out too long (`clip_too_long`): it was made, so its
#: vista previa stays used.
REMOVE_TOO_LONG_NOTE = (
    "Quitarlo es gratis, pero su vista previa ya se usó. Armamos tu video con lo demás."
)
#: Accessible names (the visible words are the same, `aria-label` adds which avatar).
RETRY_ARIA = "Intentar de nuevo: {name}"
REMOVE_ARIA = "Quitar avatar: {name}"
#: When an avatar fails while «Por aprobar» is open (announced, toast and the browser's
#: notification, once per failure).
LANDED_BLOCK_FAILED = (
    "Uno de tus avatares no se pudo crear. Entra a Por aprobar para intentarlo de nuevo o quitarlo."
)
#: While an action runs on that avatar.
BUSY = "Un momento…"
#: Said once the action went through (the card reads again right after).
RETRIED_LINE = "Estamos creando tu avatar de nuevo."
# (`REMOVED_LINE` below is the editor's own, with `{n}`: another name, never the same one)
WAIT_REMOVED_LINE = "Quitaste el avatar. Armamos tu video con lo demás."
#: When the Clip leaves the wait while «Por aprobar» is open (toast + the browser's
#: notification, as a piece of the generator).
LANDED_READY = "Tu video con avatar está listo. Revísalo en Por aprobar."
LANDED_FAILED = "Tu video con avatar no se pudo armar. El detalle está en Por aprobar."
#: The same, said on a screen that already shows it (the browser's notification keeps
#: the lines above): the piece's page for its first video, and the box with its buttons.
LANDED_READY_HERE = "Tu video con avatar está listo. Ya puedes revisarlo."
LANDED_FAILED_HERE = "Tu video con avatar no se pudo armar. Aquí te contamos qué pasó."
LANDED_BLOCK_FAILED_HERE = "Uno de tus avatares no se pudo crear. Inténtalo de nuevo o quítalo."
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
    sábado 28 de noviembre a las 3:40 p. m., no armamos este video y te devolvemos sus
    vistas previas.» (a Clip that never delivered gives every child's back:
    `refund_clip_previews_in_session`)."""
    if when is None:
        return ""
    return (
        f"Si no eliges antes del {day_time_text(when)}, no armamos "
        "este video y te devolvemos sus vistas previas."
    )


def day_time_text(when: datetime) -> str:
    """«sábado 28 de noviembre a las 3:40 p. m.» (`when` already in the business's zone)."""
    hour = when.hour % 12 or 12
    half = "a. m." if when.hour < 12 else "p. m."
    day = f"{_WEEKDAYS[when.weekday()]} {when.day} de {_MONTHS[when.month - 1]}"
    return f"{day} a las {hour}:{when.minute:02d} {half}"


def retry_cost(cap: int, previews: Previews | None = None) -> str:
    """Beside «Intentar de nuevo», on the same row (D5: no confirmation window, the cost is
    said before the tap): «Usa 1 vista previa (te quedan 12) y 1 de tus 3 avatares de hoy.»
    «Te quedan» is before this tap; without a number (unknown, no limit) it is left out."""
    left = ""
    if previews is not None and previews.counted and previews.left > 0:
        word = "te queda 1" if previews.left == 1 else f"te quedan {previews.left}"
        left = f" ({word})"
    return f"Usa {create_uses(1)} vista previa{left} y 1 de tus {_avatars(int(cap))} de hoy."


def retry_no_previews(renews: str = "") -> str:
    """No vista previa left: «Intentar de nuevo» is off, and what the owner can do."""
    return (
        f"Este mes no te quedan vistas previas. Vuelven el {renews or 'próximo mes'}. "
        "Quita el avatar y armamos tu video con lo demás."
    )


def previews_spent(previews: Previews | None) -> bool:
    return previews is not None and previews.counted and previews.left < create_uses(1)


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
    too_long = getattr(block, "failure_code", None) == "clip_too_long"
    return {
        "clip_id": clip_id,
        "block_id": str(getattr(block, "block_id", "") or ""),
        "name": f"Avatar {n} · {KIND_LABELS.get(kind, KIND_LABELS[PRESENTER])}",
        "state": state,
        "text": words,
        "retry": "1" if "retry" in actions else "",
        "remove": "1" if "remove" in actions else "",
        "remove_note": REMOVE_TOO_LONG_NOTE if too_long else REMOVE_NOTE,
    }


def wait_card(
    wait: Any, *, wait_until: datetime | None = None, recovering: bool = False
) -> dict[str, str]:
    """The card's line for a Clip with avatars (`ClipWait`): its state's tone and label,
    the server's `owner_text`, «Necesita tu atención» and, with `block_failed`, until when
    it waits (`wait_until`, already in the business's zone). While the avatars are being
    made (`waiting_blocks`) the ticket's own words replace the server's — they say the
    same, and the server's «Puedes salir: tu video te espera en Por aprobar» reads odd
    once the owner IS in «Por aprobar». `recovering` (m-25419940): a paid video of this Clip
    is being recovered by itself, and the card says so instead."""
    state = str(getattr(wait, "state", "") or "")
    words = str(getattr(wait, "owner_text", "") or "")
    waiting = PREVIEW_RECOVERING_TEXT if recovering else LEARNING_LINE
    return {
        "clip_id": str(getattr(wait, "clip_id", "") or ""),
        "state": state,
        "label": STATE_LABELS.get(state, ""),
        "tone": STATE_TONES.get(state, "neutral"),
        "text": waiting if state == "waiting_blocks" else words,
        "attention": "1" if getattr(wait, "needs_attention", False) else "",
        "until": wait_until_line(wait_until) if state == "block_failed" else "",
        "polls": "1" if polls(state) else "",
    }


#: The queue is off, said on THIS card: the Clip already waits for an avatar, so the server's
#: `QUEUE_OFF_TEXT` («arma tu video con tus fotos y videos») would send the owner the wrong way.
QUEUE_OFF_AVATAR_TEXT = (
    "Ahora no podemos crear avatares. Inténtalo más tarde, o quita el avatar y armamos tu "
    "video con lo demás."
)


#: The text of each refusal of `retry_block`, by the server's stable `code`; every text is
#: the server's own (`clip_avatar`) except the queue's, which this card words itself.
def _refusal_texts() -> dict[str, str]:
    return {
        "queue_off": QUEUE_OFF_AVATAR_TEXT,
        "too_long": server.TOO_LONG_TEXT,
        "kind_change": server.KIND_CHANGE_TEXT,
        # what `retry_block` itself raises: it offers «Quitar» as the way out
        "switched_off": server.FIRST_CREATE_SWITCHED_OFF_TEXT,
        "block_not_failed": server.BLOCK_NOT_FAILED_TEXT,
        "clip_not_waiting": server.CLIP_NOT_WAITING_TEXT,
    }


def queue_off_text() -> str:
    """Why «Intentar de nuevo» is off while the generation queue is off (the server's)."""
    return _refusal_texts()["queue_off"]


def retry_off_reason(
    *, day_left: int, queue_on: bool, cap: int, previews: Previews | None = None
) -> str:
    """Why «Intentar de nuevo» is off ("" = it is on): the generation queue is off, no
    vista previa is left (said before the day's cap: tomorrow would not be enough), or
    today's avatars are spent. An off button never calls the server."""
    if not queue_on:
        return queue_off_text()
    if previews is not None and previews_spent(previews):
        return retry_no_previews(previews.renews)
    if day_left == 0:
        return retry_spent(cap)
    return ""


def action_refusal_text(
    exc: BaseException, cap: int = server.AVATAR_DAILY_CAP, renews: str = ""
) -> str:
    """«Intentar de nuevo» / «Quitar avatar» refused: the text of its `code` (`queue_off`,
    `too_long`, `kind_change`, `switched_off`, `block_not_failed`…), else the server's own
    `owner_message`, else a plain line. Not enough creations has its own, and the day's cap
    says what the row already says (`retry_spent`): the server's own words promise «tu
    video queda guardado», which is false for a video waiting on this avatar."""
    if type(exc).__name__ == "NotEnoughCreations":
        if getattr(exc, "missing_previews", 0) > 0:
            return retry_no_previews(renews)
        return NOT_ENOUGH_SECONDS_TEXT
    code = str(getattr(exc, "code", "") or "")
    if code == server.AVATAR_DAILY_CAP_CODE:
        return retry_spent(cap)
    known = _refusal_texts().get(code)
    if known:
        return known
    words = getattr(exc, "owner_message", "")
    if isinstance(words, str) and words.strip():
        return words
    return ACTION_FAILED


ACTION_FAILED = "No pudimos hacerlo ahora. Inténtalo de nuevo en un momento."


# -- the avatar as a block of the track (PR A of m-25112921, Deivid 2026-12-19) -----------
#
# An avatar sits on «Fotos y videos» as a token `avatar-<uid>` in the Clip's order, next to
# the AI parts' `ai:<uid>`: the owner moves it, removes it and stretches its two bars on
# the timeline. The server takes NO length for it — the video lasts what its voice lasts —
# so the block's seconds are the SCREEN's: they say how much text fits (`fit_line`) and
# «Crear» waits while the estimate of the text passes them (`long_line`). They are never
# sent. A new block starts at 5 s, or at its text's estimate when it already has a text.

SECONDS_MIN = 1
SECONDS_MAX = MAX_SECONDS
SECONDS_DEFAULT = 5
#: The entry's mark ("1") once the owner sizes the block by hand: its text stops moving its
#: time. The screen's only (`request_fields` never sends it).
BY_HAND = "by_hand"
#: The server's reading speed (`creations.CHARS_PER_SECOND`: 1 s for each 15 characters).
CHARS_PER_SECOND = int(server.CHARS_PER_SECOND)
NAME = "Avatar {n}"
#: The preview's mark over an avatar (the AI parts' guide, #915): nothing is created yet.
PREVIEW_MARK = "Avatar {n} · se crea al tocar «Crear»"
NOT_CREATED_LINE = "Se crea al tocar «Crear»"
ADDED_LINE = "Pusiste un avatar. Escribe lo que dirá."
REMOVED_LINE = "Quitaste el avatar {n}."
SECONDS_LINE = "El avatar {n} ahora dura {s} s."
SECONDS_LABEL = "Tiempo para que hable"
SECONDS_HELP = "De 1 a 30 s. También puedes arrastrar sus barras en la línea de tiempo."
#: Beside the fit line: how much of that time the text takes (its estimate).
USED_LINE = "Llevas unos {e} s de {s} s."
USED_LINE_ONE = "Llevas {e} s de {s} s."  # one second is not «unos»
#: Under the text while the time follows it, without and with a text.
FOLLOWS_EMPTY_LINE = "El tiempo se ajusta solo a lo que escribas."
FOLLOWS_LINE = "Tu texto dura unos {e} s. El tiempo se ajusta solo."
FOLLOWS_LINE_ONE = "Tu texto dura {e} s. El tiempo se ajusta solo."
#: In place of `SECONDS_HELP` once the owner sized the block.
BY_HAND_HELP = "Tú elegiste este tiempo: ya no cambia con el texto."
#: The button of the long-text warning: the time becomes what the text lasts.
GIVE_LABEL = "Darle {e} s"
#: The brand's avatar speaks (no checkbox: with an animated avatar it is the only way here).
BRAND_LINE = "Habla el avatar de tu marca."
NO_BRAND_LINE = "Tu marca todavía no tiene avatar. Créalo en Tu marca y vuelve aquí."
GO_BRAND_LABEL = "Ir a Tu marca"
#: Under a reason of «Crear» that is about one avatar: it chooses that block.
GO_TO_AVATAR_LABEL = "Ir a ese avatar"
#: What a screen reader says of each bar, and its value (as an AI part's).
HANDLE_NAMES = {
    "start": "Tiempo para que hable el avatar {n} (barra de inicio)",
    "end": "Tiempo para que hable el avatar {n} (barra de final)",
}
HANDLE_VALUE = "{n} segundos, del segundo {desde} al {hasta} de tu video"
#: The bubble over a bar while it moves (the script only fills the numbers in).
BUBBLE_WORDS = {
    "bubble": "{n} s · {desde} a {hasta}",
    "ten": f"{SECONDS_MAX} s · lo más que dura un avatar",
    "room": "Tu video llegó a 60 s",
    "min": "1 s · lo mínimo",
}
#: The reasons of the track's caps, said above «Agregar».
FULL_CHILDREN_LINE = (
    f"Tu video ya tiene {AI_CHILDREN_MAX} entre partes con IA y avatares, el máximo. "
    "Quita uno para agregar otro."
)
NO_ROOM_LINE = "Tu video ya dura 60 s, el máximo. Acorta o quita un bloque para agregar un avatar."
FULL_BLOCKS_LINE = (
    f"Tu video ya tiene {server.SEGMENTS_MAX} bloques, el máximo. Quita uno para agregar un avatar."
)
#: «Sigue a la anterior» right after an avatar (the server's `extend_needs_block_before`).
EXTEND_AFTER_AVATAR = (
    "«Sigue a la anterior» necesita una parte con IA justo antes. "
    "Después de un avatar elige «Nueva»."
)


def clamp_seconds(raw: object, *, default: int = SECONDS_DEFAULT) -> int:
    """Whole seconds from 1 to 30 out of whatever came (a drag's float, a typed string)."""
    try:
        value = float(str(raw).strip().replace(",", "."))
    except (TypeError, ValueError):
        return default
    if value != value or value in (float("inf"), float("-inf")):
        return default
    return max(SECONDS_MIN, min(SECONDS_MAX, int(value + 0.5)))


def estimate(script: str) -> int:
    """How long the script lasts read aloud: the server's own count (`script_seconds`), at
    least 1 s — `max(1, ceil(characters / 15))`."""
    return max(1, script_seconds(script))


def start_seconds(script: str) -> int:
    """A new block's seconds: its text's estimate, or 5 s while it has none."""
    return clamp_seconds(estimate(script)) if str(script or "").strip() else SECONDS_DEFAULT


def follows_text(entry: Mapping[str, Any]) -> bool:
    """Whether the text still moves the block's time (the owner has not sized it by hand). An
    entry without the mark follows only while it has no text: one saved before the mark
    keeps the time it has."""
    mark = entry.get(BY_HAND)
    if mark is None:
        return not str(entry.get("script") or "").strip()
    return not mark


def seconds_of(entry: Mapping[str, Any]) -> int:
    """The block's seconds on the track (the screen's; the server never sees them). While
    the block is marked as following its text they are read from the text (`start_seconds`:
    up to 30 s, whatever room the video has — its own length says the 60 s), never from the
    stored ones."""
    if entry.get(BY_HAND) == "":
        return start_seconds(str(entry.get("script") or ""))
    return clamp_seconds(entry.get("seconds"), default=start_seconds(str(entry.get("script"))))


def chars_that_fit(seconds: int) -> int:
    return int(seconds) * CHARS_PER_SECOND


def fit_line(seconds: int) -> str:
    """Beside the text's field: «Caben unos 75 caracteres en 5 s»."""
    return f"Caben unos {chars_that_fit(seconds)} caracteres en {int(seconds)} s"


def long_line(seconds: int) -> str:
    """When the text lasts more than the block: «Tu texto dura unos 11 s. Acórtalo o estira
    el bloque.»; past the 30 s no block can give, there is no more time to offer."""
    if seconds > SECONDS_MAX:
        return f"Tu texto dura unos {int(seconds)} s y no cabe más tiempo. Acórtalo."
    return f"Tu texto dura unos {int(seconds)} s. Acórtalo o estira el bloque."


def block_seconds(entry: Mapping[str, Any]) -> int:
    """How long the avatar's block lasts on the track and in the video: with a text, what the
    text lasts read aloud (`estimate`) — the server builds the video with that, so the track
    matches it (Deivid, 2026-12-19: «el bloque se ajusta al texto»); without one, the seconds
    of its bars (the time it has to speak)."""
    script = str(entry.get("script") or "")
    return estimate(script) if script.strip() else seconds_of(entry)


def long_line_of(number: int, seconds: int) -> str:
    """The long-text reason of «Crear», naming the avatar."""
    words = f"El texto del avatar {int(number)} dura unos {int(seconds)} s"
    if seconds > SECONDS_MAX:
        return f"{words} y no cabe más tiempo. Acórtalo."
    return f"{words}. Acórtalo o estira el bloque."


def panel_lines(entry: Mapping[str, Any]) -> dict[str, str]:
    """The panel's words about the text and its time: `fit` and `used` under the field, and
    `help` under the time. Past 30 s the field has only its warning (`long_line`)."""
    script = str(entry.get("script") or "")
    need = estimate(script)
    seconds = seconds_of(entry)
    follows = follows_text(entry)
    fit = used = ""
    if script.strip() and need > SECONDS_MAX:
        pass
    elif not follows:
        fit = fit_line(seconds)
        line = USED_LINE_ONE if need == 1 else USED_LINE
        used = line.format(e=need, s=seconds) if script.strip() else ""
    elif script.strip():
        fit = (FOLLOWS_LINE_ONE if need == 1 else FOLLOWS_LINE).format(e=need)
    else:
        fit = FOLLOWS_EMPTY_LINE
    return {"fit": fit, "used": used, "help": SECONDS_HELP if follows else BY_HAND_HELP}


def text_problem(entry: Mapping[str, Any], number: int = 0) -> str:
    """ "" while the text fits the time the bars give it (or there is no text yet); else the
    line that says it does not — «Crear» waits for the text to fit. `number` names the avatar
    («El texto del avatar 2 dura…», for «Crear»'s reason); 0 is the panel's own line."""
    script = str(entry.get("script") or "")
    if not script.strip():
        return ""
    need = estimate(script)
    if need <= seconds_of(entry):
        return ""
    return long_line_of(number, need) if number else long_line(need)


def give_seconds(entry: Mapping[str, Any], clip_seconds: float) -> int:
    """What «Darle {E} s» would put on the bars: the text's estimate, inside 30 s and what the
    video's 60 s leave (0 = it cannot be given: nothing is offered)."""
    need = estimate(str(entry.get("script") or ""))
    top = max_seconds(need, clip_seconds, block_s=block_seconds(entry))
    return need if need <= top else 0


def track_item(entry: Mapping[str, Any], number: int) -> dict[str, object]:
    """The avatar as a block of the timeline (`timeline_items`' shape): kind `avatar`, from 0
    to its seconds (`block_seconds`) at ×1, a placeholder key no file has — which is also its
    id and its token in the Clip's order, as an AI part's `ai:<uid>` — and its number among
    the avatars."""
    uid = str(entry.get("uid") or "")
    seconds = float(block_seconds(entry))
    return {
        "id": placeholder_key(uid),
        "key": placeholder_key(uid),
        "kind": KIND,
        "src_start": 0.0,
        "src_end": seconds,
        "src_len": seconds,
        "dur": seconds,
        "speed": 1.0,
        "rotate": 0,
        "avatar": uid,
        "avatar_n": int(number),
    }


def name_of(number: int) -> str:
    return NAME.format(n=int(number))


def token_of(uid: str) -> str:
    """The avatar's token in the Clip's order and its block's id on the timeline."""
    return placeholder_key(uid)


def token_uid(token: str) -> str:
    """The avatar a token or block id names ("" = not an avatar's)."""
    return str(token)[len(PLACEHOLDER_PREFIX) :] if is_placeholder(token) else ""


def new_uid(entries: Sequence[Mapping[str, Any]]) -> str:
    """A uid none of `entries` has («a1», «a2»…)."""
    taken = {str(e.get("uid") or "") for e in entries}
    n = len(taken) + 1
    while f"a{n}" in taken:
        n += 1
    return f"a{n}"


def new_entry(entries: Sequence[Mapping[str, Any]], kind: str) -> dict[str, str]:
    """A new avatar: its kind, nothing written yet, 5 s."""
    return {
        "uid": new_uid(entries),
        "kind": kind if kind in KINDS else PRESENTER,
        "script": "",
        "prompt": "",
        "voice": VOICE_DEFAULT_ID,
        "brand": "",
        "image_key": "",
        "rights": "",
        "seconds": str(SECONDS_DEFAULT),
        BY_HAND: "",
    }


def max_seconds(seconds: int, clip_seconds: float, *, block_s: int | None = None) -> int:
    """The most the bars may give the avatar now: 30 s, or what the video's 60 s leave
    (`clip_seconds`: the whole video now, this block included at `block_s` — what it lasts
    on the track, which is its text's estimate when it has a text; else `seconds`)."""
    value = clamp_seconds(seconds)
    own = value if block_s is None else int(block_s)
    room = max(int(60.0 - float(clip_seconds) + 1e-6), 0)
    return max(min(SECONDS_MAX, own + room), value)


#: Why «+ 1 s» / «− 1 s» of the time to speak stop (said in sight beside the buttons).
MAX_LINE_SECONDS = "30 s es lo más que puede hablar un avatar."
VIDEO_FULL_LINE = "Tu video ya llega a 60 s, el máximo."
MIN_LINE = "1 s es lo menos que puede hablar un avatar."


def plus_why(seconds: int, clip_seconds: float, *, block_s: int | None = None) -> str:
    """Why «+ 1 s» cannot give more ("" = it can): the avatar's own 30 s, or the 60 s of
    the video that leave no room."""
    value = clamp_seconds(seconds)
    if value >= SECONDS_MAX:
        return MAX_LINE_SECONDS
    if value >= max_seconds(value, clip_seconds, block_s=block_s):
        return VIDEO_FULL_LINE
    return ""


def handle_fields(
    number: int,
    seconds: int,
    *,
    start_s: float,
    clip_seconds: float,
    block_s: int | None = None,
    before_frames: int = 0,
    after_frames: int = 0,
    fps: int = 30,
    free_frames: int = 0,
) -> dict[str, str]:
    """The row fields that draw the avatar's two bars: both change the time it has to speak
    (`seconds`, 1 to `max_seconds`) — the block does not move; with a text the block lasts
    what the text lasts (`block_s`). The pattern of an AI part's
    (`ai_block_vm.secs_handle_fields`), with the cap and the words of an avatar in
    `secs_data` for the script."""
    value = clamp_seconds(seconds)
    high = max_seconds(value, clip_seconds, block_s=block_s)
    begin = int(round(float(start_s)))
    text = HANDLE_VALUE.format(n=value, desde=begin, hasta=begin + value)
    data = {
        "before": max(int(before_frames), 0),
        "after": max(int(after_frames), 0),
        "fps": int(fps),
        "free": max(int(free_frames), 0),
        "cap": SECONDS_MAX,
        "words": BUBBLE_WORDS,
    }
    fields = {
        "handles": "1",
        "has_start": "1",
        "secs_data": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
        "start_off": "",
        "start_off_why": "",
        "end_off": "",
        "end_off_why": "",
    }
    for edge in ("start", "end"):
        fields.update(
            {
                f"{edge}_handle": HANDLE_NAMES[edge].format(n=number),
                f"{edge}_label": "",
                f"{edge}_text": text,
                f"{edge}_value": text,
                f"{edge}_now": str(value),
                f"{edge}_min": str(SECONDS_MIN),
                f"{edge}_max": str(high),
                f"{edge}_why": "q-tl-help-ai-seconds",
            }
        )
    return fields


def row_fields(
    item: Mapping[str, object],
    entry: Mapping[str, Any],
    *,
    start_s: float,
    clip_seconds: float | None,
    before_frames: int = 0,
    after_frames: int = 0,
    fps: int = 30,
    free_frames: int = 0,
) -> dict[str, str]:
    """What an avatar's row of the track adds to `timeline_vm.media_blocks`' row: its name,
    its panel title, its accessible name and, when the video's length is known, its bars."""
    number = int(item.get("avatar_n") or 1)  # type: ignore[call-overload]
    seconds = seconds_of(entry)
    lasts = block_seconds(entry)
    name = name_of(number)
    kind = KIND_LABELS.get(str(entry.get("kind") or PRESENTER), "")
    problem = text_problem(entry)
    aria = f"{name}, {kind}, dura {lasts} s. {NOT_CREATED_LINE}."
    if problem:
        aria = f"{aria} {problem}"
    fields = {
        "label": name,
        "name": aria,
        "panel": f"{name} · {lasts} s",
        "thumb": "",
        "secs": f"{lasts} s",
        "speed_tag": "",
        "handles": "",
        # the long-text warning shows amber (never colour alone: the name says it too)
        "warn": "1" if problem else "",
    }
    if clip_seconds is not None:
        fields.update(
            handle_fields(
                number,
                seconds,
                start_s=start_s,
                clip_seconds=clip_seconds,
                block_s=lasts,
                before_frames=before_frames,
                after_frames=after_frames,
                fps=fps,
                free_frames=free_frames,
            )
        )
    return fields


def extend_follows_avatar(
    segments: Sequence[Mapping[str, Any]], ai_parts: Sequence[Mapping[str, Any]]
) -> bool:
    """A part with IA «Sigue a la anterior» right after an avatar (the server refuses it:
    `extend part N right after an avatar`). `segments`: the recipe's, placeholders included;
    `ai_parts`: the entries as the brief carries them."""
    for at in range(1, len(segments)):
        key = str(segments[at - 1].get("key") or "")
        if not is_placeholder(key):
            continue
        mine = str(segments[at].get("key") or "")
        if not mine.startswith("ai_part:"):
            continue
        try:
            entry = int(mine.split(":", 1)[1])
        except ValueError:
            continue
        if 0 <= entry < len(ai_parts) and str(ai_parts[entry].get("mode") or "") == "extend":
            return True
    return False


def track_problem(
    entries: Sequence[Mapping[str, Any]],
    segments: Sequence[contract.SourceSegment],
    effects: Sequence[contract.EffectUse],
    *,
    enabled: Mapping[str, bool],
    brand_ready: bool,
    used: int,
    cap: int,
    read: bool = True,
    ai_parts: bool = False,
    extend_after: bool = False,
    numbers: Mapping[str, int] | None = None,
) -> tuple[str, str]:
    """Why «Crear» cannot take the avatars yet — `(words, uid)`; ("", "") when it can. The
    server checks the same before it writes anything: this says it first, in its words.
    `numbers`: each avatar's uid → its number on the track, so a reason names it («El texto
    del avatar 2 dura…») and the screen can choose that block when it is tapped.

    More than 3 avatars, today's cap (with the ones already on the video), each avatar's own
    problem (its kind off, a text of more than 30 s, its presenter, its character), a text
    that lasts more than its block (this screen's), the owner's own photos and videos under
    3 s (not when AI parts are there: they count as the owner's own, ADR 50 §14.6), smoke,
    embers or steam over an avatar, and a part «Sigue a la anterior» right after one."""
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
    names = numbers or {}
    for entry in written:
        uid = str(entry.get("uid") or "")
        problem = entry_problem(entry, enabled=enabled, brand_ready=brand_ready)
        if problem == PROMPT_MISSING and uid in names:
            problem = f"Describe cómo es el presentador del avatar {names[uid]}."
        if problem:
            return problem, uid
    for entry in written:
        uid = str(entry.get("uid") or "")
        problem = text_problem(entry, names.get(uid, 0))
        if problem:
            return problem, uid
    if not ai_parts and own_seconds(segments) < LOCAL_TOTAL_MIN_S - 1e-6:
        return server.NEEDS_OWN_MEDIA_TEXT, ""
    if effects_crossing(effects, segments):
        return server.AVATAR_EFFECT_TEXT, ""
    if extend_after:
        return EXTEND_AFTER_AVATAR, ""
    return "", ""


def add_off_reason(
    enabled: Mapping[str, bool],
    *,
    count: int,
    children: int,
    blocks: int,
    room_s: int,
    used: int,
    cap: int,
    read: bool = True,
) -> str:
    """Why «Agregar → Avatar» is off ("" = on): both kinds «Pronto», 3 on this video,
    today's cap, 6 children of IA (parts and avatars together), 8 blocks, no second left
    under 60 s. `read` False: the day's count could not be read — it never stops the avatar
    (the server checks again at «Crear»)."""
    reason = add_reason(enabled, count=count, used=used, cap=cap, read=read)
    if reason:
        return reason
    if blocks >= server.SEGMENTS_MAX:
        return FULL_BLOCKS_LINE
    if children >= AI_CHILDREN_MAX:
        return FULL_CHILDREN_LINE
    if room_s < SECONDS_MIN:
        return NO_ROOM_LINE
    return ""
