"""What the customer received, as the owner's chat shows it (founder's report 2026-11-30,
pilot Bianki: «después de enviar un sticker o una imagen, y en las opciones del menú, el
chat no muestra la vista previa»). Pure: no Reflex, no I/O.

A business message on WhatsApp is a `messages` row joined to the `whatsapp_outbox` row
that produced it (`messages.external_message_id = whatsapp_outbox.wamid`): the row's
`/messages` body (`payload`) says what went out, and its `attachment` (0123) where the
file it carried lives in R2. Outbound `messages` rows have no media columns of their own,
so everything here comes from those two jsonb values (`MessageRecord.outbound_payload` /
`outbound_attachment`).

- **sticker** — `{"type": "sticker", "sticker": {"id": …}}`, attachment kind
  `seasonal_media` (`object_key` = the library's `seasonal/{tenant}/{brand}/…webp`,
  `brand_id`). Drawn bare, as WhatsApp does; animated when the file is.
- **image** — `{"type": "image", "image": {"id" | "link", "caption"}}`, attachment kind
  `photo` / `product` / `piece` / `payment_method` with `object_key` (the chat's temporary
  copy, `t/{tenant}/whatsapp/outbound/…`, purged after use when the bucket allows it) and
  `source_key` (the stored file it came from). Older rows have a `link` and no attachment.
- **video** — the same, with `{"type": "video", "video": …}` (a seasonal video or a piece).
- **interactive** — `button` (`action.buttons[].reply.title`) or `list` (`action.button`,
  `action.sections[].title`, `rows[].title/description`), with `body.text` and an optional
  text `header` / `footer`; `cta_url` (`action.parameters.display_text`) too.

This module decides WHICH keys may show the file (`MediaRef.candidates`, the sent copy
first, then its source); the provider checks which one still exists and mints the
tenant-bound viewing path (`chat_sent_media.resolve`). A file that is gone shows the
placeholder line, never a broken picture.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

# ======================================================================================
# Words (qualify-copy-es)
# ======================================================================================

PREVIEW_STICKER: Final = "sticker"
PREVIEW_IMAGE: Final = "image"
PREVIEW_VIDEO: Final = "video"
PREVIEW_OPTIONS: Final = "options"

#: The file the customer received is no longer kept: say what was sent, and that it cannot
#: be seen here (nothing for the owner to fix).
MISSING_LINES: Final[dict[str, str]] = {
    PREVIEW_STICKER: "Sticker enviado. Ya no hay una copia para verlo aquí.",
    PREVIEW_IMAGE: "Foto enviada. Ya no hay una copia para verla aquí.",
    PREVIEW_VIDEO: "Video enviado. Ya no hay una copia para verlo aquí.",
}
#: The check of the file failed (R2 or Redis down): the next refresh tries again.
PREVIEW_UNAVAILABLE: Final = "No se pudo cargar la vista previa. Se intentará de nuevo."
#: Above the buttons / list of a menu message: they are what the customer saw, not
#: controls for the owner.
OPTIONS_HINT: Final = "Opciones que vio tu cliente"
#: The accessible name of a sent picture.
SENT_IMAGE_ALT: Final = "Foto que enviaste"
SENT_STICKER_ALT: Final = "Sticker que enviaste"
SENT_VIDEO_LABEL: Final = "Video que enviaste"

OPTION_BUTTON: Final = "button"
OPTION_SECTION: Final = "section"
OPTION_ROW: Final = "row"
OPTION_LINK: Final = "link"

#: `issue_view_path`'s content type when the attachment does not carry a usable one.
_DEFAULT_TYPES: Final[dict[str, str]] = {
    PREVIEW_IMAGE: "image/jpeg",
    PREVIEW_STICKER: "image/webp",
    PREVIEW_VIDEO: "video/mp4",
}


@dataclass(frozen=True)
class OptionVM:
    """One line of a menu message, flattened so the view needs a single `foreach`: a reply
    button, a list section's title, a list row (title + description), or a link button."""

    kind: str
    title: str
    description: str = ""


@dataclass(frozen=True)
class MediaRef:
    """Where the file of a sent sticker / photo / video may still be, in order: the exact
    copy that went out, then the stored file it came from. `brand_id` binds a seasonal key
    to its business (`seasonal_media.issue_seasonal_view_path`)."""

    kind: str
    candidates: tuple[str, ...]
    content_type: str
    brand_id: str = ""


@dataclass(frozen=True)
class SentMedia:
    """What `chat_sent_media.resolve` found for a `MediaRef`: `src` to draw; else `gone`
    (no copy left → the placeholder) or `unavailable` (the check failed → retried on the
    next refresh)."""

    src: str = ""
    gone: bool = False
    unavailable: bool = False


