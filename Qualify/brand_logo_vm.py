"""The logo proposed from the social profile picture (m-25195038): its copy and the one
rule that decides what the card can offer, without Reflex."""

from __future__ import annotations

from qualify_api.creative import logo_palette

from .brand_minimal_vm import NETWORK_LABELS

#: The shortest side the profile picture needs to work as a logo. NOT YET MEASURED.
MIN_LOGO_PHOTO_SIDE = 320

TITLE = "Tu logo"
ASK = "Encontramos esta imagen en tu perfil de {network}. ¿Es tu logo?"
YES_LABEL = "Sí, es mi logo"
OTHER_LABEL = "Subir otro logo"
#: The Alta's review, where nothing is uploaded.
NOT_MINE_LABEL = "No es mi logo"
NOT_LOADED_TEXT = "No pudimos cargar tu marca. Recarga la página e inténtalo de nuevo."
COLOURS_TEXT = "Sacamos estos colores de tu logo. Puedes cambiarlos cuando quieras."
USE_COLOURS_LABEL = "Usar estos colores"
OTHER_COLOURS_LABEL = "Elegir otros"
DONE_TEXT = "Listo. Con tu logo ya podemos mostrarte cómo se vería tu marca."
SMALL_TEXT = (
    "La imagen de tu perfil es muy pequeña para usarla como logo. Sube tu logo en mejor calidad."
)
UNSEEN_TEXT = "No pudimos ver tu perfil de {network}. Sube tu logo aquí."
NO_PICTURE_TEXT = "Sube tu logo para que tus publicaciones salgan con tu marca."
UPLOAD_LABEL = "Subir logo"

#: Why the picture is not offered ("" = it is).
PROBLEM_SMALL = "small"
PROBLEM_UNSEEN = "unseen"
PROBLEM_NONE = "none"


def photo_id(network: str, handle: str) -> str:
    """Which picture the owner turned down in this session."""
    return f"{network}/{handle}"


def editor_card_shown[B](*, offered: B, closed: B, missing: B, from_photo: B, waiting: B) -> B:
    """Whether the card is on «Tu marca»: until the logo is there, or while a confirmed
    picture is `waiting` (being saved, or its colours not answered yet). Only `&` and `|`,
    so the same rule takes the page's vars and, in tests, plain booleans."""
    return offered & closed & (missing | (from_photo & waiting))


def logo_section_hidden[B](*, card_shown: B, no_extras: B) -> B:
    """«Logo» leaves the page only while the card stands in for it: its other elements
    have nowhere else to be seen."""
    return card_shown & no_extras


def photo_problem(*, network: str, handle: str, username: str, url: str, data: bytes | None) -> str:
    """What keeps the profile picture from being proposed. `handle` is the account that
    was read, `username` the one typed; `data` the picture's bytes, None when it could not
    be had. Whether it IS a logo is never guessed: only the owner answers that."""
    if network not in NETWORK_LABELS:
        return PROBLEM_NONE
    if not handle:
        return PROBLEM_UNSEEN if username.strip() else PROBLEM_NONE
    if data is None:
        return PROBLEM_UNSEEN
    if logo_palette.is_default_avatar_url(url) or logo_palette.is_placeholder_avatar(data):
        return PROBLEM_NONE
    side = logo_palette.shortest_side(data)
    if not side:
        return PROBLEM_UNSEEN
    return PROBLEM_SMALL if side < MIN_LOGO_PHOTO_SIDE else ""
