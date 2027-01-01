"""m-25454613 / m-25454614: the logo of «Editar video» and what the owner does on its preview
(choose a text or the logo, move it), mixed into `ClipMadeEditorState`. The rules are
`clip_logo_vm`'s, `clip_texts_vm`'s and `clip_made_editor_vm`'s; its vars are plain ones,
written by `_draw_logo` with the rest of the screen."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final
from uuid import UUID

import reflex as rx

from . import clip_logo_vm, clip_texts_vm
from . import clip_made_editor_vm as vm
from .creative_provider import brand_media, only_svg_logos

logger = logging.getLogger(__name__)

#: An address is asked again at most this often, by file: one that fails sooner is a file
#: that cannot be drawn, not an address that expired.
RENEW_EVERY_S: Final = 300.0
#: The orbit menu gives the focus back to a «+» that leaves with the choice: the panel takes it.
_FOCUS_PANEL: Final = (
    "setTimeout(() => { document.querySelector('[data-tl-panel=\"logo\"]')"
    "?.focus({preventScroll: true}); window.__qTimeline?.reveal('logo'); }, 150)"
)
#: «Listo» with the logo on the video: the preview comes into view, and the focus goes to
#: the logo there, or to the picture while its handle is not drawn yet.
SHOW_LOGO: Final = (
    "setTimeout(() => { const frame = document.querySelector("
    "'.q-edit--made .q-edit-seq .q-edit-preview__frame'); if (!frame) return;"
    " const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
    " frame.scrollIntoView({behavior: calm ? 'auto' : 'smooth', block: 'center'});"
    " let to = frame.querySelector('[data-vt-handle=\"logo\"]');"
    " if (!to || !to.offsetParent) { to = frame; to.tabIndex = -1; }"
    " to.focus({preventScroll: true}); }, 150)"
)


async def read_brand_logos(tenant_id: UUID, brand_id: UUID) -> list[dict[str, str]] | None:
    """The Brand Kit's logos (`brand_media` rows); None when they could not be read."""
    try:
        rows = await asyncio.to_thread(brand_media, tenant_id, brand_id)
    except Exception as exc:  # noqa: BLE001 — the video is edited without them
        logger.warning("made clip logos not read: %s", type(exc).__name__)
        return None
    return [row for row in rows if row.get("kind") == "logo"]


def with_logo_views(paths: dict[str, str], logos: list[dict[str, str]] | None) -> dict[str, str]:
    """`paths` (`file_paths`) with the Brand Kit's addresses for its logos: an empty one
    never takes the place of the brand's."""
    views = {row["key"]: row["view"] for row in logos or []}
    return {**views, **{key: path for key, path in paths.items() if path or not views.get(key)}}


