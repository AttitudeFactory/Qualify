"""Typed shape contract for WhatsApp Cloud API **webhook notifications** (WA-03).

Same role `ig_shapes.py` plays for Instagram comments: the type the WhatsApp module
*imports* instead of re-deriving Meta's payload shape per call site. Strictly a
contract — parsing and validation only, no DB, no HTTP (this package's rule).

## What is `[V]` here, and against what

Unlike `ig_shapes.py`, which was fixed offline against a harvested corpus, the
`messages` half of this contract was fixed against a **live payload**: on
2026-10-14 the founder sent the panel's `Confirmación del pedido` test template from
the test number (`phone_number_id` `1393787420477981`, test WABA `2338576026889338`)
and Meta's own "Revisa los webhooks de prueba" panel displayed the resulting
`statuses` notification. That payload — phones redacted, nothing else touched — is
`packages/shared/tests/fixtures/whatsapp_status_read_live_2026-10-14.json`, and
`test_wa_shapes.py` parses it. Verified facts the live payload establishes:

- Envelope: `{"object": "whatsapp_business_account", "entry": [{"id": <WABA_ID>,
  "changes": [{"field": "messages", "value": {...}}]}]}`.
- `value.metadata.phone_number_id` is the routing key (which business number this
  is about); `value.metadata.display_phone_number` is digits only, no `+`.
- A `statuses[]` item carries `id` (the `wamid.` of the outbound message), `status`
  (`read` observed; `sent`/`delivered`/`failed` per the docs), `timestamp` as a
  **string** of epoch seconds, `recipient_id`, and — on billable messages — a
  `conversation{id, origin{type}}` and `pricing{billable, pricing_model, category,
  type}` block. `pricing_model` was `"PMP"` (per-message pricing, the model in force
  since 2025-07-01) and `category` `"utility"` for that template.
- Meta also ships an `internal_1p_only_data` object. Deliberately NOT modelled:
  undocumented, named as internal, and nothing here may come to depend on it.

The inbound `messages[]` half (a user writing to the business) is **not yet
observed live** — the test number cannot receive a real user message until a
recipient writes to it. Its shape below follows the official reference
(`messages` webhook, `text`/`interactive` message objects) and is marked
`provisional=True` in `FIELD_POLICIES`; the first live inbound payload promotes it,
same ritual `ig_shapes` followed for `GET /{media}/comments`.

## Non-`messages` fields

The app will also subscribe `message_template_status_update`,
`phone_number_quality_update`, `account_update`, `account_alerts`. Their `value`
objects have **different shapes** (no `metadata`, no `messages`). This contract keeps
`WAChange.value` as a raw mapping and exposes a typed view ONLY for
`field == "messages"` (`WAChange.messages_value()`); the other fields get their own
typed views when a consumer needs them and a live payload has been observed. A
notification carrying an unknown field must still parse — rejecting it would make
Meta retry for 7 days over nothing.

WA-18 added the first two such views, `WATemplateStatusUpdate` and
`WATemplateQualityUpdate` (`FIELD_TEMPLATE_STATUS` / `FIELD_TEMPLATE_QUALITY`). They
are **doc-derived and provisional** (no live capture yet): the fixtures
`whatsapp_template_status_*_doc.json` / `whatsapp_template_quality_doc.json` are the
reference page's own examples. The consumer validates `WAChange.value` against them.

m-25362557 added `WAFlowEvent` (`FIELD_FLOWS`), the `value` of a `flows` change: a Flow's
status change and its health alerts. Doc-derived and provisional too (fixtures
`whatsapp_flows_*_doc.json`, from the Flows webhooks reference).

**No phone (m-25418365).** Meta may omit a customer's number: `contacts[].wa_id` and
`messages[].from` are then absent and `user_id` / `from_user_id` carry a business-scoped
user id (BSUID, `CC.` + up to 128 alphanumerics; `CC.ENT.…` for the parent form), which
`from_` / `wa_id` fall back to (`is_business_user_id` tells them apart). The same customer
arrives sometimes with a number and sometimes without. A `system` message may carry
neither: `from_` is then "". Statuses to a BSUID carry `recipient_user_id` and no
`recipient_id`. Doc-derived, not observed live.

NOT A TABLE SCHEMA. Nothing here names a column; migration `0046` (WA-04) decides
what persists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

# Bumped when a field's name, type or nullability changes in a way that makes a
# consumer's assumptions wrong. Consumers record it alongside what they parsed
# (`messages.shape_version` already does this for the Instagram contract).
# 0.2.0: inbound media objects (`WAMedia` on image/audio/video/document/sticker) —
# additive, but the handler now persists what they carry, so rows record the version.
# 0.3.0 (m-25418365): `from_`/`wa_id` may be a BSUID or "", `recipient_id` may be absent.
SHAPE_VERSION: Final = "wa-webhook-shapes-0.3.0"

OBJECT_WHATSAPP_BUSINESS_ACCOUNT: Final = "whatsapp_business_account"
FIELD_MESSAGES: Final = "messages"
FIELD_TEMPLATE_STATUS: Final = "message_template_status_update"
FIELD_TEMPLATE_QUALITY: Final = "message_template_quality_update"
FIELD_FLOWS: Final = "flows"

# Which halves of this contract have been observed live. Data, not prose, so a test
# can assert the ritual was followed when a half is promoted.
FIELD_POLICIES: Final[dict[str, dict[str, Any]]] = {
    "statuses": {"provisional": False, "observed": "2026-10-14 live test template, status=read"},
    "messages": {"provisional": True, "observed": None},
    "contacts": {"provisional": False, "observed": "2026-10-14 (wa_id only; profile per docs)"},
    # WA-18: doc-derived from webhooks/reference/message_template_{status,quality}_update
    # (read 2026-10-14); the fixtures are the doc's own examples, not a capture.
    FIELD_TEMPLATE_STATUS: {"provisional": True, "observed": None},
    FIELD_TEMPLATE_QUALITY: {"provisional": True, "observed": None},
    # m-25362557: doc-derived from whatsapp/flows/reference/flowswebhooks (read 2026-12-21).
    FIELD_FLOWS: {"provisional": True, "observed": None},
}


_BUSINESS_USER_ID: Final = re.compile(r"[A-Z]{2}\.(?:ENT\.)?[A-Za-z0-9]{1,128}")


def is_business_user_id(value: object) -> bool:
    """Whether `value` is a BSUID (see the module docstring), never a phone number."""
    return isinstance(value, str) and _BUSINESS_USER_ID.fullmatch(value) is not None


def _fall_back(data: Any, key: str, fallback: str) -> Any:
    """`data` with `key` taken from `fallback` when Meta left it out (a new dict)."""
    if isinstance(data, dict) and not data.get(key) and data.get(fallback):
        return {**data, key: data[fallback]}
    return data


class _Shape(BaseModel):
    # Unknown keys are ignored, never rejected: Meta adds fields without a version
    # bump, and a stricter model would turn every such addition into 7 days of
    # retries. The raw body is what gets archived (R2, WA-07), not this projection.
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class WAMetadata(_Shape):
    display_phone_number: str
    phone_number_id: str


class WAContactProfile(_Shape):
    name: str | None = None
    username: str | None = None


class WAContact(_Shape):
    wa_id: str = ""  # the BSUID when Meta omits the number
    user_id: str | None = None
    profile: WAContactProfile | None = None

    @model_validator(mode="before")
    @classmethod
    def _without_phone(cls, data: Any) -> Any:
        return _fall_back(data, "wa_id", "user_id")


class WAText(_Shape):
    body: str


class WAInteractiveReply(_Shape):
    id: str
    title: str | None = None
    description: str | None = None


class WANfmReply(_Shape):
    """`interactive.nfm_reply` of a completed WhatsApp Flow (m-25362555; doc-derived, see
    `whatsapp_nfm_reply_doc.json`). `response_json` is a JSON **string** (the form fields
    plus our `flow_token`); it stays raw here — the consumer parses it defensively."""

    name: str | None = None
    body: str | None = None
    response_json: Any = None


class WAInteractive(_Shape):
    """`interactive.type` is `button_reply`, `list_reply` or `nfm_reply`; exactly one of
    the three objects is present. The `id` inside a button/list reply is the menu edge the
    WA-09 engine follows — it is the one field here that is load-bearing for routing.
    An `nfm_reply` is never menu input (`reply` stays `None` for it)."""

    type: str
    button_reply: WAInteractiveReply | None = None
    list_reply: WAInteractiveReply | None = None
    nfm_reply: WANfmReply | None = None

    @field_validator("nfm_reply", mode="before")
    @classmethod
    def _nfm_object(cls, value: Any) -> Any:
        # A non-object reads as absent: the message still lands (type intact).
        return value if isinstance(value, dict) else None

    @property
    def reply(self) -> WAInteractiveReply | None:
        return self.button_reply or self.list_reply


class WAMedia(_Shape):
    """The media object of an inbound `image` / `audio` / `video` / `document` /
    `sticker` message (webhooks reference, `messages` object; doc-derived, provisional
    like the rest of the inbound half). `id` is the Meta media id — valid ~30 days,
    exchanged for a 5-minute download URL by `GET /{MEDIA_ID}`. `caption` exists on
    image/video/document, `filename` on document; both optional everywhere so a type
    that gains one later still parses."""

    id: str
    mime_type: str | None = None
    sha256: str | None = None
    caption: str | None = None
    filename: str | None = None


def _scalar_text(value: Any) -> str | None:
    """A string field of the cart, whatever type Meta sent: a string as is, a number as
    its text, anything else (an object, a list, a boolean) as absent — never a
    `ValidationError` that would drop every message of the change."""
    if isinstance(value, str):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return None


class WAOrderItem(_Shape):
    """One `order.product_items[]` line (webhooks reference, `messages` › `order`, read
    2026-11-13). Every field is loose on purpose: the reference types `item_price` as an
    Integer but its own example is `7.99`, and one malformed line must never turn the
    whole change into a `contract_violation`: the text fields take any type (`_scalar_text`)
    and the consumer validates each value (`whatsapp.orders.cart_record` skips a line it
    cannot read)."""

    product_retailer_id: str | None = None
    quantity: Any = None
    item_price: Any = None
    currency: str | None = None

    @field_validator("product_retailer_id", "currency", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str | None:
        return _scalar_text(value)


class WAOrder(_Shape):
    """The `order` object of an inbound `type = "order"` message: what a customer sent
    from the business's WhatsApp catalog cart. Meta sends no product name — only the
    catalog's `product_retailer_id`. `text` is the customer's optional note."""

    catalog_id: str | None = None
    text: str | None = None
    product_items: list[WAOrderItem] = Field(default_factory=list)

    @field_validator("catalog_id", "text", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str | None:
        return _scalar_text(value)

    @field_validator("product_items", mode="before")
    @classmethod
    def _only_objects(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, dict)]


# The inbound types whose payload carries a downloadable `WAMedia` under the key of the
# same name.
MEDIA_MESSAGE_TYPES: Final = ("image", "audio", "video", "document", "sticker")


class WAMessage(_Shape):
    """One inbound message. Provisional (see module docstring) — only `id`,
    `timestamp`, `type` are asserted required (`from` falls back to `from_user_id`, then
    ""); everything type-specific is optional
    so an unmodelled type (`location`…) still parses and reaches the sink
    with its `type` intact. The five media types are modelled (`WAMedia`), and the
    catalog cart (`order`, `WAOrder`, m-25018684)."""

    id: str
    from_: str = Field(default="", alias="from")  # the BSUID when Meta omits the number
    from_user_id: str | None = None
    timestamp: str
    type: str
    text: WAText | None = None
    interactive: WAInteractive | None = None
    image: WAMedia | None = None
    audio: WAMedia | None = None
    video: WAMedia | None = None
    document: WAMedia | None = None
    sticker: WAMedia | None = None
    order: WAOrder | None = None

    @model_validator(mode="before")
    @classmethod
    def _without_phone(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("from_"):
            return data
        return _fall_back(data, "from", "from_user_id")

    @field_validator("order", mode="before")
    @classmethod
    def _order_object(cls, value: Any) -> Any:
        # A non-object `order` reads as absent: the message still lands (type intact).
        return value if isinstance(value, dict) else None

    @property
    def media(self) -> WAMedia | None:
        """The media object matching `type` (`None` for a non-media type, or a media
        type whose object Meta left out)."""
        if self.type not in MEDIA_MESSAGE_TYPES:
            return None
        media = getattr(self, self.type)
        return media if isinstance(media, WAMedia) else None


class WAConversationOrigin(_Shape):
    type: str


class WAConversation(_Shape):
    id: str
    origin: WAConversationOrigin | None = None


class WAPricing(_Shape):
    billable: bool | None = None
    pricing_model: str | None = None
    category: str | None = None
    type: str | None = None


class WAError(_Shape):
    code: int | None = None
    title: str | None = None
    message: str | None = None


class WAStatus(_Shape):
    id: str
    status: str
    timestamp: str
    recipient_id: str | None = None  # absent for a BSUID recipient
    recipient_user_id: str | None = None
    conversation: WAConversation | None = None
    pricing: WAPricing | None = None
    errors: list[WAError] = Field(default_factory=list)


class WAMessagesValue(_Shape):
    """The `value` of a `field == "messages"` change. A single notification may carry
    `messages` OR `statuses` (the live one carried only `statuses`); both default to
    empty rather than `None` so consumers iterate without branching."""

    messaging_product: Literal["whatsapp"]
    metadata: WAMetadata
    contacts: list[WAContact] = Field(default_factory=list)
    messages: list[WAMessage] = Field(default_factory=list)
    statuses: list[WAStatus] = Field(default_factory=list)
    errors: list[WAError] = Field(default_factory=list)


def _id_as_str(value: Any) -> Any:
    """Meta sends `message_template_id` as a bare JSON integer in the webhook and as a
    numeric STRING in the Graph API; both become the same `str` here, so a template is
    matched by one spelling everywhere."""
    if isinstance(value, bool):  # bool is an int subclass — never a template id
        return value
    return str(value) if isinstance(value, int) else value


class WARejectionInfo(_Shape):
    reason: str | None = None
    recommendation: str | None = None


class WATemplateOtherInfo(_Shape):
    title: str | None = None
    description: str | None = None


class WATemplateStatusUpdate(_Shape):
    """The `value` of a `message_template_status_update` change (WA-18). Provisional,
    doc-derived (webhooks/reference/message_template_status_update, 2026-10-14).

    `event` is the template's new status (`APPROVED`, `REJECTED`, `PAUSED`, `DISABLED`,
    `PENDING_DELETION`, … — kept as a free string: Meta adds values). `reason` is the
    rejection enum (`NONE` when there is none; `null` when the template is scheduled for
    deletion). The template is keyed by `message_template_id` + the envelope's WABA id
    (`entry.id`) — this value carries no phone number."""

    event: str
    message_template_id: str
    message_template_name: str
    message_template_language: str
    reason: str | None = None
    message_template_category: str | None = None
    rejection_info: WARejectionInfo | None = None
    other_info: WATemplateOtherInfo | None = None
    disable_info: dict[str, Any] | None = None

    @field_validator("message_template_id", mode="before")
    @classmethod
    def _template_id(cls, value: Any) -> Any:
        return _id_as_str(value)


class WATemplateQualityUpdate(_Shape):
    """The `value` of a `message_template_quality_update` change (WA-18). Provisional,
    doc-derived. Scores: `GREEN`, `YELLOW`, `RED`, `UNKNOWN`."""

    previous_quality_score: str | None = None
    new_quality_score: str
    message_template_id: str
    message_template_name: str
    message_template_language: str

    @field_validator("message_template_id", mode="before")
    @classmethod
    def _template_id(cls, value: Any) -> Any:
        return _id_as_str(value)


_PUBLIC_KEY_ERRORS = frozenset(
    {
        "public-key-missing",
        "public-key-signature-verification",
        "public-key-signiture-verification",  # sic, Meta's error table
    }
)


class WAFlowEvent(_Shape):
    """The `value` of a `flows` change (m-25362557). Provisional, doc-derived
    (whatsapp/flows/reference/flowswebhooks, 2026-12-21).

    `event` is `FLOW_STATUS_CHANGE` (with `old_status`/`new_status`; a newly created Flow
    has no `old_status` and `new_status` `DRAFT`), or an alert: `CLIENT_ERROR_RATE`,
    `ENDPOINT_ERROR_RATE`, `ENDPOINT_LATENCY`, `ENDPOINT_AVAILABILITY` (with `alert_state`
    `ACTIVATED`/`DEACTIVATED` and a `threshold`), or `FLOW_VERSION_EXPIRY_WARNING`. Kept as
    free strings: Meta adds values. The Flow is keyed by `flow_id` + the envelope's WABA id;
    of the alert details only `errors[].error_type` is read (`public_key_alert`) and the
    alert's own number (`metric`): percent, or milliseconds for `p90_latency`."""

    event: str
    flow_id: str | None = None
    message: str | None = None
    old_status: str | None = None
    new_status: str | None = None
    alert_state: str | None = None
    threshold: float | None = None
    # `Any`: an unexpected shape here must not make a whole alert off-contract.
    errors: Any = None
    error_rate: Any = None
    p90_latency: Any = None
    availability: Any = None

    @field_validator("flow_id", mode="before")
    @classmethod
    def _flow_id(cls, value: Any) -> Any:
        return _id_as_str(value)

    def metric(self) -> float | None:
        """The alert's own number, None when it is missing or not a number."""
        for value in (self.error_rate, self.p90_latency, self.availability):
            if isinstance(value, int | float) and not isinstance(value, bool):
                return float(value)
        return None

    def recovered(self) -> bool:
        return self.alert_state == "DEACTIVATED"

    def public_key_alert(self) -> bool:
        """Whether an alert just started because phones cannot get or verify the number's
        public key: Meta's fix is to upload it again (m-25379652). [DOC], not seen live: the
        webhook example spells the type `PUBLIC_KEY_MISSING`, the error table
        `public-key-missing`, and the other one with and without a typo."""
        if self.recovered() or not isinstance(self.errors, list):
            return False
        types = {
            str(item.get("error_type")).lower().replace("_", "-")
            for item in self.errors
            if isinstance(item, dict)
        }
        return not types.isdisjoint(_PUBLIC_KEY_ERRORS)


