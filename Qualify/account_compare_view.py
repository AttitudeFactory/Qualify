"""«Comparar cuentas» on «Ideas para tus reels» (RF-10 m-25119468; epic m-24872324,
`docs/epica-filtrado-reels.md`). Deivid's design of 2026-11-30:

- **Way in.** No button on the bar: the «Cuenta» filter's list ends with
  `vm.PICK_HINT` and «Comparar cuentas» (`picker_block`, live with 2 or 3 accounts ticked,
  `q-button-off` + `aria-disabled` otherwise, its line saying why), and, while «Cuenta»
  holds 2 or 3, a soft panel over the list — «Estás viendo N cuentas.» — with the same
  button (`shortcut_panel`).
- **View.** It takes the list's place, as RF-07a's new accounts do: a soft head (the
  title, `vm.INTRO`, «Volver a los reels»), then one card per figure on a narrow view (a
  phone), the system's surface table from 640 px of the view (`.q-compare`, a container
  query). Its own address (`?comparar=red:handle,…`): opening pushes it, so the phone's
  «atrás» comes back to the list; a hidden button follows the browser's history
  (`history_listener`). Any control of the bar closes it (`DiscoverReelsState`'s
  `_start_refilter` → `hide`).
- **Close of each account.** A competitor: «Revisarla cada lunes» — RF-05's
  `toggle_weekly`, the same state as «Tus competidores» — or, with 6 already, the limit
  and «Cambiar competidores»; marked, «Se revisa cada lunes» (pressing it unmarks). An
  inspiration: «Ver sus reels» («Cuenta» = that account, free).

Free: every figure is what Qualify already keeps (`account_compare_provider`). Held in
memory only — never in the browser's storage — and reset on logout and business switch
(`auth_state.business_state_classes`).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import reflex as rx
from qualify_api.creators import account_compare as ac
from qualify_api.referentes.reviewed_reels import KIND_COMPETENCIA

from . import account_compare_provider as provider
from . import account_compare_vm as vm
from .auth_state import AuthState
from .creative_provider import default_brand_id
from .creators_vm import BEST, MISSING
from .fresh_mark import fresh_mark, mark_field
from .tenant import tenant_uuid
from .ui import callout, card, skeleton_rows, tone_badge
from .ui import tokens as T

logger = logging.getLogger(__name__)

_TARGET = "44px"
#: The hidden button the browser's «atrás» / «adelante» presses (`history_listener`).
POP_ID = "reels-compare-pop"
COMPARE_BUTTON_ID = "reels-compare-open"
BACK_ID = "reels-compare-back"


def _query_script(keys_value: str, kind: str, *, push: bool) -> str:
    """JS that writes `?comparar=` (and `modo=ideas`, so a reload opens the ideas; and
    `lado=competidores` on the competitors' side) — a new history step when `push`, the
    same step otherwise (✕). Before a push, the list's own entry is rewritten to the same
    address without `comparar` (so it says `modo=ideas` too): «atrás» lands on an
    address of the ideas, which `/create`'s on_load treats as warm
    (`CreativeState._ideas_history_warm`), and «Volver a los reels» finds it to go back to."""
    value = json.dumps(keys_value)
    side = (
        "u.searchParams.set('lado','competidores');"
        if kind == KIND_COMPETENCIA
        else ("u.searchParams.delete('lado');")
    )
    method = (
        "if (here !== list) window.history.replaceState(window.history.state, '', list);"
        " window.history.pushState({...window.history.state, qPrevHref: list}, '', t);"
        if push
        else "window.history.replaceState(window.history.state, '', t);"
    )
    return (
        "(() => { const here = window.location.pathname + window.location.search;"
        " const u = new URL(window.location.href); u.searchParams.delete('comparar');"
        f" u.searchParams.set('modo','ideas'); {side}"
        " const q = u.searchParams.toString(); const list = u.pathname + '?' + q;"
        f" const t = list + (q ? '&' : '') + 'comparar=' + {value};"
        f" if (here !== t) {{ {method} }} }})();"
    )


#: Closing: back through the step the opening pushed, else rewrite the address in place.
CLOSE_SCRIPT = (
    "(() => { const u = new URL(window.location.href);"
    " if (!u.searchParams.has('comparar')) return; u.searchParams.delete('comparar');"
    " const t = u.pathname + u.search;"
    " if (window.history.state?.qPrevHref === t) window.history.back();"
    " else window.history.replaceState(window.history.state, '', t); })();"
)
#: Opening: the pressed button goes with the list, so the focus lands on «Volver a los
#: reels» — never lost on the page (ux-designer).
FOCUS_BACK_SCRIPT = (
    "window.setTimeout(function () {"
    " var b = document.getElementById('reels-compare-back'); if (b) { b.focus(); } }, 50);"
)
#: The browser's history moved: press the hidden button, which reads the address.
POP_SCRIPT = (
    "if (!window.__qReelsCompare) { window.__qReelsCompare = true;"
    " window.addEventListener('popstate', () => window.setTimeout(() =>"
    f" document.getElementById('{POP_ID}')?.click(), 0)); }}"
)
#: «Volver a los reels» / the view closing: the focus lands on the bar, never lost.
FOCUS_BAR_SCRIPT = (
    "window.setTimeout(function () {"
    " var b = document.getElementById('reels-filters');"
    " if (!b || b.offsetParent === null) { b = document.getElementById('reels-rivals'); }"
    " if (b && b.offsetParent !== null) { b.focus(); } }, 0);"
)


class AccountCompareState(rx.State):
    """The compared accounts (`account_key`s, the side they are of) and what the view
    paints of them (`account_compare_vm.screen`)."""

    showing: bool = False
    loading: bool = False
    load_error: str = ""
    keys: list[str] = []
    kind: str = ""
    columns: list[dict[str, str]] = []
    #: The same columns for the phone cards, each best reel under its own play key
    #: (`vm.phone_columns`): the table and the cards are both mounted.
    phone_columns: list[dict[str, str]] = []
    rows: list[vm.CompareRow] = []
    tail_rows: list[vm.CompareRow] = []
    freshness: str = ""
    #: Over the figures when no account has enough reels yet (`vm.screen`'s notice).
    notice: str = ""
    _load_id: int = mark_field()

    def _clear(self) -> None:
        self.showing = False
        self.loading = False
        self.load_error = ""
        self.keys = []
        self.columns = []
        self.phone_columns = []
        self.rows = []
        self.tail_rows = []
        self.freshness = ""
        self.notice = ""
        self.kind = ""
        self._load_id = fresh_mark()  # whatever was in flight no longer paints

    def _open(self, keys: list[str], kind: str) -> None:
        self.showing = True
        self.loading = True
        self.load_error = ""
        self.keys = list(keys)
        self.kind = kind
        self.columns = []
        self.phone_columns = []
        self.rows = []
        self.tail_rows = []
        self.notice = ""
        self._load_id = fresh_mark()

    @rx.event
    def start(self, keys: list[str], kind: str) -> Any:
        """«Comparar cuentas» (the «Cuenta» filter or the panel over the list): only with
        2 or 3 accounts — the button is `aria-disabled` otherwise and a press does nothing.
        A new history step, so the phone's «atrás» comes back to the list."""
        chosen = list(dict.fromkeys(k for k in keys if isinstance(k, str)))
        if not ac.MIN_ACCOUNTS <= len(chosen) <= ac.MAX_ACCOUNTS:
            return None
        from .discover_reels import DiscoverReelsState  # the screen imports this module

        self._open(chosen, kind)
        return [
            # the phone's «Filtros» sheet closes only for a live press (ux-designer)
            DiscoverReelsState.close_sheet,
            rx.call_script(_query_script(vm.compare_param(chosen), kind, push=True)),
            rx.call_script(FOCUS_BACK_SCRIPT),
            AccountCompareState.load,
        ]

    @rx.event
    def retry(self) -> Any:
        """«Intentar de nuevo» after a failed read: the same accounts, read again."""
        if not self.keys:
            return None
        self._open(self.keys, self.kind)
        return AccountCompareState.load

    @rx.event
    def from_value(self, value: str) -> Any:
        """The address says what to show (a reload, or the browser's history):
        `?comparar=` opens those accounts; without it the view closes. Never a new
        history step."""
        keys = vm.parse_compare_param(value)
        if not keys:
            if self.showing:
                self._clear()
            return None
        if self.showing and keys == self.keys and not self.load_error:
            return None
        self._open(keys, self.kind)
        return AccountCompareState.load

    @rx.event
    def from_address(self, search: str) -> Any:
        """The hidden button's read of `window.location.search` (`POP_SCRIPT`)."""
        value = vm.query_value(search if isinstance(search, str) else "")
        return self.from_value(value or "")

    @rx.event
    def hide(self) -> Any:
        """A bar control was used over the view: it closes, and the list comes back with
        the change applied."""
        if not self.showing:
            return None
        self._clear()
        return rx.call_script(CLOSE_SCRIPT)

    @rx.event
    def back(self) -> Any:
        """«Volver a los reels»."""
        self._clear()
        return [rx.call_script(CLOSE_SCRIPT), rx.call_script(FOCUS_BAR_SCRIPT)]

    @rx.event
    def forget(self) -> None:
        """The screen left the page: nothing of this view stays on screen."""
        self._clear()

    @rx.event
    def remove(self, key: str) -> Any:
        """✕ on one of 3: the other 2, the same history step."""
        if len(self.keys) <= ac.MIN_ACCOUNTS or key not in self.keys:
            return None
        self._open(vm.without(self.keys, key), self.kind)
        return [
            rx.call_script(_query_script(vm.compare_param(self.keys), self.kind, push=False)),
            AccountCompareState.load,
        ]

    @rx.event
    def see_reels(self, key: str) -> Any:
        """«Ver sus reels» (an inspiration): the list with «Cuenta» = that account — the
        bar's change closes this view (free)."""
        from .discover_reels import DiscoverReelsState  # the screen imports this module

        if key not in self.keys:
            return None
        return DiscoverReelsState.show_followed(key, self.kind)

    @rx.event(background=True)
    async def load(self) -> None:
        """Read the comparison (Postgres only, free) for the business logged in now."""
        async with self:
            load_id = self._load_id
            keys = list(self.keys)
            auth = await self.get_state(AuthState)
            session_tenant = auth.session_tenant_id
        tenant_id = tenant_uuid(session_tenant) if session_tenant else None
        try:
            if tenant_id is None:
                raise LookupError("no business in this session")
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            if brand_id is None:
                raise LookupError("no brand in this session")
            comparison = await asyncio.to_thread(provider.compare, tenant_id, brand_id, keys)
            shown = vm.screen(comparison, now=_now())
        except ac.CompareRefused as refused:
            # an address that names accounts this business cannot compare (not followed,
            # mixed sides, not 2-3): the list, quietly — never another business's data
            logger.info("comparison refused: %s", refused.reason)
            async with self:
                if self._load_id == load_id:
                    self._clear()
                    return rx.call_script(CLOSE_SCRIPT)
            return None
        except Exception as exc:  # noqa: BLE001 — the view says it, the log keeps why
            logger.warning("account comparison unreadable: %s: %s", type(exc).__name__, exc)
            async with self:
                if self._load_id == load_id:
                    self.loading = False
                    self.load_error = vm.LOAD_FAILED
            return None
        async with self:
            auth = await self.get_state(AuthState)
            if self._load_id != load_id or auth.session_tenant_id != session_tenant:
                return None
            self.loading = False
            self.load_error = ""
            self.notice = shown.notice
            self.kind = shown.kind
            self.columns = shown.columns
            self.phone_columns = vm.phone_columns(shown.columns)
            self.rows = shown.rows
            self.tail_rows = shown.tail_rows
            self.freshness = shown.freshness
        return None


def _now() -> Any:
    from datetime import UTC, datetime

    return datetime.now(UTC)


S = AccountCompareState


# --------------------------------------------------------------------------------------
# the way in
# --------------------------------------------------------------------------------------


def compare_button(
    keys: rx.Var[list[str]], kind: rx.Var[str], *, ready: rx.Var[bool]
) -> rx.Component:
    """«Comparar cuentas»: live with 2-3 accounts; `q-button-off` + `aria-disabled`
    otherwise (it keeps the focus, so a screen reader reaches the line that says why)."""
    events = S.start(keys, kind)
    return rx.button(
        rx.icon("columns-3", size=T.ICON_SM, aria_hidden="true"),
        vm.TITLE,
        type="button",
        variant="soft",
        size="2",
        width="100%",
        min_height=_TARGET,
        margin="0",
        aria_disabled=rx.cond(ready, "false", "true"),
        class_name=rx.cond(ready, "", "q-button-off"),
        on_click=events,
    )


def picker_block(
    count: rx.Var[int],
    keys: rx.Var[list[str]],
    kind: rx.Var[str],
    line: rx.Var[str],
) -> rx.Component:
    """Under «Cuenta»'s list: the line (the ticket's words, or why the button is off) and
    «Comparar cuentas», the button described by the line."""
    ready = (count >= ac.MIN_ACCOUNTS) & (count <= ac.MAX_ACCOUNTS)
    return rx.vstack(
        rx.divider(),
        rx.text(line, size="2", color=T.TEXT_MUTED, padding_x="0.75rem"),
        rx.box(compare_button(keys, kind, ready=ready), padding_x="0.5rem", width="100%"),
        spacing="2",
        width="100%",
        align_items="stretch",
    )


def shortcut_panel(line: rx.Var[str], keys: rx.Var[list[str]], kind: rx.Var[str]) -> rx.Component:
    """Over the list while «Cuenta» holds 2 or 3: «Estás viendo N cuentas.» and
    «Comparar cuentas» — side by side when they fit, else the button under the words."""
    return rx.box(
        rx.text(line, size="2", align_self="center"),
        compare_button(keys, kind, ready=rx.Var.create(True)),
        display="grid",
        grid_template_columns="repeat(auto-fit, minmax(min(100%, 14rem), 1fr))",
        gap="0.5rem",
        align_items="center",
        width="100%",
        background=T.CARD_BG,
        border_radius=T.RADIUS_CARD,
        padding="0.5rem 0.75rem",
        box_sizing="border-box",
    )


def history_listener() -> rx.Component:
    """Hidden: the browser's «atrás» / «adelante» presses it (`POP_SCRIPT`), and it reads
    the address — the list without `?comparar=`, the comparison with it."""
    return rx.el.button(
        type="button",
        id=POP_ID,
        hidden=True,
        tab_index=-1,
        aria_hidden="true",
        on_click=rx.call_script("window.location.search", callback=S.from_address),
        on_mount=rx.call_script(POP_SCRIPT),
    )


# --------------------------------------------------------------------------------------
# the view
# --------------------------------------------------------------------------------------


def _unit(cell: rx.Var[Any]) -> rx.Component:
    """The figure and «Mejor» as ONE unit: the word and a bold figure, never colour alone."""
    return rx.box(
        rx.text(
            cell.text,
            size="2",
            weight=rx.cond(cell.best, "bold", "regular"),
            color=rx.cond(cell.missing, T.TEXT_MUTED, T.TEXT_STRONG),
            class_name="q-nums",
        ),
        rx.cond(cell.best, tone_badge(BEST, "ok", icon="trophy")),
        class_name="q-compare__unit",
    )


def _handle(text: rx.Var[str], *, strong: bool = False) -> rx.Component:
    """A handle that breaks after «.» or «_» (`handle_wrap`), never mid-word."""
    return rx.text(
        text,
        size="2",
        weight="bold" if strong else "medium",
        overflow_wrap="break-word",
        min_width="0",
    )


def _note(col: rx.Var[dict[str, str]]) -> rx.Component:
    return rx.cond(
        col["note"] != "",
        rx.cond(
            col["note_tone"] == "warn",
            tone_badge(col["note"], "warn", icon="info"),
            rx.text(col["note"], size="1", color=T.TEXT_MUTED),
        ),
    )


def _remove(col: rx.Var[dict[str, str]]) -> rx.Component:
    """✕ — only with 3 accounts: removing one of 2 would leave nothing to compare."""
    return rx.cond(
        col["remove_label"] != "",
        rx.icon_button(
            rx.icon("x", size=T.ICON_SM, aria_hidden="true"),
            type="button",
            variant="ghost",
            color_scheme="gray",
            size="2",
            min_width=_TARGET,
            min_height=_TARGET,
            margin="0",
            aria_label=col["remove_label"],
            title=col["remove_label"],
            on_click=S.remove(col["account_key"]),
        ),
    )


def _head(col: rx.Var[dict[str, str]]) -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.vstack(
                _handle(col["handle_wrap"], strong=True),
                rx.text(col["network"], size="1", color=T.TEXT_MUTED),
                spacing="0",
                align_items="start",
                min_width="0",
            ),
            rx.spacer(),
            _remove(col),
            spacing="2",
            align="center",
            width="100%",
        ),
        _note(col),
        spacing="1",
        align_items="start",
        width="100%",
        min_width="9rem",
    )


