"""`/create/datos` and `/create/datos/<datum>` — «Horario, menú y más» (m-25042561)."""

from __future__ import annotations

from typing import Any

import reflex as rx

from . import data_post_vm as vm
from .create_style_gate import CHOOSE_LABEL
from .create_style_gate import TITLE as STYLE_TITLE
from .data_post_state import DataPostState
from .ui import (
    app_shell,
    back_link,
    button_link,
    callout,
    card,
    choice_card,
    empty_state,
    loading_spinner,
    page_body,
    page_header,
    retry_callout,
    skeleton_rows,
    step_foot,
    step_frame,
    step_head,
)
from .ui import tokens as T
from .ui.route_history import route_history

S = DataPostState

_BIG = {"size": "3", "min_height": T.TAP}


def _muted(text: Any, **props: Any) -> rx.Component:
    return rx.text(text, size="2", color=T.TEXT_MUTED, **props)


def _column(*children: Any, **props: Any) -> rx.Component:
    return rx.vstack(
        *children,
        spacing="3",
        width="100%",
        align_items="stretch",
        **props,
    )


def _page(title: Any, back_label: str, back_href: str, *body: Any) -> rx.Component:
    return rx.fragment(
        page_header(title, kicker=back_link(back_label, href=back_href)),
        page_body(_column(*body), width="read"),
    )


# -- the list ------------------------------------------------------------------------------


