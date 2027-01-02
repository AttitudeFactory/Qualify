"""CONS-16 (m-25418620): on the main screens at most one button is filled; an action
repeated on every card is soft, and «Descartar» closes the list (design-system §10.20-3)."""

from __future__ import annotations

import re
from typing import Any

import pytest
import reflex as rx

from . import (
    ad_enhancements_ui,
    approved_page,
    brand_kit_editor,
    catalog_page,
    catalog_whatsapp_page,
    clip_made_edit_view,
    clip_parts_wait_view,
    clip_wait_ui,
    creative_pages,
    creative_wizard_pages,
    leads_page,
    pinterest_ui,
    responder_page,
    seasonal_ui,
    settings_page,
    tiktok_ui,
    whatsapp_page,
    whatsapp_tab_chats,
    whatsapp_tab_menu,
    whatsapp_tab_payments,
)
from .catalog_gallery_page import _add_button
from .clip_parts_wait_state import ClipPartsWaitState
from .creative_state import REGENERATE_LABEL, CreativeState
from .leads_state import LeadsState
from .product_sticker_ui import product_start_card
from .seasonal_state import SeasonalState
from .test_campaigns_ui import _PostVar


def _buttons(node: Any) -> list[dict[str, Any]]:
    """Every button of a rendered tree (`cond` branches included), in document order."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("name") == "RadixThemesButton":
            found.append(node)
        for value in node.values():
            found += _buttons(value)
    elif isinstance(node, list | tuple):
        for value in node:
            found += _buttons(value)
    return found


def _variant(button: dict[str, Any]) -> str:
    """Radix's default, with no `variant`, is the filled one."""
    for prop in button["props"]:
        if prop.startswith("variant:"):
            return prop.removeprefix("variant:").strip('"')
    return "solid"


def _filled(component: rx.Component) -> list[dict[str, Any]]:
    return [b for b in _buttons(component.render()) if _variant(b) == "solid"]


@pytest.mark.parametrize("approved", [False, True])
def test_no_card_of_the_lists_has_a_filled_button_and_discard_is_last(approved: bool) -> None:
    card = creative_pages._gallery_card(_PostVar, approved=approved)
    buttons = _buttons(card.render())
    assert buttons and not _filled(card)
    assert "Descartar" in str(buttons[-1])
    assert "Descartar" not in str(buttons[:-1])


def test_the_decision_foot_approves_first_and_discards_last() -> None:
    own = _buttons(creative_pages._decision_buttons().render())
    assert [_variant(b) for b in own] == ["solid", "soft", "soft"]
    approve, again, discard = (str(b) for b in own)
    assert "approve_selected" in approve
    # the label is escaped twice in the rendered dict
    assert REGENERATE_LABEL in again.encode().decode("unicode_escape").encode().decode(
        "raw_unicode_escape"
    )
    assert "Descartar" in discard
    assert 'color:"gray"' in again and 'color:"gray"' in discard


def test_the_chosen_version_and_the_campaign_button_are_not_filled() -> None:
    assert not _filled(creative_pages._version_selector())
    assert not [b for b in _filled(creative_pages._campaign_field()) if "Crear" in str(b)]


def test_the_stickers_to_review_and_tu_marcas_start_cards_are_not_filled() -> None:
    review = rx.box(rx.foreach(SeasonalState.shelf, seasonal_ui._group))
    buttons = [str(b) for b in _buttons(review.render())]
    assert any(".approve" in b for b in buttons)
    # the delete confirmation keeps its filled red button
    filled = [str(b) for b in _filled(review)]
    assert not [b for b in filled if ".approve" in b or ".another" in b]
    assert not _filled(seasonal_ui._start_cards())
    assert not _filled(product_start_card())


def test_aprobados_fills_only_upload_and_galeria_body_add_is_soft() -> None:
    entry = [
        b
        for b in _buttons(approved_page.approved_index().render())
        if "open_story_upload" in str(b)
    ]
    assert [_variant(b) for b in entry] == ["solid"]
    add = _buttons(_add_button().render())
    assert [_variant(b) for b in add] == ["soft"]


