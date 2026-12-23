"""«Antes de crear, elige cómo se verá tu marca» (m-25195547): the block of «Crear» and
«Variaciones». Part of `CreativeState`; the rule itself is `brand_style_gate`, the one the
server asks too.

It is read when the owner picks what to create (or arrives) and when the server refuses «Crear»
— never while they write: options that get ready meanwhile move nothing. With the switch off
(`one_notice`) there is no token, so nothing is mounted, read or queried."""

from __future__ import annotations

import asyncio
import logging
from typing import Final

import reflex as rx
from qualify_api.creative.brand_style_gate import GATED_KINDS, options_to_choose
from qualify_creative.enums import ContentKind

from .brand_style_choice_vm import screen_href
from .catalog_vm import VARIATIONS_RETURN_PATH
from .ui.steps_vm import STEP_PARAM

logger = logging.getLogger(__name__)

GATE_ID: Final = "q-style-gate"
TITLE: Final = "Antes de crear, elige cómo se verá tu marca"
READY_ONE: Final = "Ya tienes una opción lista."
READY_MANY: Final = "Ya tienes {} opciones listas."
WHAT_FOLLOWS: Final = (
    "Tus imágenes nuevas saldrán con la que elijas. Puedes cambiarla cuando quieras."
)
KEPT: Final = "Conservamos lo que llevas. Al elegir, sigues donde estabas."
CAROUSEL_NOTE: Final = "Por ahora, tus carruseles siguen con el diseño de siempre."
CHOOSE_LABEL: Final = "Elegir mi estilo"
OTHER_LABEL: Final = "Hacer un video o un guion"
#: The focus goes to the block's title once it is on screen.
FOCUS_SCRIPT: Final = (
    "setTimeout(() => {"
    f" const title = document.querySelector('#{GATE_ID} h2');"
    " if (title) { title.tabIndex = -1; title.focus(); }"
    " }, 150)"
)
_VARIATIONS: Final = "variations"


class StyleGate(rx.State, mixin=True):
    #: the token `style_gate_options` was read for; anything else has to be read again
    style_gate_read: str = ""
    style_gate_options: int = 0

    @rx.var
    def style_gate_token(self) -> str:
        """What is being created, when it waits for the choice; "" when it never does."""
        if not self.one_notice:
            return ""
        if self.gen_mode == _VARIATIONS:
            return _VARIATIONS
        gated = self.gen_mode == "create" and self.generator_view != "result"
        return self.brief_kind if gated and self.brief_kind in _GATED else ""

    @rx.var
    def style_gate_view(self) -> str:
        """ "reading", "blocked" or "" (the form)."""
        token = self.style_gate_token
        if not token:
            return ""
        if self.style_gate_read != token:
            return "reading"
        return "blocked" if self.style_gate_options > 0 else ""

    @rx.var
    def style_gate_text(self) -> str:
        count = self.style_gate_options
        ready = READY_ONE if count == 1 else READY_MANY.format(count)
        return f"{ready} {WHAT_FOLLOWS}"

    @rx.var
    def style_gate_kept(self) -> bool:
        """The owner already has something on this piece."""
        written = self.brief_topic.strip() or self.ad_scene_prompt.strip()
        photos = self.media_product_keys or self.media_background_key or self.clip_images
        return bool(
            self.selected_product_id
            or written
            or photos
            # «Carrusel» opens with empty slides: only words or a picture count
            or any(
                slide.get(field, "").strip()
                for slide in self.carousel_slides
                for field in ("scene", "photo_key", "key", "guide_key", "ref_key")
            )
            or self.source_pins
        )

    @rx.var
    def style_gate_carousel(self) -> bool:
        return self.style_gate_token == ContentKind.CAROUSEL.value

    def _forget_style_gate(self) -> None:
        """The next time what is being created is on screen, the state is read again."""
        self.style_gate_read = ""

    def refuse_style(self, options: int) -> None:
        """The server refused to create: the block takes the form's place."""
        self.one_notice = True  # the switch may have gone on since the page loaded
        self.style_gate_options = options
        self.style_gate_read = self.style_gate_token

    @rx.event(background=True)
    async def read_style_gate(self) -> None:
        async with self:
            token = self.style_gate_token
        if not token:
            return
        options = 0
        try:
            ids = await self._session_ids()
            if ids is not None:
                options = await asyncio.to_thread(options_to_choose, ids[0], ids[1])
        except Exception as exc:  # noqa: BLE001 — the form, never a skeleton for ever
            logger.warning("create style gate not read: %s", type(exc).__name__)
        async with self:
            if token == self.style_gate_token:
                self.style_gate_options, self.style_gate_read = options, token

    @rx.event
    def choose_style_first(self) -> rx.event.EventSpec:
        """«Elegir mi estilo», with the way back to this same step."""
        self._flush_phrase_drafts()
        self.create_resume_pending = self.style_gate_kept
        back = (
            VARIATIONS_RETURN_PATH
            if self.gen_mode == _VARIATIONS
            else f"/create?{STEP_PARAM}={self.create_step_n}"
        )
        return rx.redirect(screen_href(back))


_GATED: Final = frozenset(kind.value for kind in GATED_KINDS)
