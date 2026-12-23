"""The notice under «Qué decir» about the business's hours, address and ways to pay (m-25017300 §2).

Checked on leaving the field and when the step mounts (also the way back from «Datos de tu
negocio»): what is shown is what an image made now would print. Its own small state, so
Crear's text and photo are never touched.
"""

from __future__ import annotations

import asyncio
import logging
from uuid import UUID

import reflex as rx
from qualify_api.creative.layer_store import load_business_facts

from . import business_info_vm as info_vm
from . import create_data_notice_vm as vm
from .catalog_vm import CREATE_RETURN_PATH
from .creative_state import CreativeState, _image_layer_offered
from .nav_url import with_query
from .ui import callout
from .ui import tokens as T

logger = logging.getLogger(__name__)


class CreateDataNoticeState(rx.State):
    notices: list[vm.Notice] = []

    @rx.event(background=True)
    async def check(self, text: str) -> None:
        """The owner left the field, with `text` in it."""
        await self._check(text)

    @rx.event(background=True)
    async def check_current(self) -> None:
        """The step mounted: the text already there."""
        await self._check(None)

    async def _check(self, text: str | None) -> None:
        async with self:
            create = await self.get_state(CreativeState)
            kind = create.brief_kind
            identity = create._create_loaded_identity
            if text is None:
                text = create.ad_scene_prompt if kind == "static_flyer" else create.brief_topic
        found: list[vm.Notice] = []
        if kind in vm.KINDS and identity and any(vm.speaks_of(text)):
            tenant_id, brand_id = identity[0], identity[1]
            if _image_layer_offered(tenant_id):
                try:
                    facts = await asyncio.to_thread(
                        load_business_facts, UUID(tenant_id), UUID(brand_id)
                    )
                    found = vm.notices(
                        text,
                        hours=facts.hours or "",
                        address=facts.location or "",
                        payments=facts.payment or "",
                    )
                except Exception as exc:  # noqa: BLE001 — no notice, never a block
                    logger.warning("business data not read: %s", type(exc).__name__)
        async with self:
            self.notices = found

    @rx.event
    async def go(self, view: str) -> rx.event.EventSpec:
        """To «Datos de tu negocio», with the way back to this same step."""
        create = await self.get_state(CreativeState)
        back = with_query(CREATE_RETURN_PATH, paso=str(create.create_step_n))
        self.notices = []
        if view == info_vm.VIEW_SUMMARY:  # both are missing: one after the other
            return rx.redirect(with_query(info_vm.ROUTE, volver=back, ambos="1"))
        return rx.redirect(info_vm.address_for(view, 0, back))


def _notice(item: rx.Var[vm.Notice]) -> rx.Component:
    return rx.vstack(
        rx.cond(
            item.kind == vm.MISSING,
            callout(item.text, "info", live=False),
            rx.text(item.text, size="2", color=T.TEXT_MUTED, overflow_wrap="anywhere"),
        ),
        rx.button(
            item.button,
            type="button",
            variant=rx.cond(item.kind == vm.MISSING, "soft", "ghost"),
            size="3",
            min_height=T.TAP,
            on_click=CreateDataNoticeState.go(item.view),
        ),
        spacing="2",
        width="100%",
        align_items="start",
    )


def data_notice() -> rx.Component:
    """Under the step's text, for Imagen and Carrusel."""
    return rx.cond(
        (CreativeState.brief_kind == "static_flyer") | (CreativeState.brief_kind == "carousel"),
        rx.box(
            rx.foreach(CreateDataNoticeState.notices, _notice),
            on_mount=CreateDataNoticeState.check_current,
            aria_live="polite",
            width="100%",
        ),
    )
