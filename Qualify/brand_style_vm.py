"""«El estilo de tu marca» in Tu marca (m-25042545): the brand's history as rows to draw.
Pure: no database, no Reflex."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, tzinfo

from qualify_api.creative.brand_style import StyleActivation

from .whatsapp_menu_vm import local_long_date

TITLE = "El estilo de tu marca"
SUBTITLE = "Así salen tus imágenes nuevas."
IN_USE = "En uso"
PREVIOUS_TITLE = "Estilos anteriores"
OTHERS_LABEL = "Ver otras opciones"
ONLY_ONE = "Si cambias de estilo, este queda guardado aquí para que puedas volver."
BACK_LABEL = "Volver a este"
MORE_LABEL = "Ver más estilos"
LOAD_FAILED = "No pudimos cargar el estilo de tu marca. Inténtalo de nuevo."
DIALOG_TITLE = "¿Volver a este estilo?"
DIALOG_BODY_START = "Tus imágenes nuevas saldrán con «"
DIALOG_BODY_END = "». Las que ya creaste no cambian, tampoco las aprobadas ni las programadas."
CANCEL_LABEL = "Cancelar"
CONFIRM_LABEL = "Volver a este estilo"
FAILED = "No pudimos volver a ese estilo. Sigues con el de ahora. Inténtalo de nuevo en un momento."
UNCONFIRMED = "No pudimos confirmar el cambio. Toca «Reintentar» para ver qué estilo está en uso."
IMAGES_NOTE = "Son los fondos que usamos en tus imágenes nuevas."
#: Previous styles in view before «Ver más estilos».
SHOWN = 3


def images_title(total: int) -> str:
    return (
        "Ver la imagen de este estilo"
        if total == 1
        else (f"Ver las imágenes de este estilo ({total})")
    )


def done(name: str) -> str:
    return f"Listo, tus imágenes nuevas saldrán con «{name}»."


def asset_gone(name: str) -> str:
    return (
        f"No puedes volver a «{name}» porque usa una imagen que ya quitaste. "
        "Tu estilo de ahora sigue igual. Si lo necesitas, escríbenos."
    )


def style_rows(
    history: Sequence[StyleActivation], zone: tzinfo, today: date
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """(the style in use, the ones used before) from the history, newest first. Each previous
    style appears once, with the last time it was chosen. ({}, []) with no history."""
    rows: dict[str, dict[str, str]] = {}
    for line in history:
        version_id = str(line.version_id)
        if version_id in rows:
            continue
        when = local_long_date(line.activated_at, zone, today)
        rows[version_id] = {
            "id": version_id,
            "name": line.name,
            "date": f"Usado desde el {when}" if rows else f"Desde el {when}",
            "label": f"{CONFIRM_LABEL}: {line.name}, usado desde el {when}",
            "background": str(line.colors.get("background", "")),
            "surface": str(line.colors.get("surface", "")),
            "accent": str(line.colors.get("accent", "")),
        }
    ordered = list(rows.values())
    return (ordered[0], ordered[1:]) if ordered else ({}, [])