def _notice(notice: rx.Var) -> rx.Component:
    return rx.cond(
        notice.text != "",
        rx.vstack(
            callout(notice.text, "warn"),
            rx.flex(
                rx.foreach(
                    notice.links,
                    lambda link: button_link(link.label, href=link.href, variant="soft", **_BIG),
                ),
                spacing="2",
                wrap="wrap",
            ),
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
    )


def _row(row: rx.Var[vm.Row]) -> rx.Component:
    link = rx.link(
        card(
            rx.hstack(
                rx.match(
                    row.key,
                    *[
                        (key, rx.icon(icon, size=18, aria_hidden="true", flex_shrink="0"))
                        for key, icon in vm.ICONS.items()
                    ],
                    rx.fragment(),
                ),
                rx.vstack(
                    rx.text(row.title, size="3", weight="medium"),
                    rx.text(
                        row.line,
                        size="2",
                        color=T.TEXT_MUTED,
                        overflow_wrap="anywhere",
                        display="-webkit-box",
                        overflow="hidden",
                        style={"WebkitLineClamp": "2", "WebkitBoxOrient": "vertical"},
                    ),
                    spacing="0",
                    flex="1",
                    min_width="0",
                    align_items="start",
                ),
                rx.icon("chevron-right", size=T.ICON_MD, aria_hidden="true", flex_shrink="0"),
                spacing="3",
                align="center",
                width="100%",
            ),
            interactive=True,
            padding="0.75rem 1rem",
            min_height="64px",
        ),
        href=row.href,
        aria_label=row.name,
        underline="none",
        color="inherit",
        class_name="q-link-inherit",
        display="block",
        width="100%",
    )
    return rx.vstack(
        link,
        _notice(row.stale),
        _notice(row.web_stale),
        spacing="2",
        width="100%",
        align_items="stretch",
    )


def _style_block() -> rx.Component:
    """Never an error: the style comes first."""
    ready = S.style_text != ""
    return card(
        rx.vstack(
            rx.heading(
                rx.cond(ready, STYLE_TITLE, vm.NO_STYLE_TITLE),
                size="5",
                as_="h2",
                text_align="center",
            ),
            _muted(rx.cond(ready, S.style_text, vm.NO_STYLE_TEXT), text_align="center"),
            rx.button(
                rx.cond(ready, CHOOSE_LABEL, vm.SEE_STYLE),
                on_click=S.choose_style,
                type="button",
                width="100%",
                **_BIG,
            ),
            spacing="3",
            align="center",
            width="100%",
        ),
        padding="1rem",
    )


def _list() -> rx.Component:
    return _page(
        vm.TITLE,
        vm.BACK_TO_CREATE,
        vm.CREATE_ROUTE,
        rx.cond(
            S.styled,
            rx.fragment(
                _muted(vm.SUBTITLE),
                rx.foreach(S.rows, _row),
            ),
            _style_block(),
        ),
    )


# -- the choices ---------------------------------------------------------------------------


def _option(label: Any, detail: Any, selected: Any, on_select: Any, role: str) -> rx.Component:
    return choice_card(
        rx.hstack(
            rx.cond(selected, rx.icon("check", size=T.ICON_MD, aria_hidden="true")),
            rx.vstack(
                rx.text(label, size="3", weight="medium"),
                rx.cond(detail != "", _muted(detail, overflow_wrap="anywhere")),
                spacing="0",
                align_items="start",
                min_width="0",
            ),
            spacing="3",
            align="center",
            width="100%",
        ),
        selected=selected,
        on_select=on_select,
        role=role,
        disabled=S.creating,
        padding="0.6rem 0.8rem",
        width="100%",
        min_height="48px",
    )


def _format() -> rx.Component:
    feed_text = rx.cond(S.several_pages, vm.FEED_PAGES, vm.FORMAT_OPTIONS[0][2])
    story_text = rx.cond(S.several_pages, vm.STORY_PAGES, vm.FORMAT_OPTIONS[1][2])
    options = [
        _option(label, detail, S.fmt == fmt, S.set_format(fmt), "radio")
        for (fmt, label, _), detail in zip(vm.FORMAT_OPTIONS, (feed_text, story_text), strict=True)
    ]
    return rx.grid(
        *options,
        # side by side from 360 px, one under the other below
        grid_template_columns=rx.breakpoints({"0px": "1fr", "360px": "1fr 1fr"}),
        spacing="2",
        width="100%",
        role="radiogroup",
        aria_label=vm.FORMAT_QUESTION,
    )


def _action_button(action: rx.Var[vm.Action], variant: str) -> rx.Component:
    return rx.cond(
        action.href != "",
        button_link(action.label, href=action.href, variant=variant, width="100%", **_BIG),
        rx.button(
            action.label,
            on_click=S.error_event(action.event),
            variant=variant,
            type="button",
            width="100%",
            **_BIG,
        ),
    )


def _action(action: rx.Var[vm.Action]) -> rx.Component:
    return _action_button(action, "soft")


def _main_action(action: rx.Var[vm.Action]) -> rx.Component:
    """The one action of an empty notice (§12.5)."""
    return _action_button(action, "solid")


def _error() -> rx.Component:
    return rx.cond(
        S.error_text != "",
        rx.vstack(
            callout(S.error_text, "error", overflow_wrap="anywhere"),
            rx.foreach(S.error_actions, _action),
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
    )


def _progress() -> rx.Component:
    return rx.box(
        rx.cond(
            S.creating,
            _muted(
                rx.cond(
                    S.slow,
                    rx.cond(S.datum == vm.MENU, vm.CREATING_SLOW, vm.CREATING_SLOW_OTHER),
                    vm.CREATING_TEXT,
                )
            ),
        ),
        aria_live="polite",
    )


def _menu_warning() -> rx.Component:
    return rx.cond(
        S.datum == vm.MENU,
        callout(
            rx.cond(S.fmt == vm.FEED, vm.MENU_WARNING_FEED, vm.MENU_WARNING_STORY),
            "info",
        ),
    )


def _unpriced() -> rx.Component:
    return rx.box(
        rx.cond(S.unpriced != "", callout(S.unpriced, "warn")),
        aria_live="polite",
        width="100%",
    )


def _create_button() -> rx.Component:
    return rx.button(
        rx.cond(S.creating, loading_spinner("sm")),
        rx.cond(S.creating, vm.CREATING, S.create_label),
        on_click=S.submit,
        disabled=S.creating | (S.reason != ""),
        aria_busy=S.creating,
        type="button",
        width="100%",
        **_BIG,
    )


def _summary() -> rx.Component:
    return card(
        rx.vstack(
            rx.foreach(S.summary, lambda line: rx.text(line, size="2", overflow_wrap="anywhere")),
            rx.button(
                vm.CHANGE_SHOWN,
                on_click=S.back_step,
                variant="ghost",
                type="button",
                disabled=S.creating,
                **_BIG,
            ),
            spacing="1",
            width="100%",
            align_items="start",
        ),
        padding="1rem",
    )


def _one_screen() -> rx.Component:
    """Horario, Ubicación and Formas de pago."""
    return _page(
        S.title,
        vm.TITLE,
        vm.ROUTE,
        rx.text(vm.PRINTED, size="2", weight="medium"),
        card(
            rx.vstack(
                rx.foreach(
                    S.printed, lambda line: rx.text(line, size="3", overflow_wrap="anywhere")
                ),
                rx.cond(
                    ~S.creating,
                    button_link(S.edit_label, href=S.edit_href, variant="ghost", **_BIG),
                ),
                spacing="1",
                width="100%",
                align_items="start",
            ),
            padding="1rem",
        ),
        rx.cond(S.datum == vm.PAYMENTS, _muted(vm.ONLY_NAMES)),
        rx.text(vm.FORMAT_QUESTION, size="3", weight="medium"),
        _format(),
        _error(),
        _create_button(),
        _progress(),
        _muted(vm.AFTER_CREATE),
    )


def _network(
    rows: rx.Var, chosen: rx.Var[str], label: str, question: str, pick: Any, toggle: Any
) -> rx.Component:
    """One candidate is a box to mark; several are one choice, with «Ninguno»."""
    return rx.cond(
        rows.length() == 1,
        rx.foreach(
            rows,
            lambda row: _option(label, row[1], chosen == row[0], toggle(row[0]), "checkbox"),
        ),
        rx.cond(
            rows.length() > 1,
            rx.vstack(
                rx.text(question, size="2", weight="medium"),
                rx.foreach(
                    rows,
                    lambda row: _option(row[1], "", chosen == row[0], pick(row[0]), "radio"),
                ),
                _option(vm.NONE_LABEL, "", chosen == vm.NONE, pick(vm.NONE), "radio"),
                spacing="2",
                width="100%",
                role="radiogroup",
                aria_label=question,
            ),
        ),
    )


def _add_links() -> rx.Component:
    def link(label: str, href: str) -> rx.Component:
        return button_link(label, href=href, variant="ghost", **_BIG)

    return rx.flex(
        rx.cond(S.phones.length() == 0, link(vm.CONNECT_WHATSAPP, vm.connections_href())),
        rx.cond(S.accounts.length() == 0, link(vm.CONNECT_INSTAGRAM, vm.connections_href())),
        rx.cond(
            S.web_address == "",
            link(vm.ADD_WEBSITE, vm.editor_href(vm.WEBSITE_VIEW, vm.CONTACT)),
        ),
        direction="column",
        align="start",
        spacing="3",
    )


def _contact_step() -> rx.Component:
    return _column(
        _progress(),
        _muted(vm.PUBLIC_NOTE),
        _network(
            S.phones,
            S.whatsapp,
            vm.WHATSAPP,
            vm.WHICH_WHATSAPP,
            S.pick_whatsapp,
            S.toggle_whatsapp,
        ),
        _network(
            S.accounts,
            S.instagram,
            vm.INSTAGRAM,
            vm.WHICH_INSTAGRAM,
            S.pick_instagram,
            S.toggle_instagram,
        ),
        rx.cond(
            S.web_address != "",
            _option(vm.WEBSITE, S.web_address, S.website, S.toggle_website, "checkbox"),
        ),
        rx.cond(S.web_changed, callout(vm.WEBSITE_CHANGED, "warn")),
        _add_links(),
        _error(),
    )


def _category(row: rx.Var) -> rx.Component:
    return _option(row[0], row[1], row[2], S.toggle_category(row[0]), "checkbox")


def _menu_step() -> rx.Component:
    return _column(
        _progress(),
        _error(),
        rx.cond(
            S.gallery_needed,
            button_link(vm.GO_TO_GALLERY, href=vm.catalog_href(), variant="soft", **_BIG),
        ),
        _muted(vm.AVAILABLE_NOTE),
        rx.flex(
            rx.button(vm.MARK_ALL, on_click=S.mark_all, variant="ghost", type="button", **_BIG),
            rx.button(vm.CLEAR_ALL, on_click=S.clear_all, variant="ghost", type="button", **_BIG),
            spacing="4",
            wrap="wrap",
        ),
        rx.vstack(
            rx.foreach(S.category_rows, _category),
            spacing="2",
            width="100%",
            role="group",
            aria_label=vm.WHAT_TO_SHOW,
        ),
        rx.text(S.total_text, size="2", weight="medium"),
        _unpriced(),
    )


def _publish_step() -> rx.Component:
    return _column(
        _summary(),
        _format(),
        _error(),
        _unpriced(),
        _menu_warning(),
        _progress(),
        _muted(vm.AFTER_CREATE),
    )


def _two_steps() -> rx.Component:
    first = S.step == 1
    return step_frame(
        rx.cond(
            first,
            rx.cond(S.datum == vm.CONTACT, _contact_step(), _menu_step()),
            _publish_step(),
        ),
        head=step_head(
            rx.cond(first, vm.WHAT_TO_SHOW, vm.FORMAT_QUESTION),
            step=S.step,
            total=2,
            back_label=vm.TITLE,
            back_href=vm.ROUTE,
        ),
        foot=step_foot(
            S.primary_label,
            step=S.step,
            on_primary=rx.cond(first, S.next_step, S.submit),
            on_back=S.back_step,
            primary_disabled=(S.reason != "") | S.arming,
            primary_busy=S.creating,
            reason=S.reason,
        ),
        step=S.step,
        width="read",
    )


def _single_menu() -> rx.Component:
    """One category: nothing to choose."""
    return _page(
        vm.FORMAT_QUESTION,
        vm.TITLE,
        vm.ROUTE,
        card(rx.foreach(S.summary, lambda line: rx.text(line, size="2")), padding="1rem"),
        rx.cond(
            S.one_category_too_long,
            rx.vstack(
                callout(vm.MENU_TOO_LONG_ONE, "error"),
                button_link(vm.GO_TO_GALLERY, href=vm.catalog_href(), variant="soft", **_BIG),
                spacing="2",
                width="100%",
                align_items="stretch",
            ),
        ),
        _error(),
        _format(),
        _unpriced(),
        _menu_warning(),
        _create_button(),
        _progress(),
        _muted(vm.AFTER_CREATE),
    )


def _missing() -> rx.Component:
    """Reached by its address without the datum: never an empty form."""
    # «no_contact» is the one exception to one action per notice (§12.5): connecting the
    # networks and adding the website are two equivalent ways to do the same thing.
    alternatives, main = (
        rx.vstack(rx.foreach(actions, draw), spacing="2", width="100%", align_items="stretch")
        for actions, draw in ((S.missing_actions, _action), (S.missing_actions[:1], _main_action))
    )
    return _page(
        S.title,
        vm.TITLE,
        vm.ROUTE,
        rx.cond(
            S.missing == "no_contact",
            empty_state(
                "phone", vm.NO_CONTACT_TITLE, vm.NO_CONTACT_TEXT, action=alternatives, card=True
            ),
            empty_state("store", S.title, S.missing_text, action=main, card=True),
        ),
    )


def _stories() -> rx.Component:
    return _page(
        S.stories_title,
        vm.TITLE,
        vm.ROUTE,
        _muted(vm.STORIES_TEXT),
        button_link(vm.FIRST_STORY, href=S.first_story, width="100%", **_BIG),
        rx.flex(
            rx.foreach(
                S.other_stories,
                lambda story: button_link(story[1], href=story[0], variant="soft", **_BIG),
            ),
            spacing="2",
            wrap="wrap",
        ),
    )


def _screen() -> rx.Component:
    return rx.cond(
        S.datum == "",
        _list(),
        rx.cond(
            ~S.styled,
            _page(S.title, vm.TITLE, vm.ROUTE, _style_block()),
            rx.cond(
                S.stories.length() > 0,
                _stories(),
                rx.cond(
                    S.missing != "",
                    _missing(),
                    rx.cond(
                        S.two_steps,
                        _two_steps(),
                        rx.cond(S.datum == vm.MENU, _single_menu(), _one_screen()),
                    ),
                ),
            ),
        ),
    )


def data_post_index() -> rx.Component:
    return app_shell(
        route_history(S.enter_history, ack=S.history_ack, on_leave=S.leave_page),
        rx.cond(
            S.load_error != "",
            page_body(
                retry_callout(S.load_error, S.retry_load, session_lost=S.session_lost),
                width="read",
            ),
            rx.cond(
                S.allowed & S.loaded,
                _screen(),
                page_body(skeleton_rows(rows=5, height="4rem"), width="read"),
            ),
        ),
    )
