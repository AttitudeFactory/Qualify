"""Marca y acceso in the new style (m-25249767, docs/design-system.md §11.12-v).

The Brand Kit's outer pages (/brand, /brand/connect, /brand/manual, /brand/connect/setup)
and the access pages (/login, /forgot, /reset, /registro, /brand/start): a failed read of
the kit is its own face with «Reintentar», never empty steps as if nothing was saved;
every field has a visible label; no link wraps a button; one solid button per face."""

from __future__ import annotations

import json
from typing import Any

import pytest
import reflex as rx
from sqlalchemy.exc import SQLAlchemyError

from . import auth_pages
from . import brand_minimal as minimal
from . import creative_state as creative_state_module
from . import creative_wizard_pages as wiz
from .brand_minimal import page_faces
from .creative_state import CreativeState
from .not_found_page import NOT_FOUND_ACTION, not_found_index
from .test_brand_skeleton import _enter, entering, states  # noqa: F401 (fixtures)
from .test_creative_state import _state


def _rendered(component: rx.Component) -> str:
    return str(component)


def _shown(text: str, rendered: str) -> bool:
    return text in rendered or json.dumps(text)[1:-1] in rendered


def _down(*_args: object) -> Any:
    raise SQLAlchemyError("database down")


# --------------------------------------------------------------------------------------
# A failed read of the kit
# --------------------------------------------------------------------------------------


async def test_a_failed_kit_read_is_flagged_and_a_good_one_clears_it(monkeypatch) -> None:
    monkeypatch.setattr(creative_state_module, "brand_readiness", _down)
    state = _state(monkeypatch)
    await CreativeState.load_brand.fn(state)
    assert state.kit_load_failed and state.kit_error and not state.kit_loading

    monkeypatch.setattr(creative_state_module, "brand_readiness", lambda _t, _b: None)
    monkeypatch.setattr(creative_state_module, "load_kit_form", lambda _t, _b: None)
    await CreativeState.load_brand.fn(state)
    assert not state.kit_load_failed and state.kit_error == ""


async def test_an_unreadable_entry_never_opens_tus_redes_as_if_nothing_was_saved(
    entering: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entering.step = "logo"
    monkeypatch.setattr(minimal, "_read_entry", _down)
    events = await _enter(entering)
    assert entering.entry_failed and entering.entered and not entering.synced
    assert entering.step == "logo" and events == []  # no step decided, no redirect

    monkeypatch.setattr(minimal, "_read_entry", lambda _t: None)
    await _enter(entering)
    assert not entering.entry_failed


def test_brand_has_a_failed_face_that_hides_every_other() -> None:
    faces = page_faces()
    assert "entry_failed" in str(faces["failed"]) and "kit_load_failed" in str(faces["failed"])
    for name in ("ready", "answers", "review", "preparing", "steps"):
        assert "entry_failed" in str(faces[name]), name
    page = _rendered(minimal.brand_minimal_index())
    assert "Reintentar" in page and _shown(wiz.KIT_LOAD_FAILED, page)


@pytest.mark.parametrize("index", [wiz.brand_manual_index, wiz.brand_connect_index])
def test_the_wizards_retry_a_failed_read_instead_of_showing_the_steps(index: Any) -> None:
    page = _rendered(index())
    assert "Reintentar" in page and _shown(wiz.KIT_LOAD_FAILED, page)
    assert "window.location.reload()" in page
    # «Tu marca está lista» never stands over a failed read
    assert "kit_load_failed" in str(wiz._or_ready_frame(rx.fragment()))


def test_the_failed_read_copy_is_plain_spanish_and_says_what_to_do() -> None:
    text = wiz.KIT_LOAD_FAILED.lower()
    assert "reintentar" in text and "guardaste" in text
    for banned in ("error", "brand kit", "kit", "database", "load"):
        assert banned not in text, banned


# --------------------------------------------------------------------------------------
# Access pages
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("index", "labels"),
    [
        (auth_pages.login_index, ("Correo", "Contraseña")),
        (auth_pages.forgot_index, ("Correo",)),
        (auth_pages.reset_index, ("Nueva contraseña", "Repite la contraseña")),
        (auth_pages.signup_index, ("Nombre del negocio", "Correo del negocio", "Contraseña")),
    ],
)
def test_every_access_field_has_a_visible_label(index: Any, labels: tuple[str, ...]) -> None:
    page = _rendered(index())
    assert '"label"' in page or "label" in page
    for label in labels:
        assert _shown(label, page), label