class WAChange(_Shape):
    field: str
    value: dict[str, Any]

    def messages_value(self) -> WAMessagesValue | None:
        """Typed view of `value` iff this is a `messages` change; `None` for every
        other field. A `messages` change whose value does not fit the contract raises
        `ValidationError` — that is a contract break worth surfacing, not a soft `None`."""
        if self.field != FIELD_MESSAGES:
            return None
        return WAMessagesValue.model_validate(self.value)


class WAEntry(_Shape):
    id: str  # the WABA id
    changes: list[WAChange] = Field(default_factory=list)


class WANotification(_Shape):
    object: Literal["whatsapp_business_account"]
    entry: list[WAEntry] = Field(default_factory=list)


def parse_whatsapp_notification(payload: Any) -> WANotification:
    """Validate a decoded webhook body. Raises `pydantic.ValidationError` (a
    `ValueError` subclass) for anything that is not a WhatsApp Business Account
    notification — an Instagram or Page notification mistakenly routed here fails on
    `object`, which is the right place to fail."""
    return WANotification.model_validate(payload)


@dataclass(frozen=True)
class WAChangeSummary:
    """Log/metrics-safe projection of one change: identifiers and enumerations only,
    never message text, never a contact name. This is the ONLY shape the receiver may
    put in a log line (same discipline `CommentsReadError` set for Graph errors)."""

    waba_id: str
    field: str
    phone_number_id: str | None
    message_ids: tuple[str, ...]
    message_types: tuple[str, ...]
    status_ids: tuple[str, ...]
    statuses: tuple[str, ...]
    error_codes: tuple[int, ...]