def _reel(col: rx.Var[dict[str, str]]) -> rx.Component:
    """Its best reel: the cover plays it in place (the screen's own player), «N vistas»."""
    from .discover_reels import _reel_media  # the screen imports this module

    return rx.cond(
        col["has_reel"] == "1",
        rx.vstack(
            rx.box(_reel_media(col), class_name="q-compare__reel"),
            rx.text(col["reel_views"], size="2", class_name="q-nums"),
            spacing="1",
            align_items="start",
        ),
        rx.text(MISSING, size="2", color=T.TEXT_MUTED),
    )


def _action(col: rx.Var[dict[str, str]]) -> rx.Component:
    """The close of each account: the Monday read for a competitor (RF-05's toggle and
    limit), its reels for an inspiration."""
    from .discover_reels import CHANGE_COMPETITORS_HREF, DiscoverReelsState, _button_link

    R = DiscoverReelsState
    key = col["account_key"]
    busy = R.competitor_busy == key
    on = R.weekly_keys.contains(key)
    weekly = rx.cond(
        on,
        rx.button(
            rx.icon("calendar-check", size=T.ICON_SM, aria_hidden="true"),
            vm.WEEKLY_ON,
            type="button",
            variant="soft",
            size="2",
            width="100%",
            min_height=_TARGET,
            margin="0",
            loading=busy,
            aria_label=col["weekly_on_name"],
            aria_pressed="true",
            title=col["weekly_on_name"],
            on_click=R.toggle_weekly(key),
        ),
        rx.cond(
            R.weekly_full,
            rx.vstack(
                rx.text(vm.WEEKLY_FULL, size="1", color=T.TEXT_MUTED),
                _button_link(
                    vm.WEEKLY_FULL_ACTION, CHANGE_COMPETITORS_HREF, icon="swords", full=True
                ),
                spacing="1",
                width="100%",
                align_items="stretch",
            ),
            rx.button(
                rx.icon("calendar-plus", size=T.ICON_SM, aria_hidden="true"),
                vm.WEEKLY_ADD,
                type="button",
                variant="surface",
                size="2",
                width="100%",
                min_height=_TARGET,
                margin="0",
                loading=busy,
                aria_label=col["weekly_add_name"],
                title=col["weekly_add_name"],
                on_click=R.toggle_weekly(key),
            ),
        ),
    )
    return rx.cond(
        col["kind"] == KIND_COMPETENCIA,
        weekly,
        rx.button(
            rx.icon("film", size=T.ICON_SM, aria_hidden="true"),
            vm.SEE_REELS,
            type="button",
            variant="soft",
            size="2",
            width="100%",
            min_height=_TARGET,
            margin="0",
            aria_label=col["see_reels_name"],
            title=col["see_reels_name"],
            on_click=S.see_reels(key),
        ),
    )