def test_part_rows_and_the_clip_retry_are_soft() -> None:
    def buttons_of(row: Any) -> rx.Component:
        return rx.box(rx.foreach(row.buttons, lambda b: clip_parts_wait_view._button(b, row)))

    rows = rx.box(rx.foreach(ClipPartsWaitState.rows, buttons_of))
    buttons = _buttons(rows.render())
    assert buttons and {_variant(b) for b in buttons} == {"soft"}
    row = rx.Var.create({"block_id": "b", "clip_id": "c", "name": "n"})
    retry = clip_wait_ui._retry_button(row, rx.Var.create(False))
    assert _buttons(retry.render()) and not _filled(retry)


@pytest.mark.parametrize(
    "selector",
    [
        lambda: clip_made_edit_view._tab("change", "Cambiar"),
        creative_pages._version_selector,
    ],
)
def test_a_choice_is_one_soft_button_whose_look_changes(selector: Any) -> None:
    # two buttons under a `cond` would remount on a tap and drop the keyboard focus
    (button,) = _buttons(selector().render())
    assert _variant(button) == "soft"
    assert '"gray"' in str(button["props"]) and "LucideCheck" in str(button)


def test_a_passing_copy_version_shows_its_check_only_when_chosen() -> None:
    versions = rx.box(rx.foreach(CreativeState.draft.variants, creative_pages._variant_selector))
    rendered = str(versions.render())
    assert "LucideCircleCheck" not in rendered
    assert "LucideCheck" in rendered and "LucideTriangleAlert" in rendered


@pytest.mark.parametrize(
    "button",
    [creative_pages._approved_schedule_next, tiktok_ui._send_button],
)
def test_the_next_step_rests_while_a_text_is_being_edited(button: Any) -> None:
    main = [
        _variant(b)
        for b in _buttons(button().render())
        if "go_schedule" in str(b) or "solid" in _variant(b)
    ]
    assert len(main) == 1
    assert "edit_mode" in main[0] and "image_text_position" in main[0]
    # the trim hides the schedule card, but not the one that sends to TikTok
    trim = "editing" in main[0].replace("edit_mode", "")
    assert trim is (button is tiktok_ui._send_button)


def test_the_style_card_is_filled_only_when_nothing_else_is() -> None:
    def conditions(node: Any) -> list[str]:
        found: list[str] = []
        if isinstance(node, dict):
            if "card_soft" in str(node.get("cond_state", "")):
                found.append(node["cond_state"])
            for value in node.values():
                found += conditions(value)
        elif isinstance(node, list | tuple):
            for value in node:
                found += conditions(value)
        return found

    (condition,) = conditions(brand_kit_editor._summary_view().render())
    # no section open, and the logo card above shows no filled button of its own
    for name in ("open_section", "photo_logo_key", "colours", "problem"):
        assert name in condition


def test_catalog_pinterest_permissions_and_sorting_are_not_filled() -> None:
    order = [str(b) for b in _filled(catalog_page._order_panel())]
    assert not order
    bulk = catalog_whatsapp_page._connected_block()
    assert not [b for b in _filled(bulk) if "bulk" in str(b)]
    assert not _filled(pinterest_ui._connect_hint(quiet=True))
    assert len(_filled(pinterest_ui._connect_hint(quiet=False))) == 1
    permissions = ad_enhancements_ui.ad_enhancement_permissions()
    assert _buttons(permissions.render()) and not _filled(permissions)
    sorting = creative_wizard_pages._sorting_task()
    assert _buttons(sorting.render()) and not _filled(sorting)


def test_the_clip_parts_panel_submit_stays_filled() -> None:
    rows = rx.box(rx.foreach(ClipPartsWaitState.rows, clip_parts_wait_view._row))
    submit = [_variant(b) for b in _buttons(rows.render()) if ".submit" in str(b)]
    assert submit == ["solid"]


def test_the_chat_payment_and_order_buttons_are_not_filled() -> None:
    for block in (whatsapp_tab_chats._payment_block, whatsapp_tab_chats._confirm_order_block):
        component = block()
        assert _buttons(component.render()) and not _filled(component)


