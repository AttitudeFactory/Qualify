"""The WhatsApp Cloud API client seam (WA-06, QUA-206).

Same mould as `publishing/client.py` and `replies/client.py`: a `Protocol` the services
above depend on, one real HTTP implementation over an already-authenticated client, one
`_parse_*` function per endpoint marked with its evidence status, and an error type that
never carries a token, a response body or a user's text.

## Endpoints, as `docs/backlog-modulo-whatsapp.md` §2 WA-06 lists them

- `send_text`, `send_interactive_buttons`, `send_interactive_list`, `send_media`,
  `send_template` → `POST /{PHONE_NUMBER_ID}/messages`
- `mark_read` (+ typing indicator) → `POST /{PHONE_NUMBER_ID}/messages` (`status: read`)
- `upload_media` → `POST /{PHONE_NUMBER_ID}/media` (multipart)
- `media_url` → `GET /{MEDIA_ID}?phone_number_id=…`
- `download_media` → `GET <url>` (lookaside host, bearer header required)
- `get_phone_number` → `GET /{PHONE_NUMBER_ID}?fields=…`
- `get_business_profile`, `update_business_profile` →
  `GET/POST /{PHONE_NUMBER_ID}/whatsapp_business_profile`
- `upload_profile_picture` → `POST /{APP_ID}/uploads` then `POST /upload:<SESSION>`
  (Resumable Upload API, `Authorization: OAuth` on the second call) → the `h` handle
- `get_conversational_automation` → `GET /{PHONE_NUMBER_ID}?fields=conversational_automation`
- `set_conversational_automation` → `POST /{PHONE_NUMBER_ID}/conversational_automation`
- `create_qr_code`, `list_qr_codes`, `delete_qr_code` →
  `POST/GET/DELETE /{PHONE_NUMBER_ID}/message_qrdls[/{code}]` (list asks
  `fields=…,qr_image_url.format(PNG)` so every listed code carries its image)
- `list_templates`, `create_template`, `delete_template` (WA-18) →
  `GET/POST/DELETE /{WABA_ID}/message_templates` — the WABA-level calls. The client
  checks the `waba_id` argument against the one it was built with (when it was), so a
  caller cannot reach another WABA by passing the wrong id.
- `get_waba_analytics` → `GET /{WABA_ID}?fields=analytics.start().end().granularity()…`
  and `get_pricing_analytics` → `GET /{WABA_ID}?fields=currency,pricing_analytics.…`
  (WA-21; the only WABA-level calls here, so they take `waba_id` explicitly)
- `create_flow` → `POST /{WABA_ID}/flows`; `upload_flow_json` → `POST /{FLOW_ID}/assets`
  (multipart); `publish_flow` → `POST /{FLOW_ID}/publish`; `deprecate_flow` →
  `POST /{FLOW_ID}/deprecate` (m-25362554, WhatsApp Flows without an endpoint). Sending a
  Flow needs no method: `build_flow_body` builds the `interactive` body and the outbox
  posts it through `send_payload`. `create_flow` shares the `waba_id` guard of the
  templates.
- `set_business_public_key`, `get_business_public_key` →
  `POST/GET /{PHONE_NUMBER_ID}/whatsapp_business_encryption` (m-25379652, Flows with an
  endpoint)

## Evidence status

Every request/response shape below is **doc-derived** (`[DOC]`), read on 2026-10-14 from
the pages cited on each `_parse_*` docstring. Nothing in this module has been exercised
against the test number yet — the smoke CLI (`qualify_api.whatsapp.smoke`) is the step
that promotes a parser to `[V]`, the same ritual `wa_shapes.FIELD_POLICIES` records for
the webhook half. When a live response disagrees with a parser, the parser is the one
place that moves.

## Limits are validated HERE, before a request costs anything

Meta rejects an over-long button title with an HTTP 400 after the round trip. Every
limit the docs publish (≤3 buttons, title ≤20, ≤10 rows, ice breakers ≤4/≤80 with no
emoji, commands ≤30 …) is checked in Python first and raised as `ValueError` with a
message that names the offending field — a validation failure is a programming error in
the caller, not a platform error, so it is deliberately NOT a `WhatsAppApiError`.

## What this module deliberately does NOT do

- **No token.** It receives an `AuthenticatedClient` from `CredentialResolver.client_for(
  connection_id, scheme="Bearer")` and never sees the credential (plan §6 rule: no
  WhatsApp module sees the system-user token).
- **No persistence, no window policy, no retries.** `whatsapp/outbox.py` (WA-08) owns
  retries/backoff and the 24-hour window; this module is a typed request builder plus a
  response parser, nothing more.
- **No degrade side effect.** A 401 / code 190 is reported through
  `WhatsAppApiError.is_auth_error`; the caller decides to invoke
  `connections.composition.degrade_connection_on_auth_error`, same posture as
  `publishing/service.py`.
- **No text in logs.** The exception's `str()` names the endpoint and numeric codes
  only; message bodies, captions and contact names never ride on it.
"""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal, Protocol

import httpx
from qualify_shared.social.wa_shapes import is_business_user_id

from qualify_api.connections.resolver import AuthenticatedClient

MESSAGING_PRODUCT: Final = "whatsapp"

# --- Meta-published limits, pinned with their source. ---------------------------------
# Interactive reply buttons (messages/interactive-reply-buttons-messages, 2026-10-14).
MAX_BUTTONS: Final = 3
MAX_BUTTON_TITLE_CHARS: Final = 20
MAX_BUTTON_ID_CHARS: Final = 256
MAX_BUTTONS_BODY_CHARS: Final = 1024
# Interactive list (messages/interactive-list-messages, 2026-10-14).
MAX_LIST_SECTIONS: Final = 10
MAX_LIST_ROWS_TOTAL: Final = 10
MAX_LIST_ROW_TITLE_CHARS: Final = 24
MAX_LIST_ROW_DESCRIPTION_CHARS: Final = 72
MAX_LIST_ROW_ID_CHARS: Final = 200
MAX_LIST_SECTION_TITLE_CHARS: Final = 24
MAX_LIST_BUTTON_LABEL_CHARS: Final = 20
MAX_LIST_BODY_CHARS: Final = 4096
# Shared by both interactive types.
MAX_INTERACTIVE_FOOTER_CHARS: Final = 60
MAX_INTERACTIVE_HEADER_CHARS: Final = 60
# Text messages: the public reference does not print a number on the page read on
# 2026-10-14; 4096 is the long-standing Cloud API limit and matches the list body cap.
MAX_TEXT_BODY_CHARS: Final = 4096
# Media captions (messages/image|video|document-messages, 2026-10-14).
MAX_MEDIA_CAPTION_CHARS: Final = 1024
# Conversational components (business-phone-numbers/conversational-components, 2026-10-14).
MAX_ICE_BREAKERS: Final = 4
MAX_ICE_BREAKER_CHARS: Final = 80
MAX_COMMANDS: Final = 30
MAX_COMMAND_NAME_CHARS: Final = 32
MAX_COMMAND_HINT_CHARS: Final = 256
# Business profile (cloud-api/reference/business-profiles, 2026-10-14).
MAX_PROFILE_ABOUT_CHARS: Final = 139
MAX_PROFILE_ADDRESS_CHARS: Final = 256
MAX_PROFILE_DESCRIPTION_CHARS: Final = 512
MAX_PROFILE_EMAIL_CHARS: Final = 128
MAX_PROFILE_WEBSITES: Final = 2
MAX_PROFILE_WEBSITE_CHARS: Final = 256
# QR codes (business-management-api/qr-codes, 2026-10-14).
MAX_QR_PREFILLED_MESSAGE_CHARS: Final = 140
# `qr_image_url` is not returned by a plain list: the field must be requested WITH its
# format (graph-api/reference/whats-app-business-message-qrdl, read 2026-10-14: "When
# requested, must designate the image format you want returned", example
# `?fields=qr_image_url.format(SVG)`). Naming one field drops the defaults, so the other
# three are named too.
QR_LIST_FIELDS: Final = "code,prefilled_message,deep_link_url,qr_image_url.format(PNG)"
# Resumable Upload API (graph-api/guides/upload, read 2026-10-14): the file types it
# accepts. A business profile picture is an image, so only the two image types are
# admitted by `upload_profile_picture`.
PROFILE_PICTURE_TYPES: Final = ("image/jpeg", "image/png")

# Templates (templates/overview, read 2026-10-14): lowercase alphanumerics and
# underscores, ≤512 characters; the same name may exist once per language.
MAX_TEMPLATE_NAME_CHARS: Final = 512
# m-25362558: a template's FLOW button (templates/flows page: `text` max 25 characters).
MAX_FLOW_BUTTON_TEXT_CHARS: Final = 25
FLOW_ACTION_NAVIGATE: Final = "navigate"
TEMPLATE_CATEGORIES: Final = ("marketing", "utility", "authentication")
# Fields requested on list. `quality_score`/`rejected_reason` are WhatsAppMessageTemplate
# node fields not shown in the overview's examples — parsed defensively (see the parser).
TEMPLATE_LIST_FIELDS: Final = (
    "id",
    "name",
    "language",
    "status",
    "category",
    "components",
    "quality_score",
    "rejected_reason",
)
TEMPLATE_LIST_PAGE_SIZE: Final = 100
MAX_TEMPLATE_LIST_PAGES: Final = 70  # 6,000 templates (the verified-WABA cap) / 100 + slack
_TEMPLATE_NAME_CHARS: Final = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")

# WhatsApp Flows (guides/flowsapi + guides/sendingaflow, read 2026-12-19).
FLOW_CATEGORIES: Final = (
    "SIGN_UP",
    "SIGN_IN",
    "APPOINTMENT_BOOKING",
    "LEAD_GENERATION",
    "CONTACT_US",
    "CUSTOMER_SUPPORT",
    "SURVEY",
    "OTHER",
)
FLOW_MESSAGE_VERSION: Final = "3"
MAX_FLOW_LIST_PAGES: Final = 50
# Meta advises at most 30 characters and no emoji for the button; we enforce both.
MAX_FLOW_CTA_CHARS: Final = 30
# `POST /{FLOW_ID}/assets`: the JSON file is application/json, 10 MB at most.
MAX_FLOW_JSON_BYTES: Final = 10 * 1024 * 1024

MediaKind = Literal["image", "video", "document", "audio"]
QrImageFormat = Literal["PNG", "SVG"]
# `mode` of a Flow message: a DRAFT Flow is only sendable with "draft" (to test it).
FlowMode = Literal["draft", "published"]

# WABA analytics (whatsapp/analytics, read 2026-10-14). The page spells the SAME
# granularity two ways: `analytics` takes `DAY`/`MONTH` (and `HALF_HOUR`), while
# `pricing_analytics` (and `conversation_analytics`) take `DAILY`/`MONTHLY`. Callers say
# `DAY`/`MONTH`; the pricing builder translates.
AnalyticsGranularity = Literal["DAY", "MONTH"]
PRICING_GRANULARITY: Final[dict[str, str]] = {"DAY": "DAILY", "MONTH": "MONTHLY"}
# Breakdown asked of `pricing_analytics`: by category (marketing/utility/…) and by type
# (REGULAR = billed, FREE_CUSTOMER_SERVICE / FREE_ENTRY_POINT = free).
PRICING_DIMENSIONS: Final = ("PRICING_CATEGORY", "PRICING_TYPE")

