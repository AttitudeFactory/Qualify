"""m-25465482: «Tu semana» by touch and keyboard, and a form that asks before losing changes.

The state's half is here (closing with ×/Esc/outside and «atrás» out of the flow) and the
structure of the screen; the real keyboard, history and sizes are in
`tests/e2e/test_planner_touch_keyboard.py`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import reflex as rx

from . import planner_drawer, planner_page, planner_state
from .planner_state import PlannerState
from .planner_vm import EventCardVM, EventDetailVM, PlanRowVM, TagVM
from .test_planner_when import _state


def _walk(component: rx.Component) -> Iterator[rx.Component]:
    yield component
    for child in component.children:
        if isinstance(child, rx.Component):
            yield from _walk(child)


def _params(monkeypatch: pytest.MonkeyPatch, **params: str) -> None:
    monkeypatch.setattr(PlannerState, "_url_param", lambda self, name: params.get(name, ""))


def _changed_form() -> PlannerState:
    state = _state()
    state.open_assign_for_post("p1")
    state.set_item_time("p1", "19:35")
    return state


@pytest.mark.parametrize(
    "open_form",
    [
        lambda s: s.open_assign_blank(),
        lambda s: s.open_assign_for_post("p1"),
        lambda s: s.open_assign_for_day("2026-10-24"),
        lambda s: s.open_assign_waiting(),
    ],
)
def test_closing_an_untouched_form_does_not_ask(open_form) -> None:  # noqa: ANN001
    state = _state()
    state.unscheduled = list(state.schedulable)
    open_form(state)
    state.set_form_open(False)
    assert not state.form_open and not state.form_leave_open


def test_closing_an_untouched_reschedule_does_not_ask_and_a_change_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _params(monkeypatch)
    state = _state()
    state.detail = EventDetailVM(
        event_id="e1", post_id="p1", local_date="2026-10-24", local_time="10:00"
    )
    state.reschedule_from_detail()
    state.set_form_open(False)
    assert not state.form_open and not state.form_leave_open
    state.reschedule_from_detail()
    state.set_item_time("p1", "11:00")
    state.set_form_open(False)
    assert state.form_open and state.form_leave_open


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.set_item_time("p1", "19:35"),
        lambda s: s.toggle_goal(planner_state.PLAN_GOALS[0].key),
        lambda s: s.toggle_plan_post("p2"),
    ],
)
def test_closing_a_changed_form_asks_first(change) -> None:  # noqa: ANN001
    state = _state("p1", "p2")
    state.open_assign_for_post("p1")
    change(state)
    assert state.set_form_open(False) is None
    assert state.form_open and state.form_leave_open
    state.set_form_leave_open(False)  # «Seguir aquí»
    assert state.form_open and not state.form_leave_open


def test_confirming_closes_and_the_dialogs_own_close_does_not_reopen() -> None:
    state = _changed_form()
    state.set_form_open(False)
    state.confirm_leave_form()
    state.set_form_leave_open(False)  # Radix closes the dialog after the verb
    assert not state.form_open and not state.form_leave_open and not state.flow_ready


def test_while_saving_the_form_closes_as_before() -> None:
    state = _changed_form()
    state.saving = True
    state.set_form_open(False)
    assert not state.form_open and not state.form_leave_open


def test_a_new_form_never_inherits_the_question() -> None:
    state = _changed_form()
    state.set_form_open(False)
    state.open_assign_blank()
    assert not state.form_leave_open


def test_atras_out_of_a_changed_form_asks_and_goes_back_to_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _changed_form()
    _params(monkeypatch)  # the address «atrás» lands on: no `flujo`
    assert state.load_current_week() is None  # on_load runs on «atrás» too
    event = state.restore_address()
    assert "window.history.forward()" in str(event)
    assert state.form_open and state.form_leave_open and not state.flow_ready
    state.restore_address()  # a second «atrás» with the question up
    assert state.form_open and state.form_leave_open
    state.set_form_leave_open(False)
    assert state.flow_ready  # the address is written again


def test_atras_out_of_an_untouched_form_closes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state()
    state.open_assign_for_post("p1")
    _params(monkeypatch)
    assert state.restore_address() is None
    assert not state.form_open and not state.form_leave_open


def test_leaving_the_page_drops_the_question() -> None:
    state = _changed_form()
    state.set_form_open(False)
    state.leave_flow()
    assert not state.form_open and not state.form_leave_open


def test_a_list_row_is_a_real_button_and_its_menu_is_outside_it() -> None:
    item = planner_page._list_item(rx.Var("event").to(EventCardVM))
    body = next(n for n in _walk(item) if "q-plist-body" in str(n.class_name))
    assert body.tag == "button" and 'role:"button"' not in str(body.render())
    inside = [n for n in _walk(body) if n is not body and "on_click" in n.event_triggers]
    assert not inside and "Acciones de la publicación" not in str(body)


def test_when_it_goes_out_is_one_radio_group_with_one_tab_stop() -> None:
    fields = str(planner_drawer._when_fields(rx.Var("row").to(PlanRowVM)))
    assert '"data-q-radiogroup":"choice"' in fields
    assert fields.count("tabIndex:(") == 2


def test_only_the_cross_takes_a_tag_off_the_open_event() -> None:
    pill = planner_drawer._detail_tag(rx.Var("tag").to(TagVM))
    clickable = [n for n in _walk(pill) if "on_click" in n.event_triggers]
    assert [n.tag for n in clickable] == ["button"]
    assert "Quitar etiqueta " in str(clickable[0].render())


def test_both_panels_open_on_their_title() -> None:
    for build in (planner_drawer.assign_drawer, planner_drawer.event_panel):
        content = next(n for n in _walk(build()) if n.tag == "Dialog.Content")
        assert "on_open_auto_focus" in content.event_triggers


def test_edit_and_remove_on_the_last_step_are_touch_sized_and_alike() -> None:
    card = planner_drawer._timeline_item(rx.Var("row").to(PlanRowVM))
    drawn = [
        str(n.render())
        for n in _walk(card)
        if "on_click" in n.event_triggers
        and any(e in str(n.render()) for e in ("edit_plan_item", "remove_plan_item"))
    ]
    assert len(drawn) == 2
    for button in drawn:
        assert button.count("var(--q-tap)") == 2 and 'color:"gray"' in button


def test_a_new_plan_emptied_again_has_nothing_to_lose() -> None:
    state = _state()
    state.open_assign_for_post("p1")
    state.toggle_plan_post("p1")
    state.set_form_open(False)
    assert not state.form_open and not state.form_leave_open


def test_atras_to_an_entry_with_an_old_post_keeps_the_changed_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _changed_form()
    _params(monkeypatch, flujo="programar", post="gone", semana="2020-01-06")
    assert state.load_current_week() is PlannerState.restore_flow
    assert state.form_open and not state._visit_waiting


def test_a_visit_over_a_changed_form_is_read_once_it_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _changed_form()
    _params(monkeypatch, post="p2")
    assert state.load_current_week() is None
    state.restore_address()
    events = state.confirm_leave_form()
    assert "load_current_week" in str(events[1]) and not state._visit_waiting


def test_a_plain_atras_does_not_read_the_week_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _changed_form()
    _params(monkeypatch)
    state.load_current_week()
    state.restore_address()
    _params(monkeypatch, flujo="programar")  # `history.forward()` lands
    state.load_current_week()
    assert "load_current_week" not in str(state.confirm_leave_form())


def test_the_planner_only_stepper_rule_does_not_reach_other_screens() -> None:
    css = (Path(__file__).parent.parent / "assets" / "qualify-planner.css").read_text("utf-8")
    assert ".q-assign-stepper .q-step {" in css and ".q-stepper-wrap .q-step" not in css
    assert "q-assign-stepper" in str(planner_drawer.assign_drawer())


def test_neither_way_of_dropping_a_publication_is_red_before_confirming() -> None:
    drawn = [
        str(n.render())
        for n in _walk(planner_drawer.event_panel())
        if "on_click" in n.event_triggers
        and any(e in str(n.render()) for e in ("ask_cancel_from_detail", "ask_remove_rejected"))
    ]
    assert len(drawn) == 2
    for button in drawn:
        assert 'color:"gray"' in button and 'variant:"soft"' in button