@pytest.mark.parametrize(
    ("section", "variant"),
    [(seasonal_ui.drafts_section, "solid"), (seasonal_ui.approved_section, "soft")],
)
def test_the_sections_create_link(section: Any, variant: str) -> None:
    links = [
        _variant(b)
        for b in _buttons(section().render())
        if seasonal_ui.CREATE_LABEL in str(b).encode().decode("unicode_escape")
    ]
    assert links == [variant]


def test_a_loading_version_keeps_the_focus_on_its_button() -> None:
    chip = str(creative_pages._version_selector().render())
    disabled = re.search(r"'disabled:([^']*)'", chip)
    assert disabled and "edit_mode" in disabled.group(1)
    assert "version_loading" not in disabled.group(1)
    assert re.search(r"aria-disabled.{0,120}version_loading", chip)


def test_an_earlier_version_says_why_two_actions_rest() -> None:
    card = str(creative_pages._decision_bar_or_nothing().render())
    foot = str(creative_pages._decision_buttons().render())
    assert "Para pedir otra o descartar" in creative_pages.PREVIOUS_VERSION_NOTE
    assert "Para pedir otra o descartar" in card
    assert len(re.findall(r"aria-describedby.{0,160}viewing_previous_version", foot)) == 2


def _with(component: rx.Component, text: str) -> dict[str, Any]:
    """The only button of ``component`` that has ``text`` in it."""
    (button,) = [b for b in _buttons(component.render()) if text in str(b)]
    return button


def test_interesados_fills_no_card_and_rests_whoever_was_written_to() -> None:
    card = leads_page._lead_card(LeadsState.leads[0])
    assert not _filled(card)
    # one button with two looks: a remount on the tap would drop the keyboard focus
    write = _with(card, "Escribirle por WhatsApp")
    look = str([p for p in write["props"] if p.startswith(("variant:", "color"))])
    assert "contacted" in look and '"outline"' in look and '"soft"' in look and '"gray"' in look
    assert [_variant(b) for b in _buttons(leads_page._form_link_action().render())] == ["solid"]
    # «Quién te espera» sits above the tab: its button rests only while «Copiar enlace»
    # is on screen
    (create,) = _buttons(responder_page._all_clear().render())
    for part in ("active_tab", "show_empty_state", "has_form_link", '"soft"', '"solid"'):
        assert part in _variant(create), part
    written = leads_page._lead_card(LeadsState.leads[0])
    assert '"gray"' in str(_with(written, "Marcar como pendiente")["props"])


def test_configuracion_fills_only_the_country_and_currency() -> None:
    page = settings_page.settings_index()
    assert _variant(_with(page, "s y moneda")) == "solid"
    assert not _filled(settings_page._password_card())


def test_the_menu_steps_leave_the_filled_button_to_their_foot() -> None:
    for part in (whatsapp_tab_menu._publish_draft_action, whatsapp_tab_menu._guided_products):
        assert _buttons(part().render()) and not _filled(part()), part.__name__
    # a save conflict: «Quedarme con lo mío» fills the place of the switched-off «Publicar»
    main, other = _buttons(whatsapp_tab_menu._save_conflict().render())
    keep = _variant(main)
    assert _variant(other) == "soft"
    assert "advanced_open" in keep and "guided_step" in keep
    assert re.search(r'\? *"solid" *: *"soft"', keep), keep
    # just published: what comes next is filled and the foot rests
    for part, action in (
        (whatsapp_tab_menu._next_step, "select_tab"),
        (whatsapp_tab_menu._published_but_paused, "toggle_pause"),
    ):
        assert _variant(_with(part(), action)) == "solid", part.__name__
    foot = _variant(_with(whatsapp_tab_menu.menu_step_frame(), "guided_primary"))
    assert "just_published" in foot and "guided_step" in foot
    assert re.search(r'\? *"soft" *: *"solid"', foot), foot


def test_a_whatsapp_window_or_form_fills_only_its_own_end() -> None:
    category = whatsapp_tab_menu._import_category_field()
    assert _variant(_with(category, "save_import_category")) == "soft"
    # the drawer's foot has «Siguiente» filled
    assert not _filled(whatsapp_tab_payments._step_qr())
    # the profile's map link and the request for help sit in panels with their own button
    profile = _filled(whatsapp_page.profile_form())
    assert len(profile) == 1 and "Guardar" in str(profile[0])
    assert not _filled(whatsapp_page._review_request())