def _row_head(row: rx.Var[Any]) -> rx.Component:
    return rx.vstack(
        rx.text(row.label, size="2", weight="medium"),
        rx.cond(row.hint != "", rx.text(row.hint, size="1", color=T.TEXT_MUTED)),
        spacing="0",
        align_items="start",
    )


def _table_row(row: rx.Var[Any]) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(_row_head(row), min_width="11rem"),
        rx.foreach(
            row.cells,
            lambda cell: rx.table.cell(
                _unit(cell), aria_label=cell.spoken, vertical_align="middle"
            ),
        ),
    )


def _table() -> rx.Component:
    """A computer: the system's surface table (m-24946132's), the figures as row headers,
    one column per account."""
    return rx.box(
        rx.table.root(
            rx.table.header(
                rx.table.row(
                    rx.table.column_header_cell(aria_label=vm.TABLE_LABEL),
                    rx.foreach(
                        S.columns,
                        lambda c: rx.table.column_header_cell(
                            _head(c), text_transform="none", letter_spacing="normal"
                        ),
                    ),
                ),
            ),
            rx.table.body(
                rx.foreach(S.rows, _table_row),
                rx.table.row(
                    rx.table.row_header_cell(rx.text(vm.BEST_REEL, size="2", weight="medium")),
                    rx.foreach(S.columns, lambda c: rx.table.cell(_reel(c))),
                ),
                rx.foreach(S.tail_rows, _table_row),
                rx.table.row(
                    rx.table.row_header_cell(rx.text(vm.FRESHNESS, size="2", weight="medium")),
                    rx.foreach(
                        S.columns,
                        lambda c: rx.table.cell(rx.text(c["ago"], size="2", color=T.TEXT_MUTED)),
                    ),
                ),
                rx.table.row(
                    rx.table.row_header_cell(),
                    rx.foreach(S.columns, lambda c: rx.table.cell(_action(c))),
                ),
            ),
            variant="surface",
            width="100%",
        ),
        class_name="q-compare__table",
        width="100%",
    )


