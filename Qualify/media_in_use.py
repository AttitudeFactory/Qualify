"""«Quitar» refused because a publication still uses the photo or video (m-25017286, ADR 49
§2.6, decision 6a): never a dead end. Under the sentence, one link per publication
(«Ver «título»» → /drafts/{id}) and, for a draft not yet approved, «Descartar borrador y
quitar la foto» — with a confirmation — through the generator's own discard
(`creative_provider.reject_draft`).

Shared by the catalog (product photos) and the Galería (business media): each state keeps
`in_use_pieces` (the rows below) and the draft the owner is about to discard.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import reflex as rx

from .ui import tokens as T

#: The draft status «Descartar» applies to: generated and not approved yet.
_DISCARDABLE = "generated"
_UNTITLED = "una publicación sin título"
#: The draft could not be discarded — the photo stays, nothing changed.
DISCARD_FAILED_TEXT = "No pudimos descartar el borrador. Tu foto sigue ahí. Inténtalo otra vez."


def _title(holder: Any) -> str:
    return " ".join(str(getattr(holder, "title", "") or "").split())


def in_use_rows(holders: Sequence[Any]) -> list[dict[str, str]]:
    """The links (and discard offers) of `MediaInUse.holders`, as the screen draws them."""
    rows: list[dict[str, str]] = []
    for holder in holders:
        title = _title(holder)
        named = f"«{title}»" if title else _UNTITLED
        rows.append(
            {
                "id": str(holder.draft_id),
                "title": title,
                "link": f"Ver {named}",
                "href": f"/drafts/{holder.draft_id}",
                "discard": "1" if getattr(holder, "status", "") == _DISCARDABLE else "",
            }
        )
    return rows


def discard_confirm_text(title: str, *, video: bool = False) -> str:
    """The confirmation before discarding: what goes, and that it cannot be undone."""
    named = f"el borrador «{title}»" if title else "el borrador sin título"
    medium = "el video" if video else "la foto"
    return f"Se borra {named} y {medium}. No se puede deshacer."


def discard_label(*, video: bool = False) -> str:
    return f"Descartar borrador y quitar {'el video' if video else 'la foto'}"


def discard_draft(tenant_id: UUID, draft_id: UUID) -> None:
    """Blocking: the generator's «Descartar» (reject, no new version) for one draft."""
    from .creative_provider import acting_user_id, reject_draft  # noqa: PLC0415

    user_id = acting_user_id(tenant_id)
    if user_id is None:
        raise LookupError("no acting user")
    reject_draft(
        tenant_id, draft_id, user_id, reason="discarded to remove its photo", regenerate=False
    )


def in_use_panel(
    rows: rx.Var[list[dict[str, str]]],
    on_discard: Any,
    *,
    label: rx.Var[str] | str,
) -> rx.Component:
    """The links under the refusal; `on_discard(id, title)` opens the confirmation."""
    return rx.cond(
        rows.length() > 0,
        rx.vstack(
            rx.foreach(
                rows,
                lambda row: rx.hstack(
                    rx.link(row["link"], href=row["href"], size="2"),
                    rx.cond(
                        row["discard"] != "",
                        rx.button(
                            label,
                            variant="ghost",
                            color_scheme="red",
                            size="2",
                            on_click=on_discard(row["id"], row["title"]),
                        ),
                    ),
                    spacing="3",
                    align="center",
                    wrap="wrap",
                ),
            ),
            spacing="1",
            width="100%",
            color=T.TEXT_MUTED,
        ),
    )


def discard_dialog(
    open_: rx.Var[bool],
    text: rx.Var[str],
    on_open_change: Any,
    on_confirm: Any,
    *,
    label: rx.Var[str] | str,
) -> rx.Component:
    """«¿Descartar el borrador?» — nothing goes until the owner confirms."""
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title("¿Descartar el borrador?"),
            rx.alert_dialog.description(text),
            rx.hstack(
                rx.alert_dialog.cancel(rx.button("Cancelar", variant="soft", color_scheme="gray")),
                rx.alert_dialog.action(rx.button(label, color_scheme="red", on_click=on_confirm)),
                spacing="3",
                justify="end",
                margin_top="16px",
            ),
        ),
        open=open_,
        on_open_change=on_open_change,
    )


__all__ = [
    "DISCARD_FAILED_TEXT",
    "discard_confirm_text",
    "discard_dialog",
    "discard_draft",
    "discard_label",
    "in_use_panel",
    "in_use_rows",
]
