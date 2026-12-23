"""The old-data warning outside «Datos de tu negocio» (m-25042561): «Tu semana» and «Revisar
publicación», there until the piece goes out (m-25398007). It only warns, it never blocks an
approval. Same rule as the other notices (`qualify_api.business_info.stale`); nothing is read
with `QUALIFY_BRAND_STYLE` off.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import reflex as rx
from qualify_api.business_info.stale import StalePiece, stale_piece, stale_scheduled
from qualify_api.creative.brand_style_switch import brand_style_enabled

from . import data_post_vm as data_vm
from .auth_state import AuthState
from .catalog_vm import can_create_with_product, create_with_product_href
from .creative_provider import default_brand_id
from .creative_state import CreativeState
from .planner_provider import tenant_timezone
from .planner_vm import notice_when
from .tenant import tenant_uuid
from .ui import button_link, callout
from .ui import tokens as T

logger = logging.getLogger(__name__)

SEE_WHICH = "Ver cuáles"
HIDE = "Ocultar"
SEE_PIECE = "Ver publicación"
CREATE_NEW = "Crear una nueva"
#: A row of the list names the datum the piece shows old.
ROW_LABELS = {
    "hours": "Tu horario",
    "location": "Tu dirección",
    "payment": "Tus formas de pago",
    "contact": "Tu contacto",
    "website": "Tu página web",
    "products": "Tus productos",
    "price": "El precio de un producto",
}
SEVERAL_LABEL = "Varios datos"
_BIG = {"size": "3", "min_height": T.TAP}


def week_text(total: int) -> str:
    """«Tu semana»'s warning ("" = nothing to say)."""
    if not total:
        return ""
    if total == 1:
        return (
            "1 publicación programada muestra datos que ya cambiaste. Revísala antes de que salga."
        )
    return (
        f"{total} publicaciones programadas muestran datos que ya cambiaste. "
        "Revísalas antes de que salgan."
    )


@dataclass(frozen=True)
class WeekRow:
    text: str
    href: str


def week_rows(pieces: Iterable[StalePiece], zone: ZoneInfo) -> list[WeekRow]:
    today = datetime.now(zone).date()
    rows = []
    for piece in pieces:
        label = SEVERAL_LABEL if len(piece.kinds) > 1 else ROW_LABELS[next(iter(piece.kinds))]
        when = ""
        if piece.scheduled_at is not None:
            when = notice_when(piece.scheduled_at.astimezone(zone), today)
        rows.append(WeekRow(" · ".join(x for x in (label, when) if x), f"/drafts/{piece.draft_id}"))
    return rows


def review_text(piece: StalePiece) -> str:
    several = len(piece.kinds) > 1
    shown = data_vm.SEVERAL_OLD if several else data_vm.OLD_DATA[next(iter(piece.kinds))]
    text = f"La imagen muestra {shown}. Si la apruebas, sale así."
    if not piece.from_data:
        return text
    return f"{text} Puedes crear una nueva con los datos de hoy y descartar esta."


def _new_price_product(piece: StalePiece) -> UUID | None:
    """The product to make today's piece with: only when its price is all that is old and
    the Galería button would be on."""
    if piece.kinds != {"price"} or not can_create_with_product(piece.remake_photos):
        return None
    return piece.remake_product


def approved_text(piece: StalePiece) -> str:
    """The same warning once the piece is approved or scheduled and has not gone out."""
    several = len(piece.kinds) > 1
    shown = data_vm.SEVERAL_OLD if several else data_vm.OLD_DATA[next(iter(piece.kinds))]
    scheduled = piece.where == "week"
    then = "Está programada y va a salir así." if scheduled else "Si la publicas, sale así."
    text = f"La imagen muestra {shown}. {then}"
    if piece.from_data:
        today = "los datos de hoy"
    elif _new_price_product(piece):
        today = "el precio de hoy"
    else:
        # this screen discards nothing approved: it says where that is done
        where = "cancélala en Tu semana" if scheduled else "descártala en Aprobados"
        return f"{text} Si no la quieres así, {where}."
    instead = "cancelar esta en Tu semana" if scheduled else "descartar esta en Aprobados"
    return f"{text} Puedes crear una nueva con {today} y {instead}."


def approved_href(piece: StalePiece) -> str:
    """«Crear una nueva» once approved: for an old price, as the product's Galería button."""
    product = _new_price_product(piece)
    return create_with_product_href(str(product)) if product else new_href(piece)


def new_href(piece: StalePiece) -> str:
    """Where «Crear una nueva» leads ("" = the piece was not made from the data)."""
    if not piece.from_data:
        return ""
    if len(piece.kinds) > 1:
        return data_vm.ROUTE
    return data_vm.screen_path(data_vm.DATUM_OF_KIND[next(iter(piece.kinds))])