def _figure_card(row: rx.Var[Any]) -> rx.Component:
    """A phone: one card per figure, the accounts in rows, always in the same order."""
    return card(
        rx.vstack(
            _row_head(row),
            rx.foreach(
                row.cells,
                lambda cell: rx.box(
                    _handle(cell.handle_wrap),
                    _unit(cell),
                    class_name="q-compare__line",
                    aria_label=cell.spoken,
                    role="group",
                ),
            ),
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
        padding="0.75rem",
        width="100%",
        role="listitem",
    )


def _cards() -> rx.Component:
    heads = card(
        rx.vstack(
            rx.foreach(S.columns, _head),
            spacing="3",
            width="100%",
            align_items="stretch",
        ),
        padding="0.75rem",
        width="100%",
        role="listitem",
    )
    reels = card(
        rx.vstack(
            rx.text(vm.BEST_REEL, size="2", weight="medium"),
            # its own play keys: a press here never starts the hidden table's player too
            rx.foreach(
                S.phone_columns,
                lambda c: rx.box(_handle(c["handle_wrap"]), _reel(c), class_name="q-compare__line"),
            ),
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
        padding="0.75rem",
        width="100%",
        role="listitem",
    )
    actions = card(
        rx.vstack(
            rx.foreach(
                S.columns,
                lambda c: rx.vstack(
                    _handle(c["handle_wrap"]),
                    _action(c),
                    spacing="1",
                    width="100%",
                    align_items="stretch",
                ),
            ),
            spacing="3",
            width="100%",
            align_items="stretch",
        ),
        padding="0.75rem",
        width="100%",
        role="listitem",
    )
    return rx.flex(
        heads,
        rx.foreach(S.rows, _figure_card),
        reels,
        rx.foreach(S.tail_rows, _figure_card),
        rx.cond(S.freshness != "", rx.text(S.freshness, size="1", color=T.TEXT_MUTED)),
        actions,
        direction="column",
        gap="0.75rem",
        width="100%",
        class_name="q-compare__cards",
        role="list",
        aria_label=vm.FIGURES_LABEL,
    )


def _head_panel() -> rx.Component:
    """Over the comparison: what it is, how it reads, and the way back — the same soft
    panel as RF-07a's line."""
    return rx.vstack(
        rx.heading(vm.TITLE, size="4", as_="h2"),
        rx.text(vm.INTRO, size="2", color=T.TEXT_MUTED),
        rx.button(
            rx.icon("arrow-left", size=T.ICON_SM, aria_hidden="true"),
            vm.BACK,
            type="button",
            id=BACK_ID,
            variant="soft",
            size="2",
            min_height=_TARGET,
            margin="0",
            on_click=S.back,
        ),
        spacing="2",
        width="100%",
        align_items="start",
        background=T.CARD_BG,
        border_radius=T.RADIUS_CARD,
        padding="0.75rem",
        box_sizing="border-box",
    )


def compare_view() -> rx.Component:
    """In place of the screen's list while `showing`."""
    from .discover_reels import DiscoverReelsState

    body = rx.cond(
        S.load_error != "",
        rx.vstack(
            callout(S.load_error, "error"),
            rx.button(
                rx.icon("refresh-cw", size=T.ICON_SM, aria_hidden="true"),
                vm.RETRY,
                type="button",
                variant="soft",
                size="2",
                min_height=_TARGET,
                on_click=S.retry,
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        rx.cond(
            S.loading | (S.columns.length() == 0),
            rx.box(skeleton_rows(6, height="3rem"), width="100%", aria_busy="true"),
            rx.vstack(
                rx.cond(
                    DiscoverReelsState.competitor_error != "",
                    callout(DiscoverReelsState.competitor_error, "warn"),
                ),
                rx.cond(S.notice != "", callout(S.notice, "info")),
                _table(),
                _cards(),
                spacing="3",
                width="100%",
            ),
        ),
    )
    return rx.vstack(_head_panel(), body, spacing="4", width="100%", class_name="q-compare")


__all__ = [
    "AccountCompareState",
    "compare_button",
    "compare_view",
    "history_listener",
    "picker_block",
    "shortcut_panel",
]
