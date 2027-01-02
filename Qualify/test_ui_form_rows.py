"""`switch_row`, `choice_card_body` and `check_row` (m-25463198): structure and
accessibility with static values and Vars, and the three screens that use them. Pure
component construction: no page, no server, so it runs in the offline gate."""

from __future__ import annotations

import re
from typing import Any

import pytest
import reflex as rx

from Qualify.ui import check_row, choice_card_body, switch_row
from Qualify.ui import tokens as T


class _Rows(rx.State):
    on: bool = False
    off: bool = True
    why: str = ""
    words: str = "Repetir"
    row_id: str = "a"


def _find(component: Any, tag: str) -> list[Any]:
    """Every component drawn with the HTML or React tag ``tag``, looking inside conds."""
    found = []
    if getattr(component, "tag", None) == tag:
        found.append(component)
    for child in getattr(component, "children", []):
        found += _find(child, tag)
    return found


def _one(component: Any, tag: str) -> Any:
    found = _find(component, tag)
    assert len(found) == 1, f"{tag}: {len(found)}"
    return found[0]


def _js(value: Any) -> str:
    return str(rx.Var.create(value))


def _style(component: Any) -> str:
    return str(component.style).replace("'", '"')


def _attr(component: Any, name: str) -> str:
    return _js(component.custom_attrs[name])


def _note(row: rx.Component, switch_id: str) -> str:
    rendered = str(row)
    assert f"{switch_id}-note" in rendered
    return rendered


def test_switch_row_is_one_label_with_the_text_left_and_the_switch_right() -> None:
    row = switch_row("Repetir", checked=True, on_change=rx.noop())
    assert row.tag == "label"
    assert [child.tag for child in row.children] == ["span", "Switch"]
    style = _style(row)
    assert T.TAP in style and "100%" in style and '"center"' in style and "pointer" in style
    switch = row.children[1]
    assert str(switch.checked) == "true" and str(switch.size) == '"2"'
    assert "on_change" in switch.event_triggers
    # one handler only: a second one on the row would toggle twice
    assert not row.event_triggers and not row.children[0].event_triggers
    assert _attr(switch, "aria-label") == '"Repetir"'
    assert "aria-describedby" not in str(row)


def test_switch_row_describes_with_help_and_keeps_it_out_of_the_name() -> None:
    row = switch_row(
        "Repetir",
        checked=False,
        on_change=rx.noop(),
        help="Cada semana",
        id="r1",
        aria_label="Repetir el anuncio",
    )
    switch = _one(row, "Switch")
    assert _attr(switch, "aria-describedby") == '"r1-note"'
    assert _attr(switch, "aria-label") == '"Repetir el anuncio"'
    assert "Cada semana" not in str(switch)
    assert "Cada semana" in _note(row, "r1")


def test_switch_row_reason_replaces_the_help_only_while_disabled() -> None:
    common: dict[str, Any] = {"checked": False, "on_change": rx.noop(), "help": "Ayuda"}
    off = str(switch_row("A", disabled=True, disabled_reason="Motivo", id="a", **common))
    assert "Motivo" in off and "Ayuda" not in off
    assert '["cursor"] : "default"' in off and "pointer" not in off
    on = str(switch_row("A", disabled=False, disabled_reason="Motivo", id="a", **common))
    assert "Ayuda" in on and "Motivo" not in on
    empty = str(switch_row("A", disabled=True, disabled_reason="", id="a", **common))
    assert "Ayuda" in empty


def test_switch_row_with_vars() -> None:
    row = switch_row(
        _Rows.words,
        checked=_Rows.on,
        on_change=lambda value: rx.noop(),
        help="Ayuda",
        disabled=_Rows.off,
        disabled_reason=_Rows.why,
        id=_Rows.row_id,
    )
    switch = _one(row, "Switch")
    note_id = _attr(switch, "aria-describedby")
    assert "row_id" in note_id and "-note" in note_id  # follows the row's id
    assert _Rows.words._js_expr in str(switch)
    rendered = str(row)
    # the reason needs both: disabled and a reason
    assert _Rows.off._js_expr in rendered and _Rows.why._js_expr in rendered and "Ayuda" in rendered
    assert '"default" : "pointer"' in rendered


def test_switch_row_needs_an_id_to_describe() -> None:
    for extra in ({"help": "Ayuda"}, {"disabled_reason": "Motivo"}):
        with pytest.raises(ValueError, match="id"):
            switch_row("A", checked=False, on_change=rx.noop(), **extra)