def test_login_keeps_its_behaviour() -> None:
    """Visual only: the hidden `next`, the three notices, the handler and autocomplete."""
    page = _rendered(auth_pages.login_index())
    for piece in (
        "login_return",
        "login_email_hint",
        "login_notice",
        "current-password",
        "username",
        "Para abrir esa página, entra a tu cuenta. Al entrar, te llevamos de vuelta.",
    ):
        assert _shown(piece, page), piece


@pytest.mark.parametrize(
    "index",
    [
        auth_pages.login_index,
        auth_pages.forgot_index,
        auth_pages.reset_index,
        auth_pages.signup_index,
        auth_pages.brand_start_index,
        auth_pages.choose_business_index,
        not_found_index,
    ],
)
def test_no_link_wraps_a_button(index: Any) -> None:
    def walk(component: Any, inside_link: bool = False) -> None:
        name = type(component).__name__
        assert not (inside_link and name == "Button"), index.__name__
        link = inside_link or name == "Link"
        for child in getattr(component, "children", []) or []:
            walk(child, link)

    walk(index())


def test_a_face_with_one_action_makes_it_solid() -> None:
    """«Volver a iniciar sesión» after the recovery email and «Ya tengo mi código» after
    leaving the details are the only action on their face: solid, not soft."""
    sent = str(auth_pages.forgot_index())
    assert "Volver a iniciar sesi" in sent
    gate = auth_pages.access_gate("brand")
    rendered = str(gate)
    start = rendered.index("Ya tengo mi c")
    assert '"soft"' not in rendered[max(0, start - 400) : start]


def test_create_your_account_page_has_44px_controls_and_no_card_in_a_card() -> None:
    page = str(wiz.brand_connect_setup_index())
    assert page.count("q-card") == len(wiz.ACCOUNT_SETUP_INFO)
    assert "vídeo" not in page and "—" not in page
    assert page.count(str(auth_pages.T.TAP)) >= 2 + len(wiz.ACCOUNT_SETUP_INFO)
    # Qualify's own signup is «Crea tu cuenta»: this page must not repeat that title.
    assert not _shown("Crea tu cuenta", page)
    assert _shown("Primero, tu red social", page)


def test_a_failed_read_of_the_businesses_is_a_retry_never_an_empty_list() -> None:
    page = _rendered(auth_pages.choose_business_index())
    assert "Reintentar" in page and _shown(auth_pages.CHOOSE_LOAD_FAILED, page)
    assert "window.location.reload()" in page
    assert "no tienes" not in page.lower()
    # the list and the retry are two faces of one condition on the list's length
    assert "business_choices" in page and "length" in page


def test_the_404_has_one_solid_44px_link_home() -> None:
    page = _rendered(not_found_index())
    assert _shown(NOT_FOUND_ACTION, page) and str(auth_pages.T.TAP) in page
    assert '"soft"' not in page and "—" not in page


def test_elegir_negocio_has_three_faces_loading_failed_and_list() -> None:
    page = _rendered(auth_pages.choose_business_index())
    hydrated, empty = page.index("is_hydrated"), page.index("business_choices")
    spinner, failed = page.index("Buscando tus negocios"), page.index("Reintentar")
    list_ = page.index("Tus negocios")
    # loading comes first and is the only face outside the «hydrated» branch
    assert hydrated < spinner < empty < failed < list_
    assert "status" in page[hydrated:empty]