PHONE_NUMBER_FIELDS: Final = (
    "verified_name",
    "display_phone_number",
    "quality_rating",
    "messaging_limit_tier",
    "name_status",
    "status",
    "code_verification_status",
)
BUSINESS_PROFILE_FIELDS: Final = (
    "about",
    "address",
    "description",
    "email",
    "profile_picture_url",
    "websites",
    "vertical",
)


# ======================================================================================
# Errors
# ======================================================================================


class WhatsAppApiError(Exception):
    """A Cloud API call failed. Never carries the token, the response body or any text a
    user wrote — same discipline as `PublishError`/`CommentReplyError`.

    `status` is the HTTP status (`None` for a transport failure that never got a
    response); `code`/`subcode` are Meta's numeric `error.code`/`error.error_subcode`;
    `error_data_details` is Meta's own `error.error_data.details` string — Meta-authored
    diagnostic prose (e.g. the 24-hour-window refusal), NOT the message we tried to
    send. It is kept because it is the one field that tells a window refusal (131047)
    apart from a parameter error, and truncated so an unexpectedly chatty value cannot
    turn into a body dump.

    `is_transport` marks the ambiguous case `replies/client.py` names `is_ambiguous`: a
    timeout does not prove the message was not sent.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: int | None = None,
        subcode: int | None = None,
        error_data_details: str | None = None,
        is_transport: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode
        self.error_data_details = error_data_details
        self.is_transport = is_transport
        #: Meta's own `message` / `error_user_msg`, for the operator's CLI only: never part
        #: of `str(exc)`, so it reaches no log or screen on its own.
        self.meta_text: str | None = None

    @property
    def is_auth_error(self) -> bool:
        """HTTP 401 **or** code 190 — the same "or" `PublishError.http_status` exists to
        express (QUA-90): Meta's token rejection is not guaranteed to ride a 401."""
        return self.status == 401 or self.code == 190


class ProfilePictureUploadNotConfigured(RuntimeError):
    """`upload_profile_picture` was called on a client built without `app_id` and the
    `OAuth`-scheme `upload_client` (see `HttpWhatsAppClient`). A wiring error, not a
    platform error — deliberately not a `WhatsAppApiError`."""


# ======================================================================================
# Shapes
# ======================================================================================


@dataclass(frozen=True)
class ButtonSpec:
    """One reply button. `id` is what comes back as `interactive.button_reply.id` in the
    webhook (`wa_shapes.WAInteractiveReply.id`) — the menu edge WA-14 follows."""

    id: str
    title: str


@dataclass(frozen=True)
class ListRow:
    id: str
    title: str
    description: str | None = None


@dataclass(frozen=True)
class ListSection:
    rows: Sequence[ListRow]
    title: str | None = None


@dataclass(frozen=True)
class MediaInfo:
    """`GET /{MEDIA_ID}` — the `url` expires after 5 minutes (reference/media)."""

    id: str
    url: str
    mime_type: str | None
    sha256: str | None
    file_size: int | None


@dataclass(frozen=True)
class PhoneNumberInfo:
    """`GET /{PHONE_NUMBER_ID}?fields=…`. Every field but `id` is optional on the wire
    (Meta omits fields it has no value for), so every field but `id` is nullable here."""

    id: str
    verified_name: str | None
    display_phone_number: str | None
    quality_rating: str | None
    messaging_limit_tier: str | None
    name_status: str | None
    status: str | None
    code_verification_status: str | None


@dataclass(frozen=True)
class BusinessProfile:
    about: str | None
    address: str | None
    description: str | None
    email: str | None
    profile_picture_url: str | None
    websites: tuple[str, ...]
    vertical: str | None


@dataclass(frozen=True)
class BusinessProfileUpdate:
    """Only the fields set (non-`None`) are sent; Meta leaves the others untouched.
    `profile_picture_handle` is the `h` handle `upload_profile_picture` returns (the
    Resumable Upload API) — NOT a `upload_media` id, which Meta does not accept here."""

    about: str | None = None
    address: str | None = None
    description: str | None = None
    email: str | None = None
    vertical: str | None = None
    websites: Sequence[str] | None = None
    profile_picture_handle: str | None = None


@dataclass(frozen=True)
class Command:
    """A `/command` the user can pick from the composer. `name` without the slash."""

    name: str
    hint: str


@dataclass(frozen=True)
class ConversationalAutomation:
    ice_breakers: list[str] = field(default_factory=list)
    commands: list[Command] = field(default_factory=list)
    enable_welcome_message: bool = False


@dataclass(frozen=True)
class QrCode:
    """`qr_image_url` comes back on create (`generate_qr_image`) and on list because
    `list_qr_codes` asks for `qr_image_url.format(PNG)` (`QR_LIST_FIELDS`); `None` only
    when Meta omits it."""

    code: str
    prefilled_message: str
    deep_link_url: str
    qr_image_url: str | None = None


@dataclass(frozen=True)
class TemplateCreateResult:
    """[DOC] `POST /{WABA_ID}/message_templates` → `{id, status, category}` (Graph API
    reference, sample `{"id": "…", "status": "PENDING", "category": "MARKETING"}`).
    `status` is Meta's string verbatim; `category` is lowercased (Meta may recategorize
    a template at creation, so the returned one is the one to store)."""

    id: str
    status: str
    category: str


@dataclass(frozen=True)
class FlowCreateResult:
    """[DOC] `POST /{WABA_ID}/flows` → `{id, success, validation_errors[]}`. `id` is Meta's
    Flow id; `validation_errors` are Meta's own items verbatim (dicts)."""

    id: str
    validation_errors: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class FlowInfo:
    """One Flow as `GET /{WABA_ID}/flows` lists it; `status` is verbatim."""

    id: str
    name: str
    status: str


@dataclass(frozen=True)
class BusinessPublicKey:
    """The key that encrypts a number's Flow data, as Meta holds it (m-25379652).
    `signature_status` is Meta's string verbatim (`VALID`, `MISMATCH`)."""

    public_key_pem: str | None
    signature_status: str | None


@dataclass(frozen=True)
class TemplateInfo:
    """One template as `GET /{WABA_ID}/message_templates` lists it. `category` is
    lowercased; `quality` is the score string (`GREEN`/`YELLOW`/`RED`/`UNKNOWN`) or
    `None`; `status` is verbatim."""

    id: str
    name: str
    language: str
    status: str
    category: str
    components: list[dict[str, Any]] = field(default_factory=list)
    quality: str | None = None
    rejected_reason: str | None = None


@dataclass(frozen=True)
class MessagingDataPoint:
    """One bucket of `analytics`: messages SENT and DELIVERED by the WABA's numbers in
    `[start, end)`. Bucket edges are Meta's (aligned to its own day boundary, not UTC
    midnight — the doc's examples start at 02:00/07:00 UTC) and are passed through."""

    start: datetime
    end: datetime
    sent: int
    delivered: int


@dataclass(frozen=True)
class WabaAnalytics:
    granularity: str | None
    phone_numbers: tuple[str, ...]
    data_points: tuple[MessagingDataPoint, ...]


@dataclass(frozen=True)
class PricingDataPoint:
    """One bucket of `pricing_analytics` for one combination of the requested
    dimensions. `cost` is in the WABA's currency and approximate (Meta: "may differ from
    what's shown on invoices"); `None` when Meta did not return it (WABAs billed through a
    Solution Partner get no cost). Dimension fields are `None` when not requested."""

    start: datetime
    end: datetime
    volume: int
    cost: Decimal | None
    pricing_category: str | None = None
    pricing_type: str | None = None
    country: str | None = None
    phone_number: str | None = None
    tier: str | None = None


@dataclass(frozen=True)
class PricingAnalytics:
    """`currency` is the WABA node's own `currency` field, requested alongside — the
    pricing data points carry none."""

    currency: str | None
    data_points: tuple[PricingDataPoint, ...]


# ======================================================================================
# Protocol
# ======================================================================================