def test_choice_card_body_keeps_the_check_place_and_hides_an_empty_detail() -> None:
    def place(body: rx.Component) -> Any:
        assert len(body.children) == 2
        return body.children[1]

    chosen = choice_card_body("Título", "Detalle", selected=True)
    other = choice_card_body("Título", "Detalle", selected=False)
    for body in (chosen, other):
        assert "1.15rem" in _style(place(body))  # reserved whether chosen or not
    assert "q-choice-card-check" in str(chosen)
    assert "Detalle" in str(chosen)
    assert len(chosen.children[0].children) == 2
    assert len(choice_card_body("Título", "", selected=False).children[0].children) == 1
    assert len(choice_card_body("Título", selected=False).children[0].children) == 1

    dynamic = str(choice_card_body(_Rows.words, _Rows.why, selected=_Rows.on))
    assert f'!(({_Rows.why._js_expr}?.valueOf?.() === ""?.valueOf?.()))' in dynamic
    assert _Rows.on._js_expr in dynamic and "q-choice-card-check" in dynamic


def test_check_row_is_a_full_width_label_and_the_box_keeps_its_size() -> None:
    row = check_row("Revisé", checked=True, on_change=rx.noop())
    assert row.tag == "label"
    style = _style(row)
    assert T.TAP in style and "100%" in style and '"center"' in style and "pointer" in style
    assert [child.tag for child in row.children] == ["Checkbox", "Text"]
    box = row.children[0]
    assert T.TAP not in _style(box)  # a tall box draws a tall focus ring
    assert str(box.checked) == "true" and "on_change" in box.event_triggers
    assert not row.event_triggers
    assert "Revis" in str(row)


def test_check_row_with_vars_and_disabled() -> None:
    row = check_row(
        _Rows.words,
        checked=_Rows.on,
        on_change=lambda v: rx.noop(),
        disabled=_Rows.off,
        class_name="mine",
    )
    box = _one(row, "Checkbox")
    assert str(box.checked) == _Rows.on._js_expr and str(box.disabled) == _Rows.off._js_expr
    assert box.class_name == "mine"
    assert _Rows.words._js_expr in str(row) and '"default" : "pointer"' in str(row)
    off = check_row("A", checked=False, on_change=rx.noop(), disabled=True)
    assert str(_one(off, "Checkbox").disabled) == "true"
    assert "pointer" not in _style(off)


def test_the_payment_row_offers_with_a_switch_row() -> None:
    from Qualify import whatsapp_tab_payments as page

    rendered = str(page.payments_tab())
    row = page._row(page.P.rows[0])
    label = _one(row, "label")
    assert f'["maxWidth"] : "{T.SETTING_MAX}"' in str(row)
    assert [child.tag for child in label.children] == ["span", "Switch"]
    switch = label.children[1]
    assert "switch_label" in str(switch) and "busy" in str(switch.disabled)
    assert "toggle_active" in str(switch.event_triggers["on_change"])
    assert page.OFFERED in str(label.children[0]).encode().decode("unicode_escape")
    assert "updated_label" not in str(label) and "updated_label" in str(row)
    assert "updated_label" in rendered


def test_the_occasion_and_mode_cards_show_their_check() -> None:
    from Qualify import seasonal_ui as page

    for card in (
        page._occasion_card(page.S.occasions[0], page.rx.Var.create(0)),
        page._mode_card("free", "Título", "Línea", tab_stop=page.rx.Var.create(True)),
    ):
        assert card.tag == "button"
        place = card.children[0].children[1]
        assert "1.15rem" in _style(place)
        checked = _attr(card, "aria-checked") if "aria-checked" in card.custom_attrs else None
        checked = checked or str(card.aria_checked)
        chosen = re.match(r'\((.+) \? "true" : "false"\)$', checked)
        assert chosen, checked
        # the check is drawn on exactly what the card reports as chosen
        drawn = str(place)
        assert "q-choice-card-check" in drawn and f"{chosen.group(1)}?(" in drawn, drawn


def test_the_draft_review_is_a_check_row() -> None:
    from Qualify import inbox_page as page

    confirm = page._review_confirm(page.RepliesState.drafts[0])
    rendered = str(confirm)
    assert T.TAP in _style(_one(confirm, "label")) and "set_reviewed" in rendered
    assert "reviewed_draft_ids" in rendered and "needs_review" in rendered
