"""m-25026640 (ED-08b): the panel a Clip's AI part opens to be made again — its description,
its photos (with new ones uploaded) or «¿Cómo la hacemos?» — shared by the list of a waiting
Clip (`clip_parts_wait_state`) and of a made one (`clip_made_edit_state`).

A mixin: each state has `draft_id` and `_tenant()`. One panel kind at a time (`panel_kind`),
so one tap is one server action. Opening reads, never writes; an uploaded photo only lands in
the business's own storage and reaches no vendor unless it is chosen and the part is made.
"""

from __future__ import annotations

import json
import logging
from typing import Any, ClassVar
from uuid import UUID, uuid4

import reflex as rx
from qualify_creative.schemas import CLIP_MAX_IMAGES

from . import clip_parts_wait_vm as vm
from . import photo_upload_vm
from .creative_provider import ClipPartFields, clip_part_photo_url
from .part_review_vm import PHOTO_ARIA, photos_to_send
from .upload_images import (
    PhotoBusy,
    PhotoTooBig,
    PhotoUnreadable,
    is_photo_name,
    normalize_photo_when_free,
)
from .upload_names import safe_upload_name
from .upload_store import UploadNotKept, refusal_text, save_upload_bytes

logger = logging.getLogger(__name__)


async def store_part_photos(
    tenant_id: UUID, files: list[rx.UploadFile], room: int
) -> tuple[list[tuple[str, str]], str]:
    """Store the first `room` photos as «Subir» does (checked, converted, downscaled)
    under the business's folder: `([(key, name)], "")`, or `([], why)` — all or nothing.
    Every file of the choice is checked again here: a browser can be bypassed."""
    from .creative_state import _photo_size_problem  # noqa: PLC0415 — the same size check

    def bad(why: str) -> tuple[list[tuple[str, str]], str]:
        return [], f"{why} {vm.NONE_ADDED}" if len(files) > 1 else why

    names = [safe_upload_name(upload.name or "imagen") for upload in files]
    for upload, name in zip(files, names, strict=True):
        if not is_photo_name(name):
            return bad(f"«{name}» {photo_upload_vm.WRONG_TYPE_TEXT}")
        problem = _photo_size_problem(upload, name)
        if problem:
            return bad(problem)
    saved: list[tuple[str, str]] = []
    for upload, name in zip(files[:room], names, strict=False):
        try:
            upload.file.seek(0)
            photo = await normalize_photo_when_free(upload.file, name)
            name = photo.name
            saved.append((await save_upload_bytes(tenant_id, photo.data, name), name))
        except PhotoUnreadable:
            return bad(photo_upload_vm.UNREADABLE_TEXT.format(name=name))
        except PhotoTooBig:
            return bad(photo_upload_vm.TOO_BIG_PIXELS_TEXT)
        except PhotoBusy:
            return [], photo_upload_vm.BUSY_TEXT
        except UploadNotKept as exc:
            return [], refusal_text(exc, name)
        except Exception as exc:  # noqa: BLE001 — the boundary of the upload
            logger.warning("part photo not stored (%s)", type(exc).__name__)
            return [], vm.UPLOAD_FAILED_TEXT
    return saved, ""


def focus_picker_script(pick_id: str) -> str:
    """Once «Subir fotos» is on again (tried each frame, for up to ~2 s): a focus left nowhere
    goes back to it. «Dejar de subir» leaves the screen with the upload."""
    return (
        "(function () { var tries = 0; (function go() {"
        f" var el = document.getElementById({json.dumps(pick_id)});"
        " if (el && !el.disabled) { var at = document.activeElement;"
        " if (!at || at === document.body || at.disabled) el.focus({preventScroll: true}); }"
        " else if (tries++ < 120) { requestAnimationFrame(go); }"
        " })(); })()"
    )