@dataclass(frozen=True)
class SentPreview:
    """What one outbound bubble draws. `kind` is "" when there is nothing to add to the
    plain text bubble (a text, an unknown body)."""

    kind: str = ""
    text: str = ""
    header: str = ""
    footer: str = ""
    list_label: str = ""
    options: list[OptionVM] = field(default_factory=list)
    media: MediaRef | None = None


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _content_type(kind: str, attachment: Mapping[str, Any]) -> str:
    declared = _str(attachment.get("content_type")).lower()
    wanted = "video/" if kind == PREVIEW_VIDEO else "image/"
    return declared if declared.startswith(wanted) else _DEFAULT_TYPES[kind]


def _media_ref(kind: str, attachment: Mapping[str, Any]) -> MediaRef | None:
    keys = [_str(attachment.get("object_key")), _str(attachment.get("source_key"))]
    candidates = tuple(dict.fromkeys(k for k in keys if k))
    if not candidates:
        return None
    return MediaRef(
        kind=kind,
        candidates=candidates,
        content_type=_content_type(kind, attachment),
        brand_id=_str(attachment.get("brand_id")),
    )


def _text_part(part: Any) -> str:
    """A header / footer: only a TEXT one is words (an image header is not drawn)."""
    part = _map(part)
    if part.get("type", "text") != "text":
        return ""
    return _str(part.get("text"))


def _options(interactive: Mapping[str, Any]) -> tuple[str, list[OptionVM]]:
    """(list button label, the lines) of an interactive body."""
    kind = interactive.get("type")
    action = _map(interactive.get("action"))
    if kind == "button":
        buttons = action.get("buttons") or []
        titles = [_str(_map(_map(b).get("reply")).get("title")) for b in buttons]
        return "", [OptionVM(kind=OPTION_BUTTON, title=t) for t in titles if t]
    if kind == "list":
        lines: list[OptionVM] = []
        for section in action.get("sections") or []:
            section = _map(section)
            title = _str(section.get("title"))
            if title:
                lines.append(OptionVM(kind=OPTION_SECTION, title=title))
            for row in section.get("rows") or []:
                row = _map(row)
                row_title = _str(row.get("title"))
                if row_title:
                    lines.append(
                        OptionVM(
                            kind=OPTION_ROW,
                            title=row_title,
                            description=_str(row.get("description")),
                        )
                    )
        return _str(action.get("button")), lines
    if kind == "cta_url":
        label = _str(_map(action.get("parameters")).get("display_text"))
        return "", [OptionVM(kind=OPTION_LINK, title=label)] if label else []
    return "", []


def sent_preview(
    payload: Mapping[str, Any] | None,
    attachment: Mapping[str, Any] | None,
    *,
    fallback_text: str = "",
) -> SentPreview:
    """The preview of one outbound message from its outbox body and attachment.
    `fallback_text` (the stored `messages.text` / `preview_text`) is used only where the
    body itself carries no words."""
    payload = _map(payload)
    attachment = _map(attachment)
    kind = payload.get("type")
    if kind == "sticker":
        media = _media_ref(PREVIEW_STICKER, attachment)
        return SentPreview(kind=PREVIEW_STICKER, media=media)
    if kind in (PREVIEW_IMAGE, PREVIEW_VIDEO):
        body = _map(payload.get(kind))
        return SentPreview(
            kind=str(kind),
            text=_str(body.get("caption")),
            media=_media_ref(str(kind), attachment),
        )
    if kind == "interactive":
        interactive = _map(payload.get("interactive"))
        list_label, options = _options(interactive)
        body_text = _str(_map(interactive.get("body")).get("text"))
        return SentPreview(
            kind=PREVIEW_OPTIONS if options or list_label else "",
            text=body_text or fallback_text,
            header=_text_part(interactive.get("header")),
            footer=_str(_map(interactive.get("footer")).get("text")),
            list_label=list_label,
            options=options,
        )
    return SentPreview()


def missing_line(kind: str) -> str:
    """The placeholder of a sent file that is no longer kept ("" for other kinds)."""
    return MISSING_LINES.get(kind, "")


__all__ = [
    "MISSING_LINES",
    "OPTIONS_HINT",
    "OPTION_BUTTON",
    "OPTION_LINK",
    "OPTION_ROW",
    "OPTION_SECTION",
    "PREVIEW_IMAGE",
    "PREVIEW_OPTIONS",
    "PREVIEW_STICKER",
    "PREVIEW_UNAVAILABLE",
    "PREVIEW_VIDEO",
    "SENT_IMAGE_ALT",
    "SENT_STICKER_ALT",
    "SENT_VIDEO_LABEL",
    "MediaRef",
    "OptionVM",
    "SentMedia",
    "SentPreview",
    "missing_line",
    "sent_preview",
]