def scheduled_rows(tenant_id: UUID) -> list[WeekRow]:
    """Blocking. Hours in the business's own zone."""
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        return []
    pieces = stale_scheduled(tenant_id, brand_id)
    return week_rows(pieces, ZoneInfo(tenant_timezone(tenant_id))) if pieces else []


def piece_of(tenant_id: UUID, draft_id: UUID) -> StalePiece | None:
    """Blocking."""
    brand_id = default_brand_id(tenant_id)
    return stale_piece(tenant_id, brand_id, draft_id) if brand_id else None


class StaleNoticeState(rx.State):
    rows: list[WeekRow] = []
    listed: bool = False
    #: the piece the review's warning is about
    piece_id: str = ""
    piece_text: str = ""
    piece_approved_text: str = ""
    piece_href: str = ""
    piece_approved_href: str = ""

    @rx.var
    def week_notice(self) -> str:
        return week_text(len(self.rows))

    @rx.var
    def first_href(self) -> str:
        return self.rows[0].href if self.rows else ""

    async def _tenant(self) -> UUID | None:
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = auth.session_tenant_id
        return tenant_uuid(session_tenant_id) if session_tenant_id else None

    async def _read[T](self, call: Callable[..., T], *args: object) -> T | None:
        """None with the switch off, without a session or when it cannot be read: the
        screen works without the warning."""
        tenant_id = await self._tenant()
        if tenant_id is None or not brand_style_enabled(tenant_id):
            return None
        try:
            return await asyncio.to_thread(call, tenant_id, *args)
        except Exception as exc:  # noqa: BLE001
            logger.warning("old data warning not read: %s", type(exc).__name__)
            return None

    @rx.event
    def toggle_list(self) -> None:
        self.listed = not self.listed

    @rx.event(background=True)
    async def load_week(self) -> None:
        async with self:
            self.rows, self.listed = [], False
        rows = await self._read(scheduled_rows)
        async with self:
            self.rows = rows or []

    @rx.event(background=True)
    async def load_piece(self) -> None:
        async with self:
            self.piece_id = self.piece_text = self.piece_approved_text = ""
            self.piece_href = self.piece_approved_href = ""
            raw = str(getattr(self, "draft_id", ""))
        try:
            draft_id = UUID(raw)
        except ValueError:
            return
        piece = await self._read(piece_of, draft_id)
        async with self:
            if piece is not None and str(getattr(self, "draft_id", "")) == raw:
                self.piece_id = str(draft_id)
                self.piece_text, self.piece_href = review_text(piece), new_href(piece)
                self.piece_approved_text = approved_text(piece)
                self.piece_approved_href = approved_href(piece)


S = StaleNoticeState


def _row(row: rx.Var[WeekRow]) -> rx.Component:
    return rx.link(
        row.text,
        href=row.href,
        size="2",
        display="flex",
        align_items="center",
        min_height=T.TAP,
        width="100%",
        flex_shrink="0",
    )


def week_notice() -> rx.Component:
    """Top of «Tu semana». The list opens inside the notice and scrolls; the calendar is not
    touched."""
    several = rx.vstack(
        rx.button(
            rx.cond(S.listed, HIDE, SEE_WHICH),
            on_click=S.toggle_list,
            aria_expanded=S.listed,
            variant="soft",
            type="button",
            **_BIG,
        ),
        rx.cond(
            S.listed,
            rx.vstack(
                rx.foreach(S.rows, _row),
                spacing="0",
                width="100%",
                max_height="18rem",
                overflow_y="auto",
            ),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )
    return rx.cond(
        S.week_notice != "",
        rx.vstack(
            callout(S.week_notice, "warn"),
            rx.cond(
                S.rows.length() == 1,
                button_link(SEE_PIECE, href=S.first_href, variant="soft", **_BIG),
                several,
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


def _notice(shown_now: rx.Var[bool], text: rx.Var[str], href: rx.Var[str]) -> rx.Component:
    return rx.cond(
        (S.piece_text != "") & (S.piece_id == CreativeState.draft.draft_id) & shown_now,
        rx.vstack(
            callout(text, "warn"),
            rx.cond(
                href != "",
                button_link(CREATE_NEW, href=href, variant="soft", **_BIG),
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
    )


def review_notice() -> rx.Component:
    """While the piece waits for approval: before «Aprobar»."""
    return _notice(CreativeState.draft.status == "generated", S.piece_text, S.piece_href)


def approved_notice() -> rx.Component:
    """Approved or scheduled and not gone out: at the top, in view on entering."""
    status = CreativeState.draft.status
    waiting = (status == "approved") | (status == "staged")
    return _notice(waiting, S.piece_approved_text, S.piece_approved_href)
