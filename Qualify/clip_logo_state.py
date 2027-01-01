"""m-25454613 / m-25454614: what the owner does on the preview of «Arma tu video» — choose a
text or the logo, move it — and the logo's own panel, mixed into `CreativeState` (the
Clip's editor lives there). The rules are `clip_logo_vm`'s and `clip_texts_vm`'s."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import reflex as rx

from . import clip_editor_vm, clip_texts_vm
from . import clip_logo_vm as vm
from .creative_provider import brand_media, only_svg_logos

logger = logging.getLogger(__name__)

#: A renewed address lasts an hour: one that fails this soon is a file that cannot be
#: drawn, not an address that expired.
_FRESH_S = 300


class ClipLogoMixin(rx.State, mixin=True):
    #: The logo the owner put on the video (`clip_logo_vm`), {} = none. Never
    #: `brand_logo_key`: that one the app may pick by itself.
    clip_logo: dict[str, Any] = {}
    #: The brand has a logo, but in a format the video cannot use.
    clip_logo_svg_only: bool = False
    #: The last address whose failure was answered, the one that answer gave and when.
    _clip_logo_asked: str = ""
    _clip_logo_minted: str = ""
    _clip_logo_minted_at: float = 0.0

    def _clip_close_pick(self) -> str:
        """What stays chosen on the preview when the side panel closes (m-25454613): the
        logo just put, or the text just written («» = nothing)."""
        flow = clip_editor_vm.flow_of(self.clip_edit_block)
        if not self._clip_local():
            return ""
        if flow == clip_editor_vm.FLOW_LOGO and self.clip_logo:
            return vm.BLOCK
        if flow != clip_editor_vm.FLOW_TEXT:
            return ""
        uid = self._clip_text_current()
        written = any(
            u.get("uid") == uid and str(u.get("text") or "").strip() for u in self.clip_text_uses
        )
        return clip_texts_vm.text_block_id(uid) if written else ""

    @rx.var
    def clip_logo_choices(self) -> list[dict[str, str]]:
        return vm.choices(self.clip_logo, self.brand_media_items)

    @rx.var
    def clip_logo_missing(self) -> bool:
        return vm.is_missing(self.clip_logo, self.brand_media_items)

    @rx.var
    def clip_logo_size(self) -> int:
        return vm.size_percent(self.clip_logo)

    @rx.var
    def clip_logo_row(self) -> dict[str, str]:
        """What the preview draws: nothing while the timeline has no photo or video."""
        asset = vm.asset_of(self.clip_logo, self.brand_media_items)
        return vm.preview_row(
            self.clip_logo if self._clip_local() else {}, str(asset["view"]) if asset else ""
        )

    @rx.event(background=True)
    async def check_clip_logo(self) -> None:
        """The panel opened with no logo to choose: is there one the video cannot use?"""
        ids = await self._session_ids()
        if ids is None:
            return
        try:
            found = await asyncio.to_thread(only_svg_logos, ids[0], ids[1])
        except Exception as exc:  # noqa: BLE001 — the panel then says there is none yet
            logger.warning("brand logos not read: %s", type(exc).__name__)
            return
        async with self:
            self.clip_logo_svg_only = found

    @rx.event(background=True)
    async def renew_clip_logo(self) -> None:
        """The logo's picture did not load: its address lasts an hour, so ask for another
        one. Never twice for the same address, nor for one just given (a file that cannot
        be drawn would be asked for in a loop)."""
        async with self:
            asset = vm.asset_of(self.clip_logo, self.brand_media_items)
            if asset is None:
                return
            view = asset["view"]
            fresh_one = (
                view == self._clip_logo_minted
                and time.time() - self._clip_logo_minted_at < _FRESH_S
            )
            if view == self._clip_logo_asked or fresh_one:
                return
            self._clip_logo_asked = view
        ids = await self._session_ids()
        if ids is None:
            return
        try:
            rows = await asyncio.to_thread(brand_media, ids[0], ids[1])
        except Exception as exc:  # noqa: BLE001 — the video does not depend on this picture
            logger.warning("logo view not renewed: %s", type(exc).__name__)
            return
        fresh = {row["key"]: row["view"] for row in rows}
        async with self:
            self.brand_media_items = [
                {**item, "view": fresh.get(item["key"], item.get("view", ""))}
                for item in self.brand_media_items
            ]
            self._clip_logo_minted = fresh.get(asset["key"], "")
            self._clip_logo_minted_at = time.time()

    @rx.event
    def choose_clip_logo(self, key: str) -> None:
        """A logo of the brand's: on the video, or in the place of the one there."""
        known = {row["key"] for row in vm.choices({}, self.brand_media_items)}
        if key not in known or key == self.clip_logo.get("key"):
            return
        said = vm.CHANGED_LINE if self.clip_logo else vm.ADDED_LINE
        self.clip_logo = vm.put(self.clip_logo, key)
        self.clip_edit_notice = said

    @rx.event
    def resize_clip_logo(self, value: list[int | float]) -> None:
        self.clip_logo = vm.sized(self.clip_logo, value[0] if value else None)

    @rx.event
    def remove_clip_logo(self) -> list[Any]:
        """«Quitar logo». In the side panel it stays open, on the logos to choose from."""
        chosen = self.clip_edit_block == vm.BLOCK
        self.clip_logo = {}
        events = [*self._clip_choose(""), self._clip_focus_after("")] if chosen else []
        self.clip_edit_notice = vm.REMOVED_LINE
        return events

    @rx.event
    def move_on_clip_preview(self, block: str, action: str, x: float, y: float) -> list[Any]:
        """What `assets/preview-drag.js` sends: «choose», «release» or «move» (once, on
        letting go; the centre is already inside the safe zone). The one moved is chosen
        too. The preview itself says where it is: the timeline's line stays quiet."""
        if action == "release":
            return self._clip_choose("", reveal=False) if block == self.clip_edit_block else []
        logo, uid = block == vm.BLOCK, clip_texts_vm.text_uid(block)
        if not (self.clip_logo if logo else self._clip_text_has(uid)):
            return []
        events = [] if block == self.clip_edit_block else self._clip_choose(block, reveal=False)
        if action != "move":
            return events
        if logo:
            self.clip_logo = vm.moved(self.clip_logo, x, y)
        else:
            self._clip_text_apply(uid, lambda uses, at: clip_texts_vm.set_position(uses, at, x, y))
        self.clip_edit_notice = ""
        return events
