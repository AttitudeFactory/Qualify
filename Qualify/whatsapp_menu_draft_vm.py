"""The menu's draft, as the editor writes and reads it (`docs/whatsapp-menu-autoguardado.md`):
the switch, the stored form, the times of the saver and what the owner is told. Pure, except for
the switch, which reads the environment on every call."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import MISSING, fields
from typing import Any, Final
from uuid import UUID

from .menu_map_vm import business_listed
from .whatsapp_form_vm import KEEP_MINE, USE_THEIRS
from .whatsapp_menu_undo import _ROWS, COMPUTED, Snapshot, _unzip
from .whatsapp_menu_vm import (
    KEEP_MINE_HINT,
    KIND_LABELS,
    SAVE_CONFLICT,
    USE_THEIRS_HINT,
    MenuForm,
    NodeForm,
)

#: `on` turns it on; anything else is off. Off, a stored draft is still opened.
MENU_AUTOSAVE_SWITCH: Final = "QUALIFY_MENU_AUTOSAVE"
#: For which businesses, as `QUALIFY_MENU_MAP_TENANTS`.
MENU_AUTOSAVE_TENANTS: Final = "QUALIFY_MENU_AUTOSAVE_TENANTS"

#: The shape of the stored form. A new field with a default keeps it; a renamed field, or one
#: that means something else, raises it and adds the step from the old number to `_UPGRADES`.
FORM_VERSION: Final = 1
_UPGRADES: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}

#: Seconds without changes before saving, and the most a change waits while typing goes on.
QUIET_S: Final = 1.5
LONGEST_S: Final = 10.0
#: The waits between the three attempts of one save.
RETRY_AFTER_S: Final = (0.5, 1.5)
#: After this long without a sign, the saver (or its write) was killed by a restart.
SAVER_LIFE_S: Final = 60.0

NOTE_SAVING: Final = "saving"
NOTE_SAVED: Final = "saved"
NOTE_FAILED: Final = "failed"
NOTE_BACK: Final = "back"  # opened from the draft
NOTE_CHOOSE: Final = "choose"  # nothing is saved until the owner chooses
NOTE_MANUAL: Final = "manual"  # the stored draft cannot be read, so it is not written over

SAVING: Final = "Guardando…"
SAVED: Final = "Guardado. Tus clientes todavía no ven estos cambios."
SAVED_UNFINISHED: Final = "Guardado. Completa lo marcado para poder publicar."
FAILED: Final = "No pudimos guardar tus últimos cambios. No cierres esta página."
RETRY: Final = "Reintentar"
BACK: Final = "Aquí están tus cambios sin publicar."
CHOOSE: Final = "Tus cambios no se están guardando. Elige con cuáles te quedas."
CHOOSE_BUTTON: Final = "Elegir"
MANUAL: Final = "Estos cambios no se guardan solos. Ve al paso 4 y toca «Guardar sin publicar»."
UNREADABLE: Final = (
    "No pudimos abrir tus cambios sin publicar, pero no se borraron. Recarga la página en un "
    "momento. Mientras tanto, ves la última versión guardada."
)
NEWER_SHOWN: Final = (
    "Este menú cambió desde otra pestaña u otro teléfono. Ahora ves lo más reciente."
)
FAILED_LEAVING: Final = (
    "No pudimos guardar tus últimos cambios en «{name}». Vuelve a ese menú, en el número donde "
    "estabas, y revísalo."
)
#: Said once: changing business again goes on without them.
FAILED_SWITCH: Final = (
    "No pudimos guardar tus últimos cambios en «{name}», así que sigues aquí. Si vuelves a "
    "cambiar de negocio sin guardarlos, se pierden."
)
FAILED_STAY: Final = "No pudimos guardar tus cambios, así que sigues aquí. Inténtalo de nuevo."

RETRY_GOING: Final = "going"
RETRY_DONE: Final = "done"  # and stored

#: What the choice card is about: a version, a draft of another tab, or the draft of this menu
#: while an older version is being changed.
OVER_VERSION: Final = ""
OVER_DRAFT: Final = "draft"
OVER_OWN_DRAFT: Final = "own"


def menu_autosave_on(tenant_id: UUID | str | None) -> bool:
    on = os.environ.get(MENU_AUTOSAVE_SWITCH, "").strip().lower() == "on"
    return on and business_listed(tenant_id, MENU_AUTOSAVE_TENANTS)


def stored_form(snapshot: Snapshot) -> dict[str, Any]:
    """A packed form (`whatsapp_menu_undo.pack`) as the JSON that is stored."""
    head, *nodes = map(_unzip, snapshot)
    return {**head, "nodes": nodes}


def _row(cls: type, data: Any) -> Any:
    if not isinstance(data, Mapping):
        raise ValueError(cls.__name__)
    row: dict[str, Any] = {}
    for f in fields(cls):
        if f.name in COMPUTED[cls]:
            continue
        if f.name in _ROWS:
            value = data.get(f.name, [])
            if not isinstance(value, list):
                raise ValueError(f.name)
            row[f.name] = [_row(_ROWS[f.name], item) for item in value]
            continue
        kind = {"str": str, "bool": bool}[str(f.type)]
        value = data.get(f.name, kind() if f.default is MISSING else f.default)
        if type(value) is not kind:
            raise ValueError(f.name)
        row[f.name] = value
    if cls is NodeForm and (not row["node_id"] or row["kind"] not in KIND_LABELS):
        raise ValueError("node")
    return cls(**row)


def read_form(form: Any, version: int) -> MenuForm | None:
    """A stored form, without the fields this code does not know and with the default of those it
    lacks. None: written by newer code, or not a form. Whoever gets None leaves it stored."""
    try:
        while version < FORM_VERSION:
            form, version = _UPGRADES[version](form), version + 1
        return _row(MenuForm, form) if version == FORM_VERSION else None
    except (KeyError, TypeError, ValueError):
        return None


def save_wait(now: float, first: float, last: float) -> float:
    """Seconds left before saving what was first changed at `first` and last at `last`."""
    return max(0.0, min(last + QUIET_S, first + LONGEST_S) - now)


def save_line(note: str, *, errors: bool) -> str:
    return {
        NOTE_SAVING: SAVING,
        NOTE_SAVED: SAVED_UNFINISHED if errors else SAVED,
        NOTE_FAILED: FAILED,
        NOTE_BACK: BACK,
        NOTE_CHOOSE: CHOOSE,
        NOTE_MANUAL: MANUAL,
    }.get(note, "")


def conflict_words(over: str, *, autosave: bool, typed: bool = True) -> list[str]:
    """The choice card: what happened, and each button with what it does, the main one first:
    «Volver a esos cambios» over the menu's own draft, else «Quedarme con lo mío». `typed`:
    something was changed in the older version; else the owner was about to make another from it."""
    if over == OVER_OWN_DRAFT and not typed:
        return [
            "Ya tienes cambios sin publicar en este menú.",
            "Volver a esos cambios",
            "Los abrimos como los dejaste.",
            "Reemplazarlos",
            "Vuelve a tocar lo que ibas a hacer. Esos cambios se pierden cuando lo guardes.",
        ]
    if over == OVER_OWN_DRAFT:
        return [
            "Ya tienes cambios sin publicar en este menú.",
            "Volver a esos cambios",
            "Se pierde lo que acabas de cambiar en esta versión.",
            "Reemplazarlos",
            "Se borran los cambios que tenías y se quedan los que acabas de hacer.",
        ]
    hint = KEEP_MINE_HINT
    if over == OVER_DRAFT:
        hint = "Se reemplaza lo que se guardó en la otra pestaña o teléfono."
    elif autosave:
        hint = "Tus cambios siguen sin publicar. La otra versión no se borra."
    return [SAVE_CONFLICT, KEEP_MINE, hint, USE_THEIRS, USE_THEIRS_HINT]
