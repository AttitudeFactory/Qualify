"""«¿Qué quieres cambiar?» by the map (m-25434965): the owner writes a change and gets it on the
draft, unsaved, as one change of «Deshacer». Part of `WhatsAppMenuState`, which owns the draft and
the one way to change it (`_apply`): nothing here saves or publishes.

It needs `QUALIFY_MENU_MAP=edit` for this business (`QUALIFY_MENU_MAP_TENANTS`) and
`QUALIFY_MENU_MAP_AI=on`, all read again on every event, and also works on a phone, whose map
cannot be changed by hand. Nothing is sent without its button.

The call takes up to minutes, outside the state's lock. What comes back is applied only over the
draft it was asked for: any other draft, menu, version or number wins."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any, Final

import reflex as rx
from qualify_api.menu_proposals import (
    EditLimitReached,
    MenuAiOff,
    log_map_ai_edit,
    menu_map_ai_enabled,
)
from qualify_api.whatsapp.menus.edit import AiSource
from qualify_api.whatsapp.menus.edit_ai import MenuEdit

from . import whatsapp_menu_ask_vm as vm
from .fresh_mark import fresh_mark, mark_field
from .whatsapp_menu_map_state import OPEN_ASK_ID, PANEL_EDIT, _after_paint, _go_to
from .whatsapp_menu_provider import MenuNotFound, ask_menu_change
from .whatsapp_menu_undo import pack
from .whatsapp_menu_vm import form_to_payload

logger = logging.getLogger(__name__)

ASK_FIELD_ID: Final = "whatsapp-menu-ask"
ASK_CARD_ID: Final = "whatsapp-menu-ask-card"
ASK_CANCEL_ID: Final = "whatsapp-menu-ask-cancel"
ASK_UNDO_ID: Final = "whatsapp-menu-ask-undo"
ASK_NO_ID: Final = "whatsapp-menu-ask-no"
ASK_ANSWER_ID: Final = "whatsapp-menu-ask-answer"
#: Seconds before it says that it is taking longer.
SLOW_AFTER = 45.0
#: What stays in the field over the limit, so that nobody loses the end of a long text.
_KEPT_CHARS: Final = 5_000


def _focus_if_lost(element_id: str) -> rx.event.EventSpec:
    """The button in use goes away when the state of the box changes: its place in the page is
    kept. Whoever is doing something else is left there."""
    return _after_paint(
        "const at=document.activeElement;if(!at||at===document.body)"
        f"document.getElementById('{element_id}')?.focus({{preventScroll:true}});"
    )


def _in_view(element_id: str, *, focus: bool = True, block: str = "nearest") -> rx.event.EventSpec:
    """On a phone, where the card starts at the foot of the window: what matters now comes into
    view. Beside the map on a computer nothing moves."""
    take = (
        "const at=document.activeElement;if(!at||at===document.body)el.focus({preventScroll:true});"
    )
    return _after_paint(
        f"const el=document.getElementById('{element_id}');if(!el)return;"
        + (take if focus else "")
        + "if(!window.matchMedia('(min-width: 80em)').matches)"
        + f"el.scrollIntoView({{block:'{block}'}});"
    )


class MenuMapAsking(rx.State, mixin=True):
    map_ai_on: bool = False  # whether the screen offers it
    ask_text: str = ""  # it stays until its change is on the draft, whatever fails
    ask_busy: bool = False
    ask_slow: bool = False
    ask_answer: vm.AskAnswerVM = vm.NO_ANSWER
    ask_spoken: str = ""  # for the reader: each answer once and whole, then only what is left
    #: Of the call under way: with another one, its answer is dropped.
    _ask_epoch: int = mark_field()
    #: The change that waits for a yes: {"turn", "edit", "seen", "store"}.
    _ask_pending: dict[str, Any] = {}
    #: Step id → «Nuevo» or «Cambiado», on the map.
    _ai_marks: dict[str, str] = {}
    #: Who wrote the last AI change that the draft on screen still holds, or the version it was
    #: opened from. Rewriting by hand all that the AI wrote does not clear it: accepted.
    _ai_source: AiSource | None = None
    #: Version id → who wrote it, of the open menu's versions. Goes with `_payloads`.
    _version_ai: dict[str, AiSource] = {}
    #: What the change listed did: the list is made from it for each draft.
    _ask_done: vm.AskChange | None = None
    _ask_left_new: bool = False  # the last edit changed how much of it is left
    #: Serial in `_undo_stack` → (`_ai_source` before it, how many actions, what was asked).
    _ai_changes: dict[int, tuple[AiSource | None, int, str]] = {}

    @rx.var
    def can_undo_ask(self) -> bool:
        """The change listed is the newest one, so «Deshacer» returns the draft before it."""
        newest = self._undo_stack[-1][0] if self._undo_stack else 0
        return self.ask_answer.state == "done" and newest in self._ai_changes and self.can_undo

    @rx.var
    def ask_heard(self) -> bool:
        """The card, on screen with an answer, or the strip of the map without the card: it is the
        one that tells the change."""
        if self.map_said.get("by_ask") and not self._ask_card_shown():
            return self.map_shown and not self.map_plain
        return self._ask_card_shown() and self.ask_answer.state != ""

    # -- inside -------------------------------------------------------------------------

    def _ask_card_shown(self) -> bool:
        card = self.map_shown and self.map_ai_on and not self.map_plain
        return card and (self.map_phone or self.map_panel == PANEL_EDIT)

    def _tell_ask(self, focus: Any) -> Any:
        """The answer that just came, when its card is not on screen: on a computer the panel was
        closed or shows the preview. A question opens it; the rest is told by the strip."""
        if self._ask_card_shown() or not self.map_shown:
            return focus
        answer = self.ask_answer
        self.ask_spoken, self._ask_left_new = "", False  # told once, by whoever tells it here
        if answer.state == "ask":
            self.map_open_ask()
            return _go_to(ASK_ANSWER_ID, "nearest")
        if self.map_plain:  # the change is what failed to draw: no card and no strip to tell it
            return self._replace_notice(answer.text, undo=self.can_undo_ask)
        if not self.map_edits:  # the switch went off meanwhile, and the strip with it
            return rx.toast.info(answer.text)
        done = {"step": self.map_selected, "exit": ""} if answer.state == "done" else {}
        self._say(answer.text, undo=self.can_undo_ask, by_ask=True, **done)
        return None

    def _offer_ask(self, mode: str) -> None:
        on = mode == "edit" and menu_map_ai_enabled()
        if on != self.map_ai_on:
            self.map_ai_on = on

    def _takes_ask(self) -> bool:
        """Whether a change may be asked for now: both switches, read again."""
        self._offer_ask(self._map_mode())
        return self.map_ai_on and self.map_shown

    def _ask_seen(self) -> tuple[Any, ...]:
        """What the owner has on screen: another one is not the menu that was sent."""
        return self._editor_mark, pack(self._form())

    def _answer(self, answer: vm.AskAnswerVM) -> None:
        self.ask_answer = answer
        self.ask_spoken = vm.spoken(answer)
        if answer.state != "done":
            self._ask_done = None

    def _listed_now(self, change: vm.AskChange) -> vm.AskAnswerVM:
        unreached = {
            n.node_id.strip() for n, at in zip(self.nodes, self.step_lines) if at.is_unused
        }
        return vm.done(
            change,
            replace(self._form(), entry_errors=self.entry_errors, menu_errors=self.menu_errors),
            unreached,
            blocked=self.error_count > 0,
            gaps=self._gap_places,
            held=self.publish_held,
            on_map=not self.map_plain,
            autosave=self._saves_alone(),
        )

    def _list_again(self) -> None:
        """The draft, or what lets it be published, is another."""
        if self._ask_done:
            before, now = self.ask_answer, self._listed_now(self._ask_done)
            if now != before:
                self.ask_answer = now
            left = vm.left_text(now)
            self._ask_left_new = now.pending != before.pending or left != vm.left_text(before)
            if self._ask_left_new:
                self.ask_spoken = left

    def _take_left(self) -> str:
        """What is left to do, when this change is the one that changed it, for whoever tells the
        change: it is heard once."""
        left = self.ask_spoken if self._ask_done and self._ask_left_new else ""
        if left:
            self.ask_spoken, self._ask_left_new = "", False
        return left

    def _leave_ask(self) -> None:
        """Called when the map closes, whatever the way: what was asked for by the map is not done
        behind it. The editor of a step on a phone is over the map, which stays open."""
        if self.ask_busy or self._ask_pending:
            self._stop_ask()
            self._answer(vm.said(vm.LEFT))

    def _stop_ask(self) -> None:
        self._ask_epoch = fresh_mark()
        self.ask_busy = self.ask_slow = False
        self._ask_pending = {}

    def _forget_ask(self) -> None:
        """Another number or business: nothing of this one stays."""
        self._ask_menu_replaced()
        self.ask_text = ""
        self._answer(vm.NO_ANSWER)

    def _ask_menu_replaced(self) -> None:
        """Another menu or version is coming to the editor. What was written stays."""
        waiting = self.ask_busy or bool(self._ask_pending)
        self._stop_ask()
        self._answer(vm.said(vm.STALE) if waiting else vm.NO_ANSWER)
        self._ai_marks, self._ai_changes, self._ai_source = {}, {}, None

    def _ask_draft_edited(self) -> None:
        """Called by `_apply` with the new draft on screen: a question about the one before has
        nothing to answer, and what was left to do may be done."""
        if self._ask_pending:
            self._ask_pending = {}
            self._answer(vm.said(vm.STALE))
        else:
            self._list_again()

    def _ask_change_undone(self, serial: int) -> None:
        """Called by `undo_change`, whichever its button, before the draft goes back."""
        if serial not in self._ai_changes:
            return
        self._ai_source, actions, words = self._ai_changes[serial]
        self._ai_changes = {k: v for k, v in self._ai_changes.items() if k != serial}
        self._ai_marks = {}
        self._answer(vm.NO_ANSWER)
        self.ask_text = self.ask_text or words  # to say it better
        log_map_ai_edit(self._scope.get("tenant_id", ""), actions=actions, undone=True)

    def _ask_change_saved(self) -> None:
        """The version has it: it is no longer news. A later save still says who wrote it."""
        if self.ask_answer.state == "done":
            self._answer(vm.NO_ANSWER)
        if self.map_said.get("by_ask"):  # the strip said it is not saved yet
            self.map_said = {}
        if self._ai_marks:
            self._ai_marks = {}
            self._refresh_map(self._route(self._form()))

    def _apply_ask(self, edit: MenuEdit) -> Any:
        """The change on the draft, as one change of «Deshacer»; or nothing of it."""
        form = self._form()
        changed = vm.asked_form(form, edit)
        if changed is None:
            logger.error("whatsapp menu ask: the form does not hold the draft")
            self._answer(vm.said(vm.FAILED))
            return _focus_if_lost(ASK_FIELD_ID)
        # One new step goes beside the one that leads to it; several, or on a phone, whose map
        # nobody ordered, in the automatic order.
        if len(edit.added) == 1 and not self.map_phone:
            new = changed.nodes[-1]
            leads = next((n.node_id.strip() for n in changed.nodes if new.node_id in _leads(n)), "")
            self._place_beside(new, leads or changed.start_node.strip(), loose=not leads)
        words, before = self.ask_text.strip(), self._ai_source
        in_panel = self.nodes[self.selected_node].node_id.strip() if self.has_selected else ""
        self._ai_marks, self._ai_source = vm.marks(edit), edit.source
        self._ask_done = None  # the list of the change before
        self._apply(changed, group=f"ask:{self._undo_serial + 1}")
        kept = {serial for serial, _form in self._undo_stack}
        self._ai_changes = {
            **{k: v for k, v in self._ai_changes.items() if k in kept},
            self._newest_change(): (before, len(edit.actions), words),
        }
        if (index := self._step_index(in_panel)) >= 0:
            self.selected_node = index
        show = next(iter((*edit.added, *edit.changed)), "")
        if show and not (self.map_editing or self.map_entry_kind):  # only one is marked
            self.map_selected = show
        self.ask_text = ""
        self._ask_done = vm.change_of(form, edit)
        self._answer(self._listed_now(self._ask_done))
        log_map_ai_edit(self._scope.get("tenant_id", ""), actions=len(edit.actions), undone=False)
        return [_focus_if_lost(ASK_UNDO_ID), _in_view(ASK_ANSWER_ID, focus=False, block="start")]

    # -- events -------------------------------------------------------------------------

    @rx.event
    def map_open_ask(self) -> Any:
        """«Pedir un cambio»: the panel with nothing but «¿Qué quieres cambiar?»."""
        self._read_switch()
        if not self.map_shown or not self.map_ai_on or self.map_phone or self.map_plain:
            return None
        opening = not self.map_panel
        self.map_panel, self._step_closed = PANEL_EDIT, False
        self._panel_from = OPEN_ASK_ID
        self._panel_opened(opening)
        return _go_to(ASK_FIELD_ID, "nearest")

    @rx.event
    def set_ask_text(self, value: str) -> None:
        if isinstance(value, str) and not self.ask_busy:
            self.ask_text = value[:_KEPT_CHARS]

    @rx.event(background=True)
    async def ask_change(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Hacer el cambio»."""
        async with self:
            if self.ask_busy or not self._takes_ask():
                return
            self._ask_pending = {}
            words = self.ask_text.strip()
            store = await self._map_store()
            refused = vm.refused_words(words) or ("" if store else vm.NO_SESSION)
            if not refused:
                connection = await self._connection_id()
                form, seen = self._form(), self._ask_seen()
                taken = self._ids_used()
                self.ask_busy, self.ask_slow = True, False
                self._answer(vm.NO_ANSWER)
                self.ask_spoken = vm.WORKING
                epoch = self._ask_epoch = fresh_mark()
            else:
                self._answer(vm.said(refused))
        if refused or store is None:
            yield _focus_if_lost(ASK_FIELD_ID)
            return
        yield _in_view(ASK_CANCEL_ID)
        task = asyncio.ensure_future(
            asyncio.to_thread(ask_menu_change, *store, words, form_to_payload(form), taken=taken)
        )
        done, _pending = await asyncio.wait({task}, timeout=SLOW_AFTER)
        if not done:
            async with self:
                slow = epoch == self._ask_epoch
                if slow:
                    self.ask_slow, self.ask_spoken = True, vm.WORKING_SLOW
            if slow:  # two more lines push the button down
                yield _in_view(ASK_CANCEL_ID, focus=False)
        edit: MenuEdit | None = None
        published: frozenset[str] = frozenset()
        failed = ""
        try:
            edit, published = await task
        except (MenuAiOff, EditLimitReached) as exc:
            failed = str(exc)
        except MenuNotFound:
            failed = vm.GONE
        except Exception as exc:  # noqa: BLE001 — no key, a refusal, the network, the budget
            # Only the type: never the model's output nor the owner's words.
            logger.warning("whatsapp menu ask failed: %s", type(exc).__name__)
            failed = vm.FAILED
        async with self:
            if epoch != self._ask_epoch:
                return  # cancelled, or another menu, version or number is on screen
            self._stop_ask()
            focus: Any = _focus_if_lost(ASK_FIELD_ID)
            here = await self._map_store() == store and await self._connection_id() == connection
            if edit is None:
                self._answer(vm.said(failed))
            elif not self._takes_ask():
                self._answer(vm.said(vm.LEFT))
            elif not here or self._ask_seen() != seen:
                self._answer(vm.said(vm.STALE))
            elif not edit.ok:
                self._answer(vm.refused(edit))
            elif warned := [
                i for i in edit.removed if i in published or i in self.published_step_ids
            ]:
                turn = fresh_mark()
                self._ask_pending = {"turn": turn, "edit": edit, "seen": seen, "store": store}
                text = vm.question(self._form(), warned, edit)
                self._answer(replace(vm.said(text, "ask"), turn=turn))
                focus = _in_view(ASK_NO_ID)
            else:
                focus = self._apply_ask(edit)
            focus = self._tell_ask(focus)
        yield focus

    @rx.event
    def cancel_ask(self) -> rx.event.EventSpec | None:
        """The call under way ends by itself; its answer is dropped."""
        if not self.ask_busy:
            return None
        self._stop_ask()
        self._answer(vm.said(vm.CANCELLED, "kept"))
        return _focus_if_lost(ASK_FIELD_ID)

    @rx.event
    async def answer_ask(self, turn: int, yes: bool) -> Any:
        """«Quitar» or «No quitar». A yes counts once, for the question on screen and over the
        same menu; the change it accepts never left the server."""
        pending = self._ask_pending
        if not pending or pending["turn"] != turn:
            return None
        edit, seen, store = pending["edit"], pending["seen"], pending["store"]
        self._ask_pending = {}
        if yes is not True:
            self._answer(vm.said(vm.KEPT, "kept"))
        elif not self._takes_ask():
            self._answer(vm.said(vm.LEFT))
        elif await self._map_store() != store or self._ask_seen() != seen:
            self._answer(vm.said(vm.STALE))
        else:
            return self._tell_ask(self._apply_ask(edit))
        return _focus_if_lost(ASK_FIELD_ID)

    @rx.event
    def undo_ask(self) -> rx.event.EventSpec | None:
        """«Deshacer» of the list."""
        if not self.can_undo_ask:
            return None
        self.undo_change(self._undo_stack[-1][0])
        self._answer(vm.said(vm.UNDONE, "undone"))
        return _focus_if_lost(ASK_FIELD_ID)


def _leads(node: Any) -> set[str]:
    """The steps a step leads to."""
    exits = (node.next, node.next_after_pick, node.confirm_next, node.add_more_next)
    return {*exits, node.cancel_next, *(o.next for o in node.options)}


__all__ = [
    "ASK_ANSWER_ID",
    "ASK_CANCEL_ID",
    "ASK_CARD_ID",
    "ASK_FIELD_ID",
    "ASK_NO_ID",
    "ASK_UNDO_ID",
    "MenuMapAsking",
]