class ClipMadeLogoMixin(rx.State, mixin=True):
    # -- what the panel and the preview draw (`_draw_logo`) --
    seq_logo: dict[str, str] = {}
    logo_choices: list[dict[str, str]] = []
    logo_on: bool = False
    logo_size: int = 0
    #: The one on the video is not in the brand any more.
    logo_missing: bool = False
    #: The brand's logos could not be read.
    logo_unread: bool = False
    #: The brand has a logo, but in a format the video cannot use.
    logo_svg_only: bool = False
    #: The warning about parts with AI made with the logo on them ("" = none).
    logo_painted_line: str = ""
    #: Where a logo is uploaded, with the way back here.
    logo_upload_url: str = clip_logo_vm.UPLOAD_URL

    _brand_logos: list[dict[str, str]] = []
    #: When each file's address was last asked again.
    _logo_asked: dict[str, float] = {}

    def _reset_logo(self) -> None:
        self.seq_logo, self.logo_choices = {}, []
        self.logo_on = self.logo_missing = self.logo_unread = False
        self.logo_svg_only = False
        self.logo_painted_line = ""
        self.logo_size = 0
        self.logo_upload_url = clip_logo_vm.UPLOAD_URL
        self._brand_logos, self._logo_asked = [], {}

    def _draw_logo(self, clip: vm.MadeClip, back: str) -> None:
        """`back`: this editor's address. The files' addresses are `_paths`'."""
        rows = [{**row, "view": self._paths.get(row["key"], "")} for row in self._brand_logos]
        logo = clip.logo
        self.logo_choices = clip_logo_vm.choices(logo, rows)
        self.logo_on = bool(logo)
        self.logo_size = clip_logo_vm.size_percent(logo)
        self.logo_missing = not self.logo_unread and clip_logo_vm.is_missing(logo, rows)
        self.logo_painted_line = clip_logo_vm.painted_line(
            any(block.logo_painted for block in clip.blocks),
            self.logo_on,
            bool(self.logo_choices),
        )
        self.logo_upload_url = clip_logo_vm.upload_url(back)
        self.seq_logo = clip_logo_vm.preview_row(logo, self._paths.get(str(logo.get("key")), ""))

    @rx.var
    def preview_picked(self) -> str:
        """The thing chosen on the preview: the chosen block, when it is drawn there."""
        block = self.selected
        return block if block == clip_logo_vm.BLOCK or block.startswith("text-") else ""

    def _add_logo(self) -> list[Any]:
        """«Agregar → Logo»: its panel, whether there is one on the video or not."""
        self._choose(clip_logo_vm.BLOCK)
        return [rx.call_script(_FOCUS_PANEL)]

    @rx.event
    def choose_logo(self, key: str) -> None:
        """A logo of the brand's: on the video, or in the place of the one there."""
        clip = self._made()
        if self._busy() or clip is None or key not in {row["key"] for row in self._brand_logos}:
            return
        line = clip_logo_vm.CHANGED_LINE if clip.logo else clip_logo_vm.ADDED_LINE
        self._take(vm.set_logo(clip, clip_logo_vm.put(clip.logo, key)), line)

    @rx.event
    def resize_logo(self, value: list[int | float]) -> None:
        clip = self._made()
        if self._busy() or clip is None:
            return
        self._take(vm.set_logo(clip, clip_logo_vm.sized(clip.logo, value[0] if value else None)))

    @rx.event
    def remove_logo(self) -> rx.event.EventSpec | None:
        """«Quitar logo»: out of the video, and «Deshacer» gives it back."""
        clip = self._made()
        if self._busy() or clip is None:
            return None
        if not self._take(vm.set_logo(clip, {}), clip_logo_vm.REMOVED_LINE):
            return None
        self._undo = (clip, list(self._missing), clip_logo_vm.BLOCK, self.notice)
        self.can_undo = True
        self._choose("")  # the undo line stays said
        return self._focus_block("")

    @rx.event
    def move_on_preview(self, block: str, action: str, x: float, y: float) -> None:
        """What `assets/preview-drag.js` sends: «choose», «release» or «move» (once, on
        letting go). The one moved is chosen too, without leaving the preview for its panel.
        The preview itself says where it is: the timeline's line stays quiet."""
        clip = self._made()
        if self._busy() or clip is None:
            return
        if action == "release":
            if block == self.selected:
                self._choose("")
            return
        logo = block == clip_logo_vm.BLOCK
        known = bool(clip.logo) if logo else any(t.id == block and not t.blank for t in clip.texts)
        if not known:
            return
        if block != self.selected:
            self._choose(block)
        clip = self._made()  # choosing may have dropped an empty text
        if action != "move" or clip is None:
            return
        if logo:
            if self._take(vm.set_logo(clip, clip_logo_vm.moved(clip.logo, x, y))):
                self.notice = ""
        else:
            self._change_text(
                block, lambda uses, uid: clip_texts_vm.set_position(uses, uid, x, y), ""
            )

    @rx.event(background=True)
    async def retry_logos(self) -> rx.event.EventType | None:
        """«Reintentar»: the brand's logos read again; the video is not touched."""
        async with self:
            mark, clip, tenant_id = self._generation, self._made(), await self._tenant()
        if clip is None or tenant_id is None:
            return None
        logos = await read_brand_logos(tenant_id, clip.brief.brand_id)
        async with self:
            if self._generation != mark:
                return None
            if logos is None:  # the panel says the same: the toast answers the tap
                return rx.toast.warning(clip_logo_vm.STILL_UNREAD)
            self._brand_logos, self.logo_unread = logos, False
            self._paths = with_logo_views(self._paths, logos)
            self._draw()
        # none to choose: the panel is already up, so its «is there an SVG one?» is asked here
        return None if logos else self.__class__.check_logo

    @rx.event(background=True)
    async def check_logo(self) -> None:
        """The panel opened with no logo to choose: is there one the video cannot use?"""
        async with self:
            mark, clip, tenant_id = self._generation, self._made(), await self._tenant()
        if clip is None or tenant_id is None:
            return
        try:
            found = await asyncio.to_thread(only_svg_logos, tenant_id, clip.brief.brand_id)
        except Exception as exc:  # noqa: BLE001 — the panel then says there is none yet
            logger.warning("made clip logos not read: %s", type(exc).__name__)
            return
        async with self:
            if self._generation == mark:
                self.logo_svg_only = found