def summarize_notification(notification: WANotification) -> tuple[WAChangeSummary, ...]:
    """One summary per change. Non-`messages` fields yield a summary with empty
    tuples and `phone_number_id=None`; a `messages` change whose value breaks the
    contract is reported with empty tuples too (and the `ValidationError` swallowed
    here) so one bad change never hides its siblings from the log."""
    out: list[WAChangeSummary] = []
    for entry in notification.entry:
        for change in entry.changes:
            try:
                value = change.messages_value()
            except ValidationError:
                value = None
            if value is None:
                out.append(
                    WAChangeSummary(
                        waba_id=entry.id,
                        field=change.field,
                        phone_number_id=None,
                        message_ids=(),
                        message_types=(),
                        status_ids=(),
                        statuses=(),
                        error_codes=(),
                    )
                )
                continue
            out.append(
                WAChangeSummary(
                    waba_id=entry.id,
                    field=change.field,
                    phone_number_id=value.metadata.phone_number_id,
                    message_ids=tuple(m.id for m in value.messages),
                    message_types=tuple(m.type for m in value.messages),
                    status_ids=tuple(s.id for s in value.statuses),
                    statuses=tuple(s.status for s in value.statuses),
                    error_codes=tuple(
                        e.code
                        for e in (*value.errors, *(err for s in value.statuses for err in s.errors))
                        if e.code is not None
                    ),
                )
            )
    return tuple(out)