class WhatsAppClient(Protocol):
    """Every `send_*` returns the `wamid` Meta assigned (the same string that later
    arrives as `statuses[].id` in the webhook). Every method raises `WhatsAppApiError`
    for a platform/transport failure and `ValueError` for a request that would violate a
    published limit."""

    async def send_text(self, to: str, body: str, preview_url: bool = False) -> str: ...

    async def send_interactive_buttons(
        self,
        to: str,
        body: str,
        buttons: Sequence[ButtonSpec],
        header: str | None = None,
        footer: str | None = None,
    ) -> str: ...

    async def send_interactive_list(
        self,
        to: str,
        body: str,
        button_label: str,
        sections: Sequence[ListSection],
        header: str | None = None,
        footer: str | None = None,
    ) -> str: ...

    async def send_media(
        self,
        to: str,
        kind: MediaKind,
        *,
        media_id: str | None = None,
        link: str | None = None,
        caption: str | None = None,
        filename: str | None = None,
    ) -> str: ...

    async def send_template(
        self,
        to: str,
        name: str,
        language: str,
        components: list[dict[str, Any]] | None = None,
    ) -> str: ...

    async def send_sticker(self, to: str, media_id: str) -> str:
        """m-24976894: a `sticker` message — an UPLOADED WebP (`upload_media` with
        `image/webp`), no caption."""
        ...

    async def send_location(
        self, to: str, latitude: float, longitude: float, name: str | None, address: str | None
    ) -> str:
        """m-24945889: a `location` message (the map pin «Cómo llegar» sends)."""
        ...

    async def send_payload(self, payload: dict[str, Any]) -> str:
        """WA-08: post an ALREADY-BUILT `/messages` body verbatim (the `whatsapp_outbox.
        payload` column, built by one of the `build_*_body` helpers when it was enqueued)
        and return the `wamid`. No validation here — the limits were checked when the body
        was built, and re-checking a stored body would let a later tightening of a limit
        strand rows that Meta would still accept."""
        ...

    async def mark_read(self, message_id: str, typing: bool = False) -> None: ...

    async def upload_media(self, content: bytes, content_type: str, filename: str) -> str: ...

    async def media_url(self, media_id: str) -> MediaInfo: ...

    async def download_media(self, url: str) -> bytes: ...

    async def get_phone_number(self) -> PhoneNumberInfo: ...

    async def get_business_profile(self) -> BusinessProfile: ...

    async def update_business_profile(self, profile: BusinessProfileUpdate) -> None: ...

    async def upload_profile_picture(self, content: bytes, content_type: str) -> str:
        """Upload a profile picture through the Resumable Upload API and return its `h`
        handle — the value `BusinessProfileUpdate.profile_picture_handle` takes."""
        ...

    async def get_conversational_automation(self) -> ConversationalAutomation: ...

    async def set_conversational_automation(self, automation: ConversationalAutomation) -> None: ...

    async def create_qr_code(
        self, prefilled_message: str, image_format: QrImageFormat = "PNG"
    ) -> QrCode: ...

    async def list_qr_codes(self) -> list[QrCode]: ...

    async def delete_qr_code(self, code: str) -> None: ...

    # -- WABA-level: message templates (WA-18) --

    async def list_templates(self, waba_id: str, strict: bool = False) -> list[TemplateInfo]: ...

    async def create_template(
        self,
        waba_id: str,
        name: str,
        language: str,
        category: str,
        components: list[dict[str, Any]],
    ) -> TemplateCreateResult: ...

    async def delete_template(self, waba_id: str, name: str) -> None: ...

    # -- WhatsApp Flows (m-25362554) --

    async def create_flow(
        self, waba_id: str, name: str, category: str, *, endpoint_uri: str | None = None
    ) -> FlowCreateResult:
        """A new Flow, always DRAFT; `category` is one of `FLOW_CATEGORIES`. `endpoint_uri`:
        where Meta asks for the data of a live form."""
        ...

    async def list_flows(self, waba_id: str) -> list[FlowInfo]:
        """Every Flow of the WABA."""
        ...

    async def get_flow_status(self, flow_id: str) -> str | None:
        """The Flow's status; None only when Meta says it no longer exists."""
        ...

    async def upload_flow_json(
        self, flow_id: str, flow_json: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Upload the Flow JSON of a DRAFT; returns Meta's `validation_errors` (empty when
        the JSON is valid)."""
        ...

    async def publish_flow(self, flow_id: str) -> None:
        """DRAFT → PUBLISHED. Meta refuses (code 139002) while there are validation errors."""
        ...

    async def deprecate_flow(self, flow_id: str) -> None:
        """PUBLISHED → DEPRECATED (Meta refuses another status with code 139003)."""
        ...

    async def set_business_public_key(self, public_key_pem: str) -> None:
        """Upload the number's RSA-2048 public key; Meta signs it. Replaces the previous."""
        ...

    async def get_business_public_key(self) -> BusinessPublicKey: ...

    # -- WABA analytics (WA-21) --

    async def get_waba_analytics(
        self,
        waba_id: str,
        start: datetime,
        end: datetime,
        granularity: AnalyticsGranularity,
        phone_numbers: Sequence[str] | None = None,
    ) -> WabaAnalytics:
        """Messages sent/delivered per bucket (`fields=analytics…`). `phone_numbers` are
        DISPLAY numbers, digits only (Meta filters by them, not by phone_number_id)."""
        ...

    async def get_pricing_analytics(
        self,
        waba_id: str,
        start: datetime,
        end: datetime,
        granularity: AnalyticsGranularity,
        phone_numbers: Sequence[str] | None = None,
    ) -> PricingAnalytics:
        """Delivered volume and approximate cost per pricing category and type
        (`fields=currency,pricing_analytics…`). Same `phone_numbers` rule."""
        ...


# ======================================================================================
# Limit validation (pure, raises ValueError)
# ======================================================================================


def _require_len(value: str, *, name: str, max_chars: int, required: bool = True) -> None:
    if required and not value:
        raise ValueError(f"{name} must not be empty")
    if len(value) > max_chars:
        raise ValueError(f"{name} exceeds {max_chars} characters (got {len(value)})")


def _contains_emoji(text: str) -> bool:
    """Meta's "emojis are not supported" for ice breakers/commands. Conservative: any
    symbol in the Unicode `So` category (where every pictographic emoji lives), a
    variation selector-16 or a ZWJ sequence marker counts. Letters in any script pass."""
    for ch in text:
        if ch in ("️", "‍"):
            return True
        if unicodedata.category(ch) == "So":
            return True
    return False


def _validate_text(body: str) -> None:
    _require_len(body, name="text body", max_chars=MAX_TEXT_BODY_CHARS)


def _validate_header_footer(header: str | None, footer: str | None) -> None:
    if header is not None:
        _require_len(header, name="header", max_chars=MAX_INTERACTIVE_HEADER_CHARS)
    if footer is not None:
        _require_len(footer, name="footer", max_chars=MAX_INTERACTIVE_FOOTER_CHARS)


def _validate_buttons(body: str, buttons: Sequence[ButtonSpec]) -> None:
    _require_len(body, name="buttons body", max_chars=MAX_BUTTONS_BODY_CHARS)
    if not 1 <= len(buttons) <= MAX_BUTTONS:
        raise ValueError(f"interactive buttons need 1..{MAX_BUTTONS} buttons (got {len(buttons)})")
    ids = [b.id for b in buttons]
    titles = [b.title for b in buttons]
    if len(set(ids)) != len(ids):
        raise ValueError("button ids must be unique")
    if len(set(titles)) != len(titles):
        raise ValueError("button titles must be unique")
    for b in buttons:
        _require_len(b.id, name="button id", max_chars=MAX_BUTTON_ID_CHARS)
        _require_len(b.title, name="button title", max_chars=MAX_BUTTON_TITLE_CHARS)


def _validate_list(body: str, button_label: str, sections: Sequence[ListSection]) -> None:
    _require_len(body, name="list body", max_chars=MAX_LIST_BODY_CHARS)
    _require_len(button_label, name="list button label", max_chars=MAX_LIST_BUTTON_LABEL_CHARS)
    if not 1 <= len(sections) <= MAX_LIST_SECTIONS:
        raise ValueError(
            f"interactive list needs 1..{MAX_LIST_SECTIONS} sections (got {len(sections)})"
        )
    total_rows = sum(len(s.rows) for s in sections)
    if not 1 <= total_rows <= MAX_LIST_ROWS_TOTAL:
        raise ValueError(
            f"interactive list needs 1..{MAX_LIST_ROWS_TOTAL} rows in total (got {total_rows})"
        )
    row_ids: list[str] = []
    for section in sections:
        if not section.rows:
            raise ValueError("every list section needs at least one row")
        if section.title is not None:
            _require_len(
                section.title, name="section title", max_chars=MAX_LIST_SECTION_TITLE_CHARS
            )
        elif len(sections) > 1:
            raise ValueError("section title is required when a list has more than one section")
        for row in section.rows:
            _require_len(row.id, name="row id", max_chars=MAX_LIST_ROW_ID_CHARS)
            _require_len(row.title, name="row title", max_chars=MAX_LIST_ROW_TITLE_CHARS)
            if row.description is not None:
                _require_len(
                    row.description,
                    name="row description",
                    max_chars=MAX_LIST_ROW_DESCRIPTION_CHARS,
                    required=False,
                )
            row_ids.append(row.id)
    if len(set(row_ids)) != len(row_ids):
        raise ValueError("row ids must be unique across sections")


def _validate_flow_message(
    body: str,
    *,
    flow_id: str,
    flow_cta: str,
    flow_token: str,
    mode: str,
    header: str | None,
    footer: str | None,
) -> None:
    # Meta documents no body limit for `type: flow`: the stricter interactive one pinned
    # above applies, and the shared header/footer 60.
    _require_len(body, name="flow body", max_chars=MAX_BUTTONS_BODY_CHARS)
    _validate_header_footer(header, footer)
    _require_len(flow_cta, name="flow cta", max_chars=MAX_FLOW_CTA_CHARS)
    if _contains_emoji(flow_cta):
        raise ValueError("flow cta does not support emoji")
    if not flow_id:
        raise ValueError("flow_id must not be empty")
    if not flow_token:
        raise ValueError("flow_token must not be empty")
    if mode not in ("draft", "published"):
        raise ValueError("flow mode must be draft or published")


def _validate_media(
    kind: MediaKind,
    *,
    media_id: str | None,
    link: str | None,
    caption: str | None,
    filename: str | None,
) -> None:
    if kind not in ("image", "video", "document", "audio"):
        raise ValueError(f"unsupported media kind {kind!r}")
    if (media_id is None) == (link is None):
        raise ValueError("exactly one of media_id or link is required")
    if caption is not None:
        if kind == "audio":
            raise ValueError("audio messages do not support a caption")
        _require_len(caption, name="caption", max_chars=MAX_MEDIA_CAPTION_CHARS, required=False)
    if filename is not None and kind != "document":
        raise ValueError("filename is only valid for document messages")


def _validate_automation(automation: ConversationalAutomation) -> None:
    if len(automation.ice_breakers) > MAX_ICE_BREAKERS:
        raise ValueError(
            f"at most {MAX_ICE_BREAKERS} ice breakers (got {len(automation.ice_breakers)})"
        )
    for prompt in automation.ice_breakers:
        _require_len(prompt, name="ice breaker", max_chars=MAX_ICE_BREAKER_CHARS)
        if _contains_emoji(prompt):
            raise ValueError("ice breakers do not support emoji")
    if len(automation.commands) > MAX_COMMANDS:
        raise ValueError(f"at most {MAX_COMMANDS} commands (got {len(automation.commands)})")
    names = [c.name for c in automation.commands]
    if len(set(names)) != len(names):
        raise ValueError("command names must be unique")
    for command in automation.commands:
        _require_len(command.name, name="command name", max_chars=MAX_COMMAND_NAME_CHARS)
        if command.name.startswith("/"):
            raise ValueError("command name must not include the leading slash")
        if " " in command.name:
            raise ValueError("command name must not contain spaces")
        _require_len(command.hint, name="command hint", max_chars=MAX_COMMAND_HINT_CHARS)
        if _contains_emoji(command.name) or _contains_emoji(command.hint):
            raise ValueError("commands do not support emoji")


def _validate_profile_update(profile: BusinessProfileUpdate) -> None:
    if profile.about is not None:
        _require_len(profile.about, name="about", max_chars=MAX_PROFILE_ABOUT_CHARS)
    if profile.address is not None:
        _require_len(
            profile.address, name="address", max_chars=MAX_PROFILE_ADDRESS_CHARS, required=False
        )
    if profile.description is not None:
        _require_len(
            profile.description,
            name="description",
            max_chars=MAX_PROFILE_DESCRIPTION_CHARS,
            required=False,
        )
    if profile.email is not None:
        _require_len(profile.email, name="email", max_chars=MAX_PROFILE_EMAIL_CHARS, required=False)
    if profile.websites is not None:
        if len(profile.websites) > MAX_PROFILE_WEBSITES:
            raise ValueError(f"at most {MAX_PROFILE_WEBSITES} websites")
        for site in profile.websites:
            _require_len(site, name="website", max_chars=MAX_PROFILE_WEBSITE_CHARS)
            if not (site.startswith("http://") or site.startswith("https://")):
                raise ValueError("websites must start with http:// or https://")


# ======================================================================================
# Request builders (pure; tests assert these bodies byte-for-byte)
# ======================================================================================


def _envelope(to: str, type_: str) -> dict[str, Any]:
    return {
        "messaging_product": MESSAGING_PRODUCT,
        "recipient_type": "individual",
        "to": to,
        "type": type_,
    }