class PartPanelMixin(rx.State, mixin=True):
    #: The id of the screen's upload; the button that picks files is this id plus «-pick».
    UPLOAD_ID: ClassVar[str] = ""
    #: An upload was dropped here and the browser's request is still to be aborted.
    _abort_upload: bool = False
    #: The open panel: its part and which one (`change` / `change_mode`).
    panel_part: str = ""
    panel_kind: str = ""
    description: str = ""
    photos: list[dict[str, str]] = []
    selected: list[str] = []
    modes: list[dict[str, str]] = []
    chosen_mode: str = ""
    #: A photo is on its way up: the final button waits for it.
    uploading: bool = False
    photo_error: str = ""
    #: What the upload's live region says.
    photo_status: str = ""
    #: What the browser refused of the last choice (kept apart from the server's answer).
    rejected_note: str = ""
    _initial: list[str] = []
    _all_keys: list[str] = []
    _initial_description: str = ""
    #: New each time a panel closes: a photo of an earlier one never lands on this one. Never
    #: a counter: a logout's `reset()` would rewind it and hand out an old value again.
    _panel_seq: str = ""
    _upload_for: str = ""

    def _drop_upload(self) -> None:
        """Leave out the upload on its way, if any: `_abort` then stops the browser's."""
        if self.uploading:
            self._abort_upload = True
            self._upload_for = ""
            self._end_upload()

    def _abort(self) -> rx.event.EventSpec | None:
        """What a handler sends the browser after dropping an upload (once). Without it the
        request goes on, and the next one under the same id is discarded as a second one."""
        if not self._abort_upload:
            return None
        self._abort_upload = False
        return rx.cancel_upload(self.UPLOAD_ID)

    def _with_abort(self, then: rx.event.EventSpec) -> Any:
        abort = self._abort()
        return then if abort is None else [abort, then]

    def _focus_picker(self) -> rx.event.EventSpec:
        return rx.call_script(focus_picker_script(self.UPLOAD_ID + "-pick"))

    def _close_panel(self) -> None:
        self._drop_upload()
        self._panel_seq = str(uuid4())
        self.panel_part = ""
        self.panel_kind = ""
        self.description = ""
        self.photos = []
        self.selected = []
        self.modes = []
        self.chosen_mode = ""
        self.uploading = False
        self.photo_error = ""
        self.photo_status = ""
        self.rejected_note = ""
        self._upload_for = ""
        self._initial = []
        self._all_keys = []
        self._initial_description = ""

    def _fill_panel(self, part_id: str, kind: str, fields: ClipPartFields) -> None:
        self.panel_part = part_id
        self.panel_kind = kind
        self.description = self._initial_description = fields.description
        self.photos = [
            {"key": key, "url": url, "label": PHOTO_ARIA.format(i=i)}
            for i, (key, url) in enumerate(fields.photos, start=1)
        ]
        self.selected = list(fields.chosen)
        self._initial = list(fields.chosen)
        self._all_keys = list(fields.all_keys)
        self.modes = [dict(m) for m in fields.modes]

    def _photo_room(self) -> int:
        """How many more photos the part takes (those that are not of the product stay)."""
        others = [k for k in self._all_keys if k not in self._initial]
        return CLIP_MAX_IMAGES - len(others) - len(self.selected)

    def _panel_changes(self) -> dict[str, Any]:
        """What the «description and photos» panel changes: both None when nothing does."""
        photos = photos_to_send(self.selected, self._initial, self._all_keys)
        described = self.description != self._initial_description
        return {
            "description": self.description if described else None,
            "photo_keys": photos,
        }

    def _panel_edited(self) -> None:
        """He wrote or chose a photo: a screen drops the words of an earlier refusal."""

    @rx.event
    def set_description(self, value: str) -> None:
        self.description = value
        self._panel_edited()

    @rx.event
    def toggle_photo(self, key: str) -> None:
        if all(photo["key"] != key for photo in self.photos):
            return
        self.photo_error = ""
        self._panel_edited()
        if key in self.selected:
            self.selected = [k for k in self.selected if k != key]
        elif self._photo_room() <= 0:
            self.photo_error = vm.NO_ROOM_TEXT
        else:
            self.selected = [*self.selected, key]

    @rx.event
    def choose_mode(self, mode: str) -> None:
        """Only a way that is not the part's own and has no reason against it."""
        option = next((m for m in self.modes if m["mode"] == mode), None)
        if option is not None and not option["chosen"] and not option["reason"]:
            self.chosen_mode = mode

    def _upload_id(self, picked: list[dict[str, Any]]) -> str:
        """One upload: this panel and the files picked (`picked_files()`)."""
        files = [[str(f.get("name", "")), f.get("size")] for f in picked or []]
        return json.dumps([self._panel_seq, files])

    @rx.event
    def begin_upload(self, picked: list[dict[str, Any]]) -> None:
        """Files were picked (`picked`: the ones the browser accepted): remember which
        upload is the current one. None accepted: nothing goes up. While one is going up
        another choice is left out (the screen turns the picker off a moment later): the
        browser discards it, so the current one must stay."""
        if not self.panel_part or self.uploading:
            return
        self.photo_error = ""
        self.rejected_note = ""
        self._upload_for = self._upload_id(picked) if picked else ""
        self.uploading = bool(picked)
        self.photo_status = vm.UPLOADING_TEXT if picked else ""

    @rx.event
    def reject_photos(self, rejected: list[dict[str, Any]]) -> None:
        """What the browser refused (another type, too heavy). Never touches the upload of
        the accepted ones."""
        self.rejected_note = photo_upload_vm.rejection_text(rejected)

    @rx.event
    def stop_upload(self) -> rx.event.EventSpec:
        """«Dejar de subir» (the browser aborts the request beside this): what arrives of
        it anyway is left out. What he wrote stays."""
        self._upload_for = ""
        self._end_upload()
        return self._focus_picker()

    def _end_upload(self, status: str = "") -> None:
        self.uploading = False
        self.photo_status = status

    @rx.event
    async def upload_photos(
        self, files: list[rx.UploadFile], picked: list[dict[str, Any]]
    ) -> rx.event.EventSpec | None:
        """Keep the picked photos and choose them. Nothing is made or charged. Only the
        current upload is taken: one replaced or stopped that arrives late says nothing."""
        if not self.panel_part or self._upload_for != self._upload_id(picked):
            return
        self._upload_for = ""  # taken once: the same files picked twice share the identity
        seq, piece = self._panel_seq, self.draft_id
        room = self._photo_room()
        if not files or room <= 0:
            self._end_upload()
            if files:
                self.photo_error = vm.NO_ROOM_TEXT
            return self._focus_picker()
        tenant_id = await self._tenant()
        if tenant_id is None:
            self._end_upload()
            self.photo_error = vm.UPLOAD_FAILED_TEXT
            return self._focus_picker()
        saved, error = await store_part_photos(tenant_id, files, room)
        urls = [clip_part_photo_url(tenant_id, key) for key, _ in saved]
        if self._panel_seq != seq or self.draft_id != piece:
            return  # another panel or piece is on screen now
        self._end_upload(vm.PHOTO_ADDED if saved else "")
        first = len(self.photos) + 1
        self.photos = [
            *self.photos,
            *(
                {"key": key, "url": url, "label": PHOTO_ARIA.format(i=i)}
                for i, ((key, _), url) in enumerate(zip(saved, urls, strict=True), start=first)
            ),
        ]
        self.selected = [*self.selected, *(key for key, _ in saved)]
        left_out = len(files) > room and not error
        self.photo_error = error or (
            vm.SOME_DID_NOT_FIT_TEXT.format(k=len(saved), n=len(files)) if left_out else ""
        )
        return self._focus_picker()