#: [DOC] messages/location-messages (read 2026-11-08): `location{latitude, longitude,
#: name?, address?}`. The name/address limits are not documented there; these keep the
#: 0140 columns' own limits.
MAX_LOCATION_NAME_CHARS: Final = 100
MAX_LOCATION_ADDRESS_CHARS: Final = 256


def build_location_body(
    to: str, latitude: float, longitude: float, name: str | None, address: str | None
) -> dict[str, Any]:
    """A `location` message: the pin, with the business's name and address under it."""
    lat, lng = float(latitude), float(longitude)
    if not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise ValueError("latitude must be within ±90 and longitude within ±180")
    if name is not None and len(name) > MAX_LOCATION_NAME_CHARS:
        raise ValueError(f"location name exceeds {MAX_LOCATION_NAME_CHARS} characters")
    if address is not None and len(address) > MAX_LOCATION_ADDRESS_CHARS:
        raise ValueError(f"location address exceeds {MAX_LOCATION_ADDRESS_CHARS} characters")
    location: dict[str, Any] = {"latitude": lat, "longitude": lng}
    if name:
        location["name"] = name
    if address:
        location["address"] = address
    return {**_envelope(to, "location"), "location": location}


def build_text_body(to: str, body: str, preview_url: bool) -> dict[str, Any]:
    """[DOC] messages/send-messages: `text{preview_url, body}`."""
    _validate_text(body)
    return {**_envelope(to, "text"), "text": {"preview_url": preview_url, "body": body}}


def build_buttons_body(
    to: str,
    body: str,
    buttons: Sequence[ButtonSpec],
    header: str | None,
    footer: str | None,
) -> dict[str, Any]:
    """[DOC] messages/interactive-reply-buttons-messages: `interactive{type:'button',
    header?, body{text}, footer?{text}, action{buttons[{type:'reply', reply{id,title}}]}}`.
    Header restricted to `type:'text'` here — media headers are not in WA-06's scope."""
    _validate_buttons(body, buttons)
    _validate_header_footer(header, footer)
    interactive: dict[str, Any] = {
        "type": "button",
        "body": {"text": body},
        "action": {
            "buttons": [{"type": "reply", "reply": {"id": b.id, "title": b.title}} for b in buttons]
        },
    }
    if header is not None:
        interactive["header"] = {"type": "text", "text": header}
    if footer is not None:
        interactive["footer"] = {"text": footer}
    return {**_envelope(to, "interactive"), "interactive": interactive}


def build_list_body(
    to: str,
    body: str,
    button_label: str,
    sections: Sequence[ListSection],
    header: str | None,
    footer: str | None,
) -> dict[str, Any]:
    """[DOC] messages/interactive-list-messages: `interactive{type:'list', header?{type:
    'text', text}, body{text}, footer?{text}, action{button, sections[{title?, rows[{id,
    title, description?}]}]}}`."""
    _validate_list(body, button_label, sections)
    _validate_header_footer(header, footer)
    wire_sections: list[dict[str, Any]] = []
    for section in sections:
        rows: list[dict[str, Any]] = []
        for row in section.rows:
            wire_row: dict[str, Any] = {"id": row.id, "title": row.title}
            if row.description is not None:
                wire_row["description"] = row.description
            rows.append(wire_row)
        wire_section: dict[str, Any] = {"rows": rows}
        if section.title is not None:
            wire_section["title"] = section.title
        wire_sections.append(wire_section)
    interactive: dict[str, Any] = {
        "type": "list",
        "body": {"text": body},
        "action": {"button": button_label, "sections": wire_sections},
    }
    if header is not None:
        interactive["header"] = {"type": "text", "text": header}
    if footer is not None:
        interactive["footer"] = {"text": footer}
    return {**_envelope(to, "interactive"), "interactive": interactive}


def build_flow_body(
    to: str,
    body: str,
    *,
    flow_id: str,
    flow_cta: str,
    flow_token: str,
    mode: FlowMode,
    header: str | None = None,
    footer: str | None = None,
    live: bool = False,
) -> dict[str, Any]:
    """[DOC] guides/sendingaflow (read 2026-12-19): `interactive{type:'flow', header?{type:
    'text', text}, body{text}, footer?{text}, action{name:'flow', parameters{
    flow_message_version:'3', flow_token, flow_id, flow_cta, flow_action:'navigate',
    mode}}}`. `flow_action_payload` is omitted: for `navigate` Meta opens the first entry
    screen. A `live` form is sent with `data_exchange`: opening it asks our endpoint for the
    first screen. `mode:'draft'` sends a DRAFT Flow (only to test it)."""
    _validate_flow_message(
        body,
        flow_id=flow_id,
        flow_cta=flow_cta,
        flow_token=flow_token,
        mode=mode,
        header=header,
        footer=footer,
    )
    interactive: dict[str, Any] = {
        "type": "flow",
        "body": {"text": body},
        "action": {
            "name": "flow",
            "parameters": {
                "flow_message_version": FLOW_MESSAGE_VERSION,
                "flow_token": flow_token,
                "flow_id": flow_id,
                "flow_cta": flow_cta,
                "flow_action": "data_exchange" if live else FLOW_ACTION_NAVIGATE,
                "mode": mode,
            },
        },
    }
    if header is not None:
        interactive["header"] = {"type": "text", "text": header}
    if footer is not None:
        interactive["footer"] = {"text": footer}
    return {**_envelope(to, "interactive"), "interactive": interactive}


def build_media_body(
    to: str,
    kind: MediaKind,
    *,
    media_id: str | None,
    link: str | None,
    caption: str | None,
    filename: str | None,
) -> dict[str, Any]:
    """[DOC] messages/image|video|document|audio-messages: `<kind>{id | link, caption?,
    filename? (document only)}`; audio takes no caption. Meta recommends `id` over
    `link` — both are accepted, exactly one is required."""
    _validate_media(kind, media_id=media_id, link=link, caption=caption, filename=filename)
    media: dict[str, Any] = {}
    if media_id is not None:
        media["id"] = media_id
    if link is not None:
        media["link"] = link
    if caption is not None:
        media["caption"] = caption
    if filename is not None:
        media["filename"] = filename
    return {**_envelope(to, kind), kind: media}


def build_sticker_body(to: str, media_id: str | None) -> dict[str, Any]:
    """[DOC] messages/sticker-messages: `sticker{id | link}` — no caption. Meta's limits
    (reference/media «Supported media types», read 2026-11-08, not yet measured live):
    WebP only, static ≤ 100 KB, animated ≤ 500 KB, 512×512. `media_id=None` builds the
    body the outbox sender completes after its upload."""
    if media_id is not None and not media_id:
        raise ValueError("media_id must not be empty")
    sticker: dict[str, Any] = {} if media_id is None else {"id": media_id}
    return {**_envelope(to, "sticker"), "sticker": sticker}


def build_template_body(
    to: str, name: str, language: str, components: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """[DOC] templates: `template{name, language{code}, components?[]}`. `components` is
    passed through verbatim — template parameter shapes vary per template category and
    are WA-18's concern; this client does not interpret them."""
    if not name:
        raise ValueError("template name must not be empty")
    if not language:
        raise ValueError("template language code must not be empty")
    template: dict[str, Any] = {"name": name, "language": {"code": language}}
    if components:
        template["components"] = components
    return {**_envelope(to, "template"), "template": template}


def build_mark_read_body(message_id: str, typing: bool) -> dict[str, Any]:
    """[DOC] guides/mark-message-as-read + typing-indicators: `{messaging_product,
    status:'read', message_id, typing_indicator?{type:'text'}}`. The indicator is
    dismissed when we reply or after 25 s, whichever comes first."""
    if not message_id:
        raise ValueError("message_id must not be empty")
    payload: dict[str, Any] = {
        "messaging_product": MESSAGING_PRODUCT,
        "status": "read",
        "message_id": message_id,
    }
    if typing:
        payload["typing_indicator"] = {"type": "text"}
    return payload


def build_profile_update_body(profile: BusinessProfileUpdate) -> dict[str, Any]:
    """[DOC] reference/business-profiles POST: `messaging_product` plus only the fields
    being changed."""
    _validate_profile_update(profile)
    payload: dict[str, Any] = {"messaging_product": MESSAGING_PRODUCT}
    for key in ("about", "address", "description", "email", "vertical", "profile_picture_handle"):
        value = getattr(profile, key)
        if value is not None:
            payload[key] = value
    if profile.websites is not None:
        payload["websites"] = list(profile.websites)
    if len(payload) == 1:
        raise ValueError("business profile update carries no field to change")
    return payload


def build_automation_body(automation: ConversationalAutomation) -> dict[str, Any]:
    """[DOC] business-phone-numbers/conversational-components + the reference page:
    `{enable_welcome_message, prompts[], commands[{command_name, command_description}]}`.
    All three are always sent so a `set` is a full replacement, never a merge — the
    panel in WA-15 edits the whole set at once."""
    _validate_automation(automation)
    return {
        "enable_welcome_message": automation.enable_welcome_message,
        "prompts": list(automation.ice_breakers),
        "commands": [
            {"command_name": c.name, "command_description": c.hint} for c in automation.commands
        ],
    }


def build_qr_create_body(prefilled_message: str, image_format: QrImageFormat) -> dict[str, Any]:
    """[DOC] business-management-api/qr-codes: `{prefilled_message, generate_qr_image}`."""
    _require_len(
        prefilled_message, name="prefilled_message", max_chars=MAX_QR_PREFILLED_MESSAGE_CHARS
    )
    if image_format not in ("PNG", "SVG"):
        raise ValueError("image_format must be PNG or SVG")
    return {"prefilled_message": prefilled_message, "generate_qr_image": image_format}


# ======================================================================================
# [DOC] response parsing. One function per endpoint; the only place reality lands.
# ======================================================================================


def _error_fields(response: httpx.Response) -> tuple[int | None, int | None, str | None]:
    """Meta's numeric `error.code`/`error.error_subcode` and `error.error_data.details`
    from a failed response. Integers extracted defensively; `details` truncated. The
    `message`, `fbtrace_id` and anything else stay in the body, which is never kept."""
    try:
        error = dict(response.json()).get("error")
    except ValueError:
        return None, None, None
    if not isinstance(error, dict):
        return None, None, None
    code = error.get("code")
    subcode = error.get("error_subcode")
    details: str | None = None
    error_data = error.get("error_data")
    if isinstance(error_data, dict) and isinstance(error_data.get("details"), str):
        details = error_data["details"][:300]
    return (
        code if isinstance(code, int) else None,
        subcode if isinstance(subcode, int) else None,
        details,
    )


def _raise_for_status(response: httpx.Response, what: str) -> None:
    if response.status_code == 200:
        return
    code, subcode, details = _error_fields(response)
    error = WhatsAppApiError(
        f"{what} failed with HTTP {response.status_code} (code={code}, subcode={subcode})",
        status=response.status_code,
        code=code,
        subcode=subcode,
        error_data_details=details,
    )
    error.meta_text = _meta_text(response)
    raise error


_TOKEN_LIKE: Final = re.compile(r"EAA[0-9A-Za-z_-]{8,}|(?<=access_token=)[^&\s\"']+")


def _meta_text(response: httpx.Response) -> str | None:
    try:
        error = dict(response.json()).get("error")
    except (ValueError, TypeError):
        return None
    if not isinstance(error, dict):
        return None
    keys = ("message", "error_user_title", "error_user_msg")
    parts = [error[k] for k in keys if isinstance(error.get(k), str) and error[k]]
    return _TOKEN_LIKE.sub("[redacted]", " | ".join(parts))[:600] or None


def _parse_send_response(payload: dict[str, Any]) -> str:
    """[DOC] messages/send-messages: `{messaging_product, contacts[{input, wa_id}],
    messages[{id, message_status?}]}`. Returns `messages[0].id` — the `wamid`. The
    response means "accepted", not "delivered"; delivery arrives via `statuses[]`."""
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise WhatsAppApiError("send response carried no messages[]")
    first = messages[0]
    wamid = first.get("id") if isinstance(first, dict) else None
    if not isinstance(wamid, str) or not wamid:
        raise WhatsAppApiError("send response carried no message id")
    return wamid


def _parse_success(payload: dict[str, Any], what: str) -> None:
    """[DOC] `{"success": true}` — mark-read, business profile POST, conversational
    automation POST, media/QR DELETE all share it."""
    if payload.get("success") is not True:
        raise WhatsAppApiError(f"{what} did not report success=true")


def _parse_media_upload(payload: dict[str, Any]) -> str:
    """[DOC] reference/media POST: `{"id": "<MEDIA_ID>"}`; the id lives 30 days."""
    media_id = payload.get("id")
    if not isinstance(media_id, str) or not media_id:
        raise WhatsAppApiError("media upload response carried no id")
    return media_id


def _parse_upload_session(payload: dict[str, Any]) -> str:
    """[DOC] graph-api/guides/upload step 1: `{"id": "upload:<UPLOAD_SESSION_ID>"}`. The
    whole string (prefix included) is the path of step 2."""
    session_id = payload.get("id")
    if not isinstance(session_id, str) or not session_id.startswith("upload:"):
        raise WhatsAppApiError("upload session response carried no upload:<id>")
    return session_id


def _parse_upload_handle(payload: dict[str, Any]) -> str:
    """[DOC] graph-api/guides/upload step 2: `{"h": "<UPLOADED_FILE_HANDLE>"}`."""
    handle = payload.get("h")
    if not isinstance(handle, str) or not handle:
        raise WhatsAppApiError("upload response carried no file handle")
    return handle


def _parse_media_info(payload: dict[str, Any]) -> MediaInfo:
    """[DOC] reference/media GET: `{messaging_product, url, mime_type, sha256,
    file_size, id}`; `url` expires after 5 minutes."""
    media_id = payload.get("id")
    url = payload.get("url")
    if not isinstance(media_id, str) or not isinstance(url, str) or not url:
        raise WhatsAppApiError("media info response carried no id/url")
    size = payload.get("file_size")
    if isinstance(size, str) and size.isdigit():
        size = int(size)
    return MediaInfo(
        id=media_id,
        url=url,
        mime_type=_opt_str(payload.get("mime_type")),
        sha256=_opt_str(payload.get("sha256")),
        file_size=size if isinstance(size, int) else None,
    )


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _parse_phone_number(payload: dict[str, Any]) -> PhoneNumberInfo:
    """[DOC] business-phone-numbers/phone-numbers: flat object keyed by the requested
    fields plus `id`. Enumerations (`GREEN`/`YELLOW`/`RED`/`NA`/`UNKNOWN`,
    `APPROVED`/`AVAILABLE_WITHOUT_REVIEW`/…, `CONNECTED`/…) are kept as strings — the
    page itself does not print a closed list for every one of them."""
    phone_id = payload.get("id")
    if not isinstance(phone_id, str) or not phone_id:
        raise WhatsAppApiError("phone number response carried no id")
    return PhoneNumberInfo(
        id=phone_id,
        verified_name=_opt_str(payload.get("verified_name")),
        display_phone_number=_opt_str(payload.get("display_phone_number")),
        quality_rating=_opt_str(payload.get("quality_rating")),
        messaging_limit_tier=_opt_str(payload.get("messaging_limit_tier")),
        name_status=_opt_str(payload.get("name_status")),
        status=_opt_str(payload.get("status")),
        code_verification_status=_opt_str(payload.get("code_verification_status")),
    )


def _parse_business_profile(payload: dict[str, Any]) -> BusinessProfile:
    """[DOC] reference/business-profiles GET: `{"data": [{about, address, description,
    email, messaging_product, profile_picture_url, websites[], vertical}]}` — one
    element, wrapped in a list."""
    data = payload.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise WhatsAppApiError("business profile response carried no data[0]")
    item = data[0]
    websites = item.get("websites")
    return BusinessProfile(
        about=_opt_str(item.get("about")),
        address=_opt_str(item.get("address")),
        description=_opt_str(item.get("description")),
        email=_opt_str(item.get("email")),
        profile_picture_url=_opt_str(item.get("profile_picture_url")),
        websites=tuple(w for w in websites if isinstance(w, str))
        if isinstance(websites, list)
        else (),
        vertical=_opt_str(item.get("vertical")),
    )


def _parse_conversational_automation(payload: dict[str, Any]) -> ConversationalAutomation:
    """[DOC] `GET /{PHONE_NUMBER_ID}?fields=conversational_automation`:
    `{conversational_automation{prompts[], commands[{command_name, command_description}],
    enable_welcome_message?}, id}`. A number with nothing configured answers without the
    nested object — that reads as an empty configuration, not as an error."""
    block = payload.get("conversational_automation")
    if not isinstance(block, dict):
        return ConversationalAutomation()
    prompts = block.get("prompts")
    commands_raw = block.get("commands")
    commands: list[Command] = []
    if isinstance(commands_raw, list):
        for item in commands_raw:
            if not isinstance(item, dict):
                continue
            name = item.get("command_name")
            hint = item.get("command_description")
            if isinstance(name, str):
                commands.append(Command(name=name, hint=hint if isinstance(hint, str) else ""))
    ice_breakers = [p for p in prompts if isinstance(p, str)] if isinstance(prompts, list) else []
    return ConversationalAutomation(
        ice_breakers=ice_breakers,
        commands=commands,
        enable_welcome_message=block.get("enable_welcome_message") is True,
    )


def _parse_qr_code(item: dict[str, Any]) -> QrCode:
    """[DOC] business-management-api/qr-codes: `{code, prefilled_message, deep_link_url,
    qr_image_url?}` — `qr_image_url` present on create and on a list that requested it
    (`QR_LIST_FIELDS`)."""
    code = item.get("code")
    if not isinstance(code, str) or not code:
        raise WhatsAppApiError("QR code response carried no code")
    return QrCode(
        code=code,
        prefilled_message=_opt_str(item.get("prefilled_message")) or "",
        deep_link_url=_opt_str(item.get("deep_link_url")) or "",
        qr_image_url=_opt_str(item.get("qr_image_url")),
    )


def _epoch(value: datetime) -> int:
    """UNIX seconds. A naive instant is taken as UTC (the module never guesses a zone)."""
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return int(aware.timestamp())


def _validate_analytics_request(
    waba_id: str, start: datetime, end: datetime, granularity: str
) -> None:
    if not waba_id:
        raise ValueError("waba_id must not be empty")
    if granularity not in PRICING_GRANULARITY:
        raise ValueError(f"granularity must be one of {tuple(PRICING_GRANULARITY)}")
    if _epoch(end) <= _epoch(start):
        raise ValueError("end must be after start")


def _phone_filter(phone_numbers: Sequence[str] | None) -> str:
    """`.phone_numbers(["15550001234"])` — the array form of the doc's
    conversation-analytics example (`.phone_numbers(["19195552584"])`); omitted means
    every number of the WABA. Digits only: a display number like `+57 300 000 0017` is
    reduced to `573000000017`. `[DOC]` for the conversation field; not yet exercised on
    `analytics`/`pricing_analytics` (the smoke run promotes it)."""
    if not phone_numbers:
        return ""
    digits = ["".join(ch for ch in n if ch.isdigit()) for n in phone_numbers]
    digits = [d for d in digits if d]
    if not digits:
        return ""
    return f".phone_numbers({json.dumps(digits, separators=(',', ':'))})"


def build_analytics_fields(
    start: datetime,
    end: datetime,
    granularity: AnalyticsGranularity,
    phone_numbers: Sequence[str] | None = None,
) -> str:
    """[DOC] whatsapp/analytics, `analytics` example:
    `fields=analytics.start(1543543200).end(1544148000).granularity(DAY)`."""
    return (
        f"analytics.start({_epoch(start)}).end({_epoch(end)}).granularity({granularity})"
        f"{_phone_filter(phone_numbers)}"
    )


def build_pricing_analytics_fields(
    start: datetime,
    end: datetime,
    granularity: AnalyticsGranularity,
    phone_numbers: Sequence[str] | None = None,
) -> str:
    """[DOC] whatsapp/analytics, `pricing_analytics` example:
    `fields=pricing_analytics.start(…).end(…).granularity(DAILY).dimensions(PRICING_CATEGORY,
    PRICING_TYPE,TIER,COUNTRY)`. `currency` (a default field of the WABA node, Graph
    reference whats-app-business-account) is requested in the same call because the
    pricing data points do not name their currency."""
    return (
        f"currency,pricing_analytics.start({_epoch(start)}).end({_epoch(end)})"
        f".granularity({PRICING_GRANULARITY[granularity]})"
        f"{_phone_filter(phone_numbers)}"
        f".dimensions({','.join(PRICING_DIMENSIONS)})"
    )


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _instant(value: object) -> datetime | None:
    seconds = _int(value)
    return None if seconds is None else datetime.fromtimestamp(seconds, tz=UTC)


def _money(value: object) -> Decimal | None:
    """`cost` arrives as a JSON number (`15.58`, `0.0232`, `0`); `str()` first so a float
    does not drag its binary noise into the Decimal."""
    if value is None or isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _parse_waba_analytics(payload: dict[str, Any]) -> WabaAnalytics:
    """[DOC] whatsapp/analytics (read 2026-10-14), `analytics` example response:
    `{"analytics": {"phone_numbers": ["16505550111", …], "country_codes": [...],
    "granularity": "DAY", "data_points": [{"start": 1543543200, "end": 1543629600,
    "sent": 196093, "delivered": 179715}, …]}, "id": "<WABA_ID>"}`.

    A response with no `analytics` key is read as "no data in range" (empty), not as an
    error: Graph omits a field it has nothing for. A data point without a parseable
    `start`/`end` is skipped; missing counters read as 0."""
    block = payload.get("analytics")
    if block is None:
        return WabaAnalytics(granularity=None, phone_numbers=(), data_points=())
    if not isinstance(block, dict):
        raise WhatsAppApiError("analytics response carried a non-object analytics field")
    points: list[MessagingDataPoint] = []
    for item in block.get("data_points") or []:
        if not isinstance(item, dict):
            continue
        start, end = _instant(item.get("start")), _instant(item.get("end"))
        if start is None or end is None:
            continue
        points.append(
            MessagingDataPoint(
                start=start,
                end=end,
                sent=_int(item.get("sent")) or 0,
                delivered=_int(item.get("delivered")) or 0,
            )
        )
    phones = block.get("phone_numbers")
    return WabaAnalytics(
        granularity=_opt_str(block.get("granularity")),
        phone_numbers=(
            tuple(p for p in phones if isinstance(p, str)) if isinstance(phones, list) else ()
        ),
        data_points=tuple(sorted(points, key=lambda p: p.start)),
    )


def _parse_pricing_analytics(payload: dict[str, Any]) -> PricingAnalytics:
    """[DOC] whatsapp/analytics (read 2026-10-14), `pricing_analytics` example response:
    `{"pricing_analytics": {"data": [{"data_points": [{"start": 1748761200, "end":
    1748847600, "country": "US", "tier": "0:2", "pricing_type": "REGULAR",
    "pricing_category": "AUTHENTICATION", "volume": 1, "cost": 10}, …]}]}}` — `tier`
    absent on free messages, `cost` a JSON number in the WABA's currency. `currency` is
    the WABA node's field (requested alongside, see `build_pricing_analytics_fields`).

    Same tolerance as `_parse_waba_analytics`: no `pricing_analytics` key = empty."""
    currency = _opt_str(payload.get("currency"))
    block = payload.get("pricing_analytics")
    if block is None:
        return PricingAnalytics(currency=currency, data_points=())
    if not isinstance(block, dict):
        raise WhatsAppApiError("pricing analytics response carried a non-object field")
    points: list[PricingDataPoint] = []
    for group in block.get("data") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("data_points") or []:
            if not isinstance(item, dict):
                continue
            start, end = _instant(item.get("start")), _instant(item.get("end"))
            if start is None or end is None:
                continue
            points.append(
                PricingDataPoint(
                    start=start,
                    end=end,
                    volume=_int(item.get("volume")) or 0,
                    cost=_money(item.get("cost")),
                    pricing_category=_opt_str(item.get("pricing_category")),
                    pricing_type=_opt_str(item.get("pricing_type")),
                    country=_opt_str(item.get("country")),
                    phone_number=_opt_str(item.get("phone_number")),
                    tier=_opt_str(item.get("tier")),
                )
            )
    return PricingAnalytics(
        currency=currency, data_points=tuple(sorted(points, key=lambda p: p.start))
    )


def _parse_qr_list(payload: dict[str, Any]) -> list[QrCode]:
    """[DOC] `GET /{PHONE_NUMBER_ID}/message_qrdls`: `{"data": [ {code, …}, … ]}`."""
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [_parse_qr_code(item) for item in data if isinstance(item, dict)]


# ======================================================================================
# HTTP implementation
# ======================================================================================


class HttpWhatsAppClient:
    """Real client over one already-authenticated Graph client (`scheme="Bearer"` — the
    Cloud API is `graph.facebook.com` throughout; media downloads hit a `lookaside`
    host with the same bearer header, per reference/media).

    `phone_number_id` is bound at construction: every method in the table above is
    about one business number, and a client that took it per call would let a caller
    send from a number another tenant owns by passing the wrong id. `waba_id` is
    accepted for the WABA-level calls later stories add (templates, WA-18) and unused
    here.

    `app_id` + `upload_client` exist only for `upload_profile_picture`: the Resumable
    Upload API opens its session on the APP (`POST /{APP_ID}/uploads`), and its byte
    upload (`POST /upload:<id>`) requires `Authorization: OAuth <token>` — the scheme
    R12 already established for `rupload` hosts, documented for this endpoint too
    (graph-api/guides/upload). The resolver mints that client
    (`client_for(connection_id, scheme="OAuth")`); this class never sees a token, so it
    cannot re-scheme the Bearer one itself. Both absent → `upload_profile_picture`
    raises `ProfilePictureUploadNotConfigured`; every other method is unaffected."""

    def __init__(
        self,
        graph_client: AuthenticatedClient,
        graph_url: str,
        phone_number_id: str,
        waba_id: str | None = None,
        *,
        app_id: str | None = None,
        upload_client: AuthenticatedClient | None = None,
    ) -> None:
        if not phone_number_id:
            raise ValueError("phone_number_id must not be empty")
        self._graph = graph_client
        self._graph_url = graph_url.rstrip("/")
        self._phone_number_id = phone_number_id
        self._waba_id = waba_id
        self._app_id = app_id
        self._upload_client = upload_client

    @property
    def phone_number_id(self) -> str:
        return self._phone_number_id

    # -- transport helpers ---------------------------------------------------------------

    def _url(self, path: str) -> str:
        return f"{self._graph_url}/{path}"

    def _messages_url(self) -> str:
        return self._url(f"{self._phone_number_id}/messages")

    async def _post_json(self, url: str, payload: dict[str, Any], what: str) -> dict[str, Any]:
        try:
            response = await self._graph.post(url, json=payload)
        except httpx.TransportError as exc:
            raise WhatsAppApiError(f"transport failure during {what}", is_transport=True) from exc
        _raise_for_status(response, what)
        return _json_object(response, what)

    async def _get_json(
        self, url: str, what: str, params: dict[str, str] | None = None
    ) -> dict[str, Any]:
        try:
            response = await self._graph.get(url, params=params)
        except httpx.TransportError as exc:
            raise WhatsAppApiError(f"transport failure during {what}", is_transport=True) from exc
        _raise_for_status(response, what)
        return _json_object(response, what)

    async def _send(self, payload: dict[str, Any], what: str) -> str:
        to = payload.get("to")
        if is_business_user_id(to):  # m-25418365: a BSUID goes in `recipient`, never `to`
            payload = {k: v for k, v in payload.items() if k != "to"} | {"recipient": to}
        return _parse_send_response(await self._post_json(self._messages_url(), payload, what))

    # -- messages ------------------------------------------------------------------------

    async def send_payload(self, payload: dict[str, Any]) -> str:
        if not isinstance(payload, dict) or not payload:
            raise ValueError("payload must be a non-empty /messages body")
        return await self._send(payload, "send_payload")

    async def send_text(self, to: str, body: str, preview_url: bool = False) -> str:
        return await self._send(build_text_body(to, body, preview_url), "send_text")

    async def send_interactive_buttons(
        self,
        to: str,
        body: str,
        buttons: Sequence[ButtonSpec],
        header: str | None = None,
        footer: str | None = None,
    ) -> str:
        return await self._send(
            build_buttons_body(to, body, buttons, header, footer), "send_interactive_buttons"
        )

    async def send_interactive_list(
        self,
        to: str,
        body: str,
        button_label: str,
        sections: Sequence[ListSection],
        header: str | None = None,
        footer: str | None = None,
    ) -> str:
        return await self._send(
            build_list_body(to, body, button_label, sections, header, footer),
            "send_interactive_list",
        )

    async def send_media(
        self,
        to: str,
        kind: MediaKind,
        *,
        media_id: str | None = None,
        link: str | None = None,
        caption: str | None = None,
        filename: str | None = None,
    ) -> str:
        return await self._send(
            build_media_body(
                to, kind, media_id=media_id, link=link, caption=caption, filename=filename
            ),
            f"send_media[{kind}]",
        )

    async def send_sticker(self, to: str, media_id: str) -> str:
        if not media_id:
            raise ValueError("a sticker is sent by its uploaded media id")
        return await self._send(build_sticker_body(to, media_id), "send_sticker")

    async def send_location(
        self, to: str, latitude: float, longitude: float, name: str | None, address: str | None
    ) -> str:
        return await self._send(
            build_location_body(to, latitude, longitude, name, address), "send_location"
        )

    async def send_template(
        self,
        to: str,
        name: str,
        language: str,
        components: list[dict[str, Any]] | None = None,
    ) -> str:
        return await self._send(
            build_template_body(to, name, language, components), "send_template"
        )

    async def mark_read(self, message_id: str, typing: bool = False) -> None:
        payload = await self._post_json(
            self._messages_url(), build_mark_read_body(message_id, typing), "mark_read"
        )
        _parse_success(payload, "mark_read")

    # -- media ---------------------------------------------------------------------------

    async def upload_media(self, content: bytes, content_type: str, filename: str) -> str:
        """Multipart `file` + `type` + `messaging_product` (reference/media). A MIME
        mismatch between `content_type` and the bytes is Meta error 131053 — the
        caller owns the declared type, this client does not sniff."""
        if not content:
            raise ValueError("media content must not be empty")
        if not content_type or "/" not in content_type:
            raise ValueError("content_type must be a MIME type like image/jpeg")
        try:
            response = await self._graph.post(
                self._url(f"{self._phone_number_id}/media"),
                data={"messaging_product": MESSAGING_PRODUCT, "type": content_type},
                files={"file": (filename, content, content_type)},
            )
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during upload_media", is_transport=True
            ) from exc
        _raise_for_status(response, "upload_media")
        return _parse_media_upload(_json_object(response, "upload_media"))

    async def media_url(self, media_id: str) -> MediaInfo:
        """`phone_number_id` is passed so Meta refuses a media id that was uploaded on
        another number — a free cross-tenant guard the reference documents."""
        if not media_id:
            raise ValueError("media_id must not be empty")
        payload = await self._get_json(
            self._url(media_id), "media_url", params={"phone_number_id": self._phone_number_id}
        )
        return _parse_media_info(payload)

    async def download_media(self, url: str) -> bytes:
        """`GET <url>` with the bearer header (the download fails without it). A 404
        usually means the 5-minute URL expired — the caller re-fetches `media_url`."""
        try:
            response = await self._graph.get(url)
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during download_media", is_transport=True
            ) from exc
        _raise_for_status(response, "download_media")
        return response.content

    # -- phone number --------------------------------------------------------------------

    async def get_phone_number(self) -> PhoneNumberInfo:
        payload = await self._get_json(
            self._url(self._phone_number_id),
            "get_phone_number",
            params={"fields": ",".join(PHONE_NUMBER_FIELDS)},
        )
        return _parse_phone_number(payload)

    # -- business profile ----------------------------------------------------------------

    async def get_business_profile(self) -> BusinessProfile:
        payload = await self._get_json(
            self._url(f"{self._phone_number_id}/whatsapp_business_profile"),
            "get_business_profile",
            params={"fields": ",".join(BUSINESS_PROFILE_FIELDS)},
        )
        return _parse_business_profile(payload)

    async def update_business_profile(self, profile: BusinessProfileUpdate) -> None:
        payload = await self._post_json(
            self._url(f"{self._phone_number_id}/whatsapp_business_profile"),
            build_profile_update_body(profile),
            "update_business_profile",
        )
        _parse_success(payload, "update_business_profile")

    async def upload_profile_picture(self, content: bytes, content_type: str) -> str:
        """[DOC] graph-api/guides/upload (read 2026-10-14), two calls:

        1. `POST /{APP_ID}/uploads?file_name&file_length&file_type` (query string, no
           body) on the Graph client → `{"id": "upload:<SESSION>"}`.
        2. `POST /upload:<SESSION>` with header `file_offset: 0` and the raw bytes as
           the body, on the `OAuth`-scheme client → `{"h": "<HANDLE>"}`.

        Returns the handle for `BusinessProfileUpdate.profile_picture_handle`. The
        interrupted-upload resume (`GET /upload:<id>` → `file_offset`) is not
        implemented: a profile picture is small enough that a failure re-runs both steps.
        """
        if not content:
            raise ValueError("profile picture content must not be empty")
        if content_type not in PROFILE_PICTURE_TYPES:
            raise ValueError(f"content_type must be one of {PROFILE_PICTURE_TYPES}")
        if not self._app_id or self._upload_client is None:
            raise ProfilePictureUploadNotConfigured(
                "upload_profile_picture needs app_id and an OAuth-scheme upload_client"
            )
        extension = "png" if content_type == "image/png" else "jpg"
        try:
            response = await self._graph.post(
                self._url(f"{self._app_id}/uploads"),
                params={
                    "file_name": f"profile_picture.{extension}",
                    "file_length": str(len(content)),
                    "file_type": content_type,
                },
            )
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during upload_profile_picture[session]", is_transport=True
            ) from exc
        _raise_for_status(response, "upload_profile_picture[session]")
        session_id = _parse_upload_session(
            _json_object(response, "upload_profile_picture[session]")
        )
        try:
            response = await self._upload_client.post(
                self._url(session_id), headers={"file_offset": "0"}, content=content
            )
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during upload_profile_picture[bytes]", is_transport=True
            ) from exc
        _raise_for_status(response, "upload_profile_picture[bytes]")
        return _parse_upload_handle(_json_object(response, "upload_profile_picture[bytes]"))

    # -- conversational automation -------------------------------------------------------

    async def get_conversational_automation(self) -> ConversationalAutomation:
        payload = await self._get_json(
            self._url(self._phone_number_id),
            "get_conversational_automation",
            params={"fields": "conversational_automation"},
        )
        return _parse_conversational_automation(payload)

    async def set_conversational_automation(self, automation: ConversationalAutomation) -> None:
        payload = await self._post_json(
            self._url(f"{self._phone_number_id}/conversational_automation"),
            build_automation_body(automation),
            "set_conversational_automation",
        )
        _parse_success(payload, "set_conversational_automation")

    # -- QR codes ------------------------------------------------------------------------

    async def create_qr_code(
        self, prefilled_message: str, image_format: QrImageFormat = "PNG"
    ) -> QrCode:
        payload = await self._post_json(
            self._url(f"{self._phone_number_id}/message_qrdls"),
            build_qr_create_body(prefilled_message, image_format),
            "create_qr_code",
        )
        return _parse_qr_code(payload)

    async def list_qr_codes(self) -> list[QrCode]:
        payload = await self._get_json(
            self._url(f"{self._phone_number_id}/message_qrdls"),
            "list_qr_codes",
            params={"fields": QR_LIST_FIELDS},
        )
        return _parse_qr_list(payload)

    async def delete_qr_code(self, code: str) -> None:
        if not code:
            raise ValueError("code must not be empty")
        try:
            response = await self._graph.delete(
                self._url(f"{self._phone_number_id}/message_qrdls/{code}")
            )
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during delete_qr_code", is_transport=True
            ) from exc
        _raise_for_status(response, "delete_qr_code")
        _parse_success(_json_object(response, "delete_qr_code"), "delete_qr_code")

    # -- message templates (WA-18) -------------------------------------------------------

    def _check_waba(self, waba_id: str) -> str:
        if not waba_id:
            raise ValueError("waba_id must not be empty")
        if self._waba_id is not None and waba_id != self._waba_id:
            raise ValueError("waba_id does not match the WABA this client was built for")
        return waba_id

    def _templates_url(self, waba_id: str) -> str:
        return self._url(f"{self._check_waba(waba_id)}/message_templates")

    async def list_templates(self, waba_id: str, strict: bool = False) -> list[TemplateInfo]:
        url = self._templates_url(waba_id)
        params: dict[str, str] = {
            "fields": ",".join(TEMPLATE_LIST_FIELDS),
            "limit": str(TEMPLATE_LIST_PAGE_SIZE),
        }
        templates: list[TemplateInfo] = []
        for _ in range(MAX_TEMPLATE_LIST_PAGES):
            page, after = _parse_template_list(
                await self._get_json(url, "list_templates", params=params), strict
            )
            templates.extend(page)
            if after is None:
                return templates
            params = {**params, "after": after}
        raise WhatsAppApiError(
            f"list_templates did not finish within {MAX_TEMPLATE_LIST_PAGES} pages"
        )

    async def create_template(
        self,
        waba_id: str,
        name: str,
        language: str,
        category: str,
        components: list[dict[str, Any]],
    ) -> TemplateCreateResult:
        body = build_template_create_body(name, language, category, components)
        payload = await self._post_json(self._templates_url(waba_id), body, "create_template")
        return _parse_template_create(payload)

    async def delete_template(self, waba_id: str, name: str) -> None:
        url = self._templates_url(waba_id)
        _validate_template_name(name)
        try:
            response = await self._graph.delete(url, params={"name": name})
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during delete_template", is_transport=True
            ) from exc
        _raise_for_status(response, "delete_template")
        _parse_success(_json_object(response, "delete_template"), "delete_template")

    # -- WhatsApp Flows (m-25362554) -----------------------------------------------------

    async def create_flow(
        self, waba_id: str, name: str, category: str, *, endpoint_uri: str | None = None
    ) -> FlowCreateResult:
        body = build_flow_create_body(name, category, endpoint_uri)
        payload = await self._post_json(
            self._url(f"{self._check_waba(waba_id)}/flows"), body, "create_flow"
        )
        return _parse_flow_create(payload)

    async def list_flows(self, waba_id: str) -> list[FlowInfo]:
        """[DOC] guides/flowsapi: `{data: [{id, name, status, …}], paging}`."""
        url = self._url(f"{self._check_waba(waba_id)}/flows")
        params: dict[str, str] = {}
        flows: list[FlowInfo] = []
        for _ in range(MAX_FLOW_LIST_PAGES):
            payload = await self._get_json(url, "list_flows", params=params)
            data = payload.get("data")
            if not isinstance(data, list):
                raise WhatsAppApiError("list_flows response carried no data[]")
            for item in data:
                row = item if isinstance(item, dict) else {}
                flow_id, name, status = (_opt_str(row.get(k)) for k in ("id", "name", "status"))
                if not (flow_id and name and status):
                    raise WhatsAppApiError("list_flows response carried a malformed item")
                flows.append(FlowInfo(flow_id, name, status))
            paging = payload.get("paging")
            if not (isinstance(paging, dict) and paging.get("next")):
                return flows
            cursors = paging.get("cursors")
            after = _opt_str(cursors.get("after")) if isinstance(cursors, dict) else None
            if after is None:
                raise WhatsAppApiError("list_flows response had a next page but no cursor")
            params = {"after": after}
        # A partial list could hide the Flow a retry must adopt: fail instead.
        raise WhatsAppApiError(f"list_flows did not finish within {MAX_FLOW_LIST_PAGES} pages")

    async def get_flow_status(self, flow_id: str) -> str | None:
        """[DOC] `GET /{FLOW_ID}`. Graph's "object does not exist" is code 100 / subcode 33;
        any other failure raises."""
        url = self._url(_flow_path_id(flow_id))
        try:
            payload = await self._get_json(url, "get_flow", params={"fields": "id,status"})
        except WhatsAppApiError as exc:
            if (exc.code, exc.subcode) == (100, 33):
                return None
            raise
        status = _opt_str(payload.get("status"))
        if not status:
            raise WhatsAppApiError("get_flow response carried no status")
        return status

    async def upload_flow_json(
        self, flow_id: str, flow_json: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Multipart `file` (application/json) + `name=flow.json` + `asset_type=FLOW_JSON`.
        Meta answers 200 with `validation_errors` when the JSON is invalid: they are
        returned, not raised — the caller shows them."""
        url = self._url(f"{_flow_path_id(flow_id)}/assets")
        content = _flow_json_bytes(flow_json)
        try:
            response = await self._graph.post(
                url,
                data={"name": "flow.json", "asset_type": "FLOW_JSON"},
                files={"file": ("flow.json", content, "application/json")},
            )
        except httpx.TransportError as exc:
            raise WhatsAppApiError(
                "transport failure during upload_flow_json", is_transport=True
            ) from exc
        _raise_for_status(response, "upload_flow_json")
        payload = _json_object(response, "upload_flow_json")
        _parse_success(payload, "upload_flow_json")
        return _parse_validation_errors(payload)

    async def publish_flow(self, flow_id: str) -> None:
        payload = await self._post_json(
            self._url(f"{_flow_path_id(flow_id)}/publish"), {}, "publish_flow"
        )
        _parse_success(payload, "publish_flow")

    async def deprecate_flow(self, flow_id: str) -> None:
        payload = await self._post_json(
            self._url(f"{_flow_path_id(flow_id)}/deprecate"), {}, "deprecate_flow"
        )
        _parse_success(payload, "deprecate_flow")

    def _encryption_url(self) -> str:
        return self._url(f"{self._phone_number_id}/whatsapp_business_encryption")

    async def set_business_public_key(self, public_key_pem: str) -> None:
        """[DOC] guides/whatsapp-business-encryption: form-encoded, not JSON."""
        what = "set_business_public_key"
        try:
            response = await self._graph.post(
                self._encryption_url(), data={"business_public_key": public_key_pem}
            )
        except httpx.TransportError as exc:
            raise WhatsAppApiError(f"transport failure during {what}", is_transport=True) from exc
        _raise_for_status(response, what)
        _parse_success(_json_object(response, what), what)

    async def get_business_public_key(self) -> BusinessPublicKey:
        payload = await self._get_json(self._encryption_url(), "get_business_public_key")
        return _parse_business_public_key(payload)

    # -- WABA analytics (WA-21) ----------------------------------------------------------

    async def get_waba_analytics(
        self,
        waba_id: str,
        start: datetime,
        end: datetime,
        granularity: AnalyticsGranularity,
        phone_numbers: Sequence[str] | None = None,
    ) -> WabaAnalytics:
        _validate_analytics_request(waba_id, start, end, granularity)
        payload = await self._get_json(
            self._url(waba_id),
            "get_waba_analytics",
            params={"fields": build_analytics_fields(start, end, granularity, phone_numbers)},
        )
        return _parse_waba_analytics(payload)

    async def get_pricing_analytics(
        self,
        waba_id: str,
        start: datetime,
        end: datetime,
        granularity: AnalyticsGranularity,
        phone_numbers: Sequence[str] | None = None,
    ) -> PricingAnalytics:
        _validate_analytics_request(waba_id, start, end, granularity)
        payload = await self._get_json(
            self._url(waba_id),
            "get_pricing_analytics",
            params={
                "fields": build_pricing_analytics_fields(start, end, granularity, phone_numbers)
            },
        )
        return _parse_pricing_analytics(payload)


# ======================================================================================
# Templates (WA-18): builder + parsers
# ======================================================================================


def _validate_template_name(name: str) -> None:
    _require_len(name, name="template name", max_chars=MAX_TEMPLATE_NAME_CHARS)
    if not set(name) <= _TEMPLATE_NAME_CHARS:
        raise ValueError("template name must be lowercase letters, digits and underscores")


def build_template_create_body(
    name: str, language: str, category: str, components: list[dict[str, Any]]
) -> dict[str, Any]:
    """[DOC] templates/overview: `{name, category, language, components}` (+ optional
    `parameter_format`, left to Meta's default `positional`). `category` is accepted in
    any case and sent uppercase, the spelling of Meta's examples. `components` is passed
    through verbatim — its shape is per-template and Meta's review validates it."""
    _validate_template_name(name)
    if not language:
        raise ValueError("template language code must not be empty")
    if category.lower() not in TEMPLATE_CATEGORIES:
        raise ValueError(f"template category must be one of {TEMPLATE_CATEGORIES}")
    if not isinstance(components, list) or not components:
        raise ValueError("a template needs at least one component (its BODY)")
    template_flow_buttons(components)  # validates every FLOW button
    return {
        "name": name,
        "language": language,
        "category": category.upper(),
        "components": components,
    }


def template_flow_buttons(components: list[dict[str, Any]]) -> list[tuple[int, str]]:
    """m-25362558: `(index, flow_id)` of every FLOW button of a template's `BUTTONS`
    component — `index` is the button's position, the one a send's `button` component
    names. Raises `ValueError` for a FLOW button that is not `{type:'FLOW', text ≤25,
    flow_id, navigate_screen, flow_action:'navigate'}` (only a published Flow by id and
    the `navigate` action are supported here; `flow_json`/`flow_name` are refused)."""
    found: list[tuple[int, str]] = []
    for component in components:
        if not isinstance(component, dict) or str(component.get("type", "")).upper() != ("BUTTONS"):
            continue
        buttons = component.get("buttons")
        for index, button in enumerate(buttons if isinstance(buttons, list) else []):
            if not isinstance(button, dict) or str(button.get("type", "")).upper() != "FLOW":
                continue
            text = button.get("text")
            flow_id = button.get("flow_id")
            screen = button.get("navigate_screen")
            if not isinstance(text, str):
                raise ValueError("flow button text must be a string")
            _require_len(text, name="flow button text", max_chars=MAX_FLOW_BUTTON_TEXT_CHARS)
            if not isinstance(flow_id, str) or not flow_id:
                raise ValueError("flow button needs the flow_id of a published Flow")
            if not isinstance(screen, str) or not screen:
                raise ValueError("flow button needs a navigate_screen")
            if button.get("flow_action") != FLOW_ACTION_NAVIGATE:
                raise ValueError("flow button flow_action must be 'navigate'")
            if "flow_json" in button or "flow_name" in button:
                raise ValueError("flow button must name its Flow by flow_id only")
            found.append((index, flow_id))
    return found


def build_template_flow_button(index: int, flow_token: str) -> dict[str, Any]:
    """m-25362558: the send-time `button` component of a template's FLOW button —
    `{type:'button', sub_type:'flow', index, parameters:[{type:'action',
    action:{flow_token}}]}` (templates/flows page). `index` goes as a string, like Meta's
    examples."""
    if index < 0:
        raise ValueError("button index must not be negative")
    if not flow_token:
        raise ValueError("flow_token must not be empty")
    return {
        "type": "button",
        "sub_type": "flow",
        "index": str(index),
        "parameters": [{"type": "action", "action": {"flow_token": flow_token}}],
    }


#: m-25362558: what a queued campaign row carries until the sender signs the real token.
FLOW_TOKEN_PENDING: Final = "pending"


def fill_template_flow_token(payload: dict[str, Any], flow_token: str) -> dict[str, Any]:
    """A copy of a template `/messages` body whose every FLOW `button` component carries
    `flow_token` (the sender signs it right before the send)."""
    if not flow_token:
        raise ValueError("flow_token must not be empty")
    filled = copy.deepcopy(payload)
    for component in filled.get("template", {}).get("components", []) or []:
        if isinstance(component, dict) and component.get("sub_type") == "flow":
            for parameter in component.get("parameters", []):
                if isinstance(parameter, dict) and parameter.get("type") == "action":
                    parameter.setdefault("action", {})["flow_token"] = flow_token
    return filled


def _parse_template_create(payload: dict[str, Any]) -> TemplateCreateResult:
    """[DOC] Graph API reference (whats-app-business-account/message_templates POST):
    `{id: numeric string, status: enum, category: enum}`."""
    template_id = _opt_str(payload.get("id"))
    status = _opt_str(payload.get("status"))
    category = _opt_str(payload.get("category"))
    if template_id is None or status is None or category is None:
        raise WhatsAppApiError("create_template response lacked id/status/category")
    return TemplateCreateResult(id=template_id, status=status, category=category.lower())


def _quality_of(value: object) -> str | None:
    """`quality_score` is documented as a filter enum (`GREEN`/`YELLOW`/`RED`/`UNKNOWN`)
    but its returned shape is not in the pages read: accept a bare string or an object
    carrying `score` (the shape the node reference describes), nothing else."""
    if isinstance(value, str) and value:
        return value
    if isinstance(value, dict):
        return _opt_str(value.get("score"))
    return None


def _parse_template_list(
    payload: dict[str, Any], strict: bool = False
) -> tuple[list[TemplateInfo], str | None]:
    """[DOC] template-management: `{data: [{id, name, language, status, category,
    components, …}], paging: {cursors: {before, after}, next?}}`. Returns the page and
    the `after` cursor — `None` when there is no `paging.next` (the last page). A row
    missing `id`/`name`/`language`/`status`/`category` is skipped, not fatal: one
    malformed template must not hide the other 5,999. `strict` raises instead of skipping
    anything, so the caller knows the list is complete."""
    data = payload.get("data")
    if not isinstance(data, list):
        raise WhatsAppApiError("list_templates response carried no data[]")
    out: list[TemplateInfo] = []
    for item in data:
        if not isinstance(item, dict):
            if strict:
                raise WhatsAppApiError("list_templates response carried a malformed row")
            continue
        template_id = _opt_str(item.get("id"))
        name = _opt_str(item.get("name"))
        language = _opt_str(item.get("language"))
        status = _opt_str(item.get("status"))
        category = _opt_str(item.get("category"))
        components = item.get("components")
        readable = components is None or (
            isinstance(components, list) and all(isinstance(c, dict) for c in components)
        )
        if None in (template_id, name, language, status, category) or (strict and not readable):
            if strict:
                raise WhatsAppApiError("list_templates response carried a malformed row")
            continue
        out.append(
            TemplateInfo(
                id=template_id or "",
                name=name or "",
                language=language or "",
                status=status or "",
                category=(category or "").lower(),
                components=[c for c in components if isinstance(c, dict)]
                if isinstance(components, list)
                else [],
                quality=_quality_of(item.get("quality_score")),
                rejected_reason=_opt_str(item.get("rejected_reason")),
            )
        )
    paging = payload.get("paging")
    after: str | None = None
    if isinstance(paging, dict) and paging.get("next"):
        cursors = paging.get("cursors")
        if isinstance(cursors, dict):
            after = _opt_str(cursors.get("after"))
        if strict and after is None:
            raise WhatsAppApiError("list_templates has a next page but no cursor")
    return out, after


# ======================================================================================
# WhatsApp Flows (m-25362554): builders and parsers
# ======================================================================================


def build_flow_create_body(
    name: str, category: str, endpoint_uri: str | None = None
) -> dict[str, Any]:
    """[DOC] guides/flowsapi: `POST /{WABA_ID}/flows` JSON `{name, categories[],
    endpoint_uri?}`. No name length limit is documented, so only blank is refused."""
    if not name.strip():
        raise ValueError("flow name must not be empty")
    if category not in FLOW_CATEGORIES:
        raise ValueError(f"flow category must be one of {FLOW_CATEGORIES}")
    body: dict[str, Any] = {"name": name, "categories": [category]}
    return body if endpoint_uri is None else body | {"endpoint_uri": endpoint_uri}


def template_flow_ids(components: list[Any]) -> set[str]:
    """The Meta Flow ids a mirrored template's buttons open. Unlike `template_flow_buttons`
    it never raises: a synced template may carry a FLOW button we would not build."""
    return {
        str(button["flow_id"])
        for component in components
        if isinstance(component, dict)
        for button in component.get("buttons") or []
        if isinstance(button, dict) and button.get("flow_id")
    }


def _flow_path_id(flow_id: str) -> str:
    """A Flow id goes into a URL path: digits only (`isascii` because `isdigit` admits
    other scripts' digits)."""
    if not flow_id or not flow_id.isascii() or not flow_id.isdigit():
        raise ValueError("flow_id must be a numeric Meta Flow id")
    return flow_id


def _flow_json_bytes(flow_json: dict[str, Any]) -> bytes:
    if not isinstance(flow_json, dict) or not flow_json:
        raise ValueError("flow_json must be a non-empty object")
    content = json.dumps(flow_json, ensure_ascii=False).encode("utf-8")
    if len(content) > MAX_FLOW_JSON_BYTES:
        raise ValueError(f"flow JSON exceeds {MAX_FLOW_JSON_BYTES} bytes")
    return content


def _parse_validation_errors(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """[DOC] guides/flowsapi: `validation_errors[{error, error_type, message, line_start,
    …, pointers[]}]`. Missing or malformed → `[]`; a non-object item is skipped."""
    items = payload.get("validation_errors")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _parse_flow_create(payload: dict[str, Any]) -> FlowCreateResult:
    """[DOC] guides/flowsapi: `{"id": "<FLOW_ID>", "success": true, "validation_errors": []}`."""
    _parse_success(payload, "create_flow")
    flow_id = _opt_str(payload.get("id"))
    if not flow_id:
        raise WhatsAppApiError("create_flow response carried no id")
    return FlowCreateResult(id=flow_id, validation_errors=_parse_validation_errors(payload))


def _parse_business_public_key(payload: dict[str, Any]) -> BusinessPublicKey:
    """[DOC] guides/whatsapp-business-encryption: `{business_public_key,
    business_public_key_signature_status}`. Also read inside `data[0]`, the envelope the
    sibling `whatsapp_business_profile` edge uses: the page's sample is not valid JSON, so
    the exact shape waits for the live proof (m-25379650)."""
    data = payload.get("data")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        payload = data[0]
    return BusinessPublicKey(
        public_key_pem=_opt_str(payload.get("business_public_key")),
        signature_status=_opt_str(payload.get("business_public_key_signature_status")),
    )


def _json_object(response: httpx.Response, what: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise WhatsAppApiError(f"{what} returned a non-JSON 200 body", status=200) from exc
    if not isinstance(payload, dict):
        raise WhatsAppApiError(f"{what} returned a non-object JSON body", status=200)
    return payload
