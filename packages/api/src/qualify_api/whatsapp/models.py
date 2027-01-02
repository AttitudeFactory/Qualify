"""ORM models for the WhatsApp module (WA-04 + WA-14 + WA-18/19/20). DDL/RLS/grants are
the job of migrations 0057 (numbers, thread state, outbox), 0058 (menus, versions), 0060
(templates, opt-ins, campaigns, campaign sends), 0218 (menu map positions) and 0221 (menu
drafts); these mirror them for typed access via the sanctioned sessions — same relationship
`inbox/models.py` has to 0004.

Every table carries a denormalized `tenant_id` with a composite FK to its parent
(`social_connections`, `threads`, `whatsapp_phone_numbers` or `whatsapp_menus`, R2
discipline), so a row whose tenant disagrees with its parent is structurally unbuildable.
The conversation itself is NOT here: a WhatsApp chat is a `Thread` with `channel =
'whatsapp'` and its `Message`s, the same inbox tables Instagram DMs use (0057 widened
`ck_thread_channel`).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    text as sql_now,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from qualify_api.tenancy.models import Base

# 0087 (m-24848535) adds `template_reply`: an approved template sent from a chat.
OUTBOX_KINDS: tuple[str, ...] = ("reply", "automation", "campaign_send", "template_reply")
# 0087: the template categories a `template_reply` may carry (authentication never).
TEMPLATE_REPLY_CATEGORIES: tuple[str, ...] = ("utility", "marketing")
OUTBOX_STATUSES: tuple[str, ...] = ("pending", "sending", "sent", "failed", "dead")
DELIVERY_STATUSES: tuple[str, ...] = ("sent", "delivered", "read", "failed")
# 0061: `messages.media_type` (CHECK `ck_message_media_type`; the ORM copy lives on
# `inbox.models.Message`). `other` absorbs every inbound type not listed.
MEDIA_TYPE_OTHER = "other"
MEDIA_TYPES: tuple[str, ...] = (
    "image",
    "audio",
    "video",
    "document",
    "sticker",
    "location",
    "contacts",
    "interactive",
    "button",
    "order",
    MEDIA_TYPE_OTHER,
)
# The subset whose bytes can be downloaded from Meta (`WAMedia` carries an id).
DOWNLOADABLE_MEDIA_TYPES: tuple[str, ...] = ("image", "audio", "video", "document", "sticker")
# 0060 (WA-18/19/20).
TEMPLATE_CATEGORIES: tuple[str, ...] = ("marketing", "utility", "authentication")
# 0196 (m-25362553): the Flow statuses Meta reports, uppercase verbatim.
FLOW_STATUSES: tuple[str, ...] = ("DRAFT", "PUBLISHED", "DEPRECATED", "THROTTLED", "BLOCKED")
OPT_IN_SOURCES: tuple[str, ...] = ("lead_form", "menu", "import", "manual")
CAMPAIGN_STATUSES: tuple[str, ...] = (
    "draft",
    "scheduled",
    "running",
    "paused",
    "done",
    "cancelled",
)
CAMPAIGN_SEND_STATUSES: tuple[str, ...] = (
    "pending",
    "queued",
    "sent",
    "delivered",
    "read",
    "failed",
    "skipped",
)


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class WhatsAppPhoneNumber(Base):
    """One WhatsApp Business phone number connected to Qualify.

    `phone_number_id` is Meta's global identifier and the key the webhook resolves the
    owning tenant by — UNIQUE across the table, not per tenant. The Graph metadata columns
    are stored verbatim and nullable (WA-05 reads them at connect time and on re-run;
    `last_synced_at` says when). `automation` is the conversational-automation object as
    published to Meta, so the editor can diff against it.
    """

    __tablename__ = "whatsapp_phone_numbers"
    __table_args__ = (
        UniqueConstraint("phone_number_id", name="uq_wa_phone_number_id"),
        # Target of `whatsapp_menus`' composite FK (added by 0058).
        UniqueConstraint("id", "tenant_id", name="uq_wa_phone_id_tenant"),
        ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["social_connections.id", "social_connections.tenant_id"],
            name="fk_wa_phone_conn_tenant",
        ),
        # 0220 (m-25460500): the owner's closed notice.
        CheckConstraint(
            "closed_notice_text IS NULL OR (btrim(closed_notice_text) <> ''"
            " AND char_length(closed_notice_text) <= 500)",
            name="ck_wa_phone_closed_notice_text",
        ),
        Index("ix_wa_phone_tenant", "tenant_id"),
        Index("ix_wa_phone_connection", "connection_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("brands.id"), nullable=True
    )
    connection_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    waba_id: Mapped[str] = mapped_column(Text, nullable=False)
    phone_number_id: Mapped[str] = mapped_column(Text, nullable=False)
    display_phone_number: Mapped[str] = mapped_column(Text, nullable=False)
    verified_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    name_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    quality_rating: Mapped[str | None] = mapped_column(Text, nullable=True)
    messaging_limit_tier: Mapped[str | None] = mapped_column(Text, nullable=True)
    platform_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    automation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_now("'{}'::jsonb")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    # 0140 (m-24945889): the number's map point for «Cómo llegar» (owner input).
    location_latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    location_longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    location_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 0220 (m-25460500): what the number answers while the business is closed
    # (`whatsapp.closed_hours`, owner input). NULL text = the default one.
    closed_notice_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_now("false")
    )
    closed_notice_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_takes_orders: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_now("true")
    )
    closed_notice_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_notice_updated_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class WhatsAppThreadState(Base):
    """The automation cursor of ONE WhatsApp thread (`thread_id` is the PK): which menu
    version and node the conversation sits on, the order being built (`context`) and
    whether a person took over (`automation_paused_at` / `paused_by_user_id`).

    `menu_version_id` → `whatsapp_menu_versions` (composite with `tenant_id`, 0058).
    `attempts` is the engine's `ThreadMenuState.attempts`: consecutive unknown inputs on
    the current node, reset on every successful step.
    """

    __tablename__ = "whatsapp_thread_state"
    __table_args__ = (
        ForeignKeyConstraint(
            ["thread_id", "tenant_id"],
            ["threads.id", "threads.tenant_id"],
            name="fk_wa_thread_state_thread_tenant",
        ),
        ForeignKeyConstraint(
            ["menu_version_id", "tenant_id"],
            ["whatsapp_menu_versions.id", "whatsapp_menu_versions.tenant_id"],
            name="fk_wa_thread_state_menu_version_tenant",
        ),
        CheckConstraint("attempts >= 0", name="ck_wa_thread_state_attempts"),
        Index("ix_wa_thread_state_tenant", "tenant_id"),
    )

    thread_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    menu_version_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    node_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_now("'{}'::jsonb")
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    automation_paused_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    paused_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)


class WhatsAppOutboxItem(Base):
    """One message Qualify intends to send: the already-built body of
    `POST /{phone_number_id}/messages` (`payload`) plus the queue columns the sender
    (WA-08) claims by `(status, next_attempt_at)` with `FOR UPDATE SKIP LOCKED`.

    `thread_id` is nullable: a `campaign_send` may open a conversation that has no thread
    yet; a `reply` always has one. `wamid` is Meta's id once accepted — the key the
    `statuses[]` webhook later updates `messages.delivery_status` by.
    """

    __tablename__ = "whatsapp_outbox"
    __table_args__ = (
        # Target of `whatsapp_campaign_sends`' composite FK (added by 0060).
        UniqueConstraint("id", "tenant_id", name="uq_wa_outbox_id_tenant"),
        ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["social_connections.id", "social_connections.tenant_id"],
            name="fk_wa_outbox_conn_tenant",
        ),
        ForeignKeyConstraint(
            ["thread_id", "tenant_id"],
            ["threads.id", "threads.tenant_id"],
            name="fk_wa_outbox_thread_tenant",
        ),
        CheckConstraint(f"kind IN ({_sql_list(OUTBOX_KINDS)})", name="ck_wa_outbox_kind"),
        CheckConstraint(f"status IN ({_sql_list(OUTBOX_STATUSES)})", name="ck_wa_outbox_status"),
        CheckConstraint("attempts >= 0", name="ck_wa_outbox_attempts"),
        # 0087 (m-24848535): the template reply's shape and its idempotency key.
        CheckConstraint(
            "template_category IS NULL OR template_category IN ('utility', 'marketing')",
            name="ck_wa_outbox_template_category",
        ),
        CheckConstraint(
            "kind <> 'template_reply' OR (thread_id IS NOT NULL AND request_key IS NOT NULL"
            " AND template_id IS NOT NULL AND template_category IS NOT NULL)",
            name="ck_wa_outbox_template_reply",
        ),
        CheckConstraint(
            "request_key IS NULL OR length(btrim(request_key)) > 0",
            name="ck_wa_outbox_request_key_not_blank",
        ),
        UniqueConstraint("tenant_id", "request_key", name="uq_wa_outbox_request_key"),
        # 0123 (m-24945888): what a chat send carries (`whatsapp.attachments`).
        CheckConstraint(
            "attachment IS NULL OR jsonb_typeof(attachment) = 'object'",
            name="ck_wa_outbox_attachment_object",
        ),
        Index(
            "ix_wa_outbox_attachment_draft",
            sql_now("(attachment->>'draft_id')"),
            postgresql_where=sql_now("attachment ? 'draft_id'"),
        ),
        Index("ix_wa_outbox_tenant", "tenant_id"),
        Index("ix_wa_outbox_claim", "status", "next_attempt_at"),
        Index(
            "ix_wa_outbox_thread",
            "thread_id",
            "created_at",
            postgresql_where=sql_now("thread_id IS NOT NULL"),
        ),
        # 0220 (m-25460500): one closed notice per chat and closed period.
        CheckConstraint(
            "closed_since IS NULL OR (kind = 'automation' AND thread_id IS NOT NULL)",
            name="ck_wa_outbox_closed_since",
        ),
        Index(
            "uq_wa_outbox_closed_notice",
            "thread_id",
            "closed_since",
            unique=True,
            postgresql_where=sql_now("closed_since IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    connection_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    thread_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wamid: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 0087 (m-24848535) — only a `template_reply` fills these.
    request_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    template_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    template_category: Mapped[str | None] = mapped_column(Text, nullable=True)
    preview_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 0123 (m-24945888): provenance of a product / piece / menu / photo sent from a chat,
    # the R2 copy of its bytes and, once uploaded, Meta's media id (`attachments.py`).
    # `none_as_null`: Python None is SQL NULL, not JSON `null` (the 0123 CHECK refuses it).
    attachment: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    # 0172 (m-25049598): the order rows were queued in — the sender's tie-break after
    # `created_at`, which every row of one transaction shares (`now()`). `GENERATED
    # ALWAYS`: the database assigns it, the ORM never writes it.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    # 0220 (m-25460500): only the closed notice has it — when the closed period it was
    # sent for began. It is the once-per-period mark, and what tells the inbox that this
    # row answered nothing (`inbox.awaiting`).
    closed_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WhatsAppMenu(Base):
    """One menu a business authors for ONE of its WhatsApp numbers (0058, WA-14).

    `published_version_id` is the version the number answers with — a composite FK
    `(published_version_id, id)` → `whatsapp_menu_versions (id, menu_id)`, so a menu can
    only publish one of its OWN versions. At most one menu per number is published at a
    time (`uq_wa_menu_phone_published`): the handler's "menu of this number" lookup is
    deterministic. `is_paused` stops the automation for the whole number without
    unpublishing; the per-thread pause lives in `WhatsAppThreadState`. `archived_at`
    (0148) is «Eliminar»: an archived menu is unpublished and out of the editor.
    """

    __tablename__ = "whatsapp_menus"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_wa_menu_id_tenant"),
        ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_menu_phone_tenant",
        ),
        ForeignKeyConstraint(
            ["published_version_id", "id"],
            ["whatsapp_menu_versions.id", "whatsapp_menu_versions.menu_id"],
            name="fk_wa_menu_published_version",
            use_alter=True,
        ),
        CheckConstraint("length(btrim(name)) > 0", name="ck_wa_menu_name_not_blank"),
        # 0148 (m-24986800): an archived menu is never the number's live menu.
        CheckConstraint(
            "archived_at IS NULL OR published_version_id IS NULL",
            name="ck_wa_menu_archived_unpublished",
        ),
        Index("ix_wa_menu_tenant", "tenant_id"),
        Index("ix_wa_menu_phone", "phone_number_row_id"),
        Index(
            "uq_wa_menu_phone_name",
            "tenant_id",
            "phone_number_row_id",
            sql_now("lower(name)"),
            unique=True,
            postgresql_where=sql_now("archived_at IS NULL"),
        ),
        Index(
            "uq_wa_menu_phone_published",
            "phone_number_row_id",
            unique=True,
            postgresql_where=sql_now("published_version_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("brands.id"), nullable=True
    )
    phone_number_row_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    published_version_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    is_paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_now("false")
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    # 0148 (m-24986800): «Eliminar» archives — set once, the row and its versions stay.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WhatsAppMenuVersion(Base):
    """One immutable snapshot of a menu: the validated `MenuDefinition.model_dump()` in
    `definition` and the `ENGINE_VERSION` it was validated against (provenance). `version`
    counts per menu. Only the publication stamp (`published_at`, `published_by_user_id`)
    may change after INSERT — a column-level grant, not a convention — and no role may
    delete a version: a thread may still sit on it. `ai_model_id` and `ai_prompt_version`
    (0219, m-25434965) are those of the last AI change it holds, both or neither.
    """

    __tablename__ = "whatsapp_menu_versions"
    __table_args__ = (
        UniqueConstraint("menu_id", "version", name="uq_wa_menu_version"),
        UniqueConstraint("id", "tenant_id", name="uq_wa_menu_version_id_tenant"),
        UniqueConstraint("id", "menu_id", name="uq_wa_menu_version_id_menu"),
        ForeignKeyConstraint(
            ["menu_id", "tenant_id"],
            ["whatsapp_menus.id", "whatsapp_menus.tenant_id"],
            name="fk_wa_menu_version_menu_tenant",
        ),
        CheckConstraint("version > 0", name="ck_wa_menu_version_positive"),
        CheckConstraint(
            "(ai_model_id IS NULL AND ai_prompt_version IS NULL) "
            "OR (length(ai_model_id) > 0 AND length(ai_prompt_version) > 0 "
            "AND ai_model_id IS NOT NULL AND ai_prompt_version IS NOT NULL)",
            name="ck_wa_menu_version_ai",
        ),
        Index("ix_wa_menu_version_tenant", "tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    menu_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    engine_version: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    ai_model_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)


class WhatsAppMenuStepPosition(Base):
    """Where a person put one step of the menu map (0218, m-25434838). Per menu, not per
    version, and never read by the process that answers customers. `step_id` may name a step
    that is only in a draft or that no longer exists.
    """

    __tablename__ = "whatsapp_menu_step_positions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["menu_id", "tenant_id"],
            ["whatsapp_menus.id", "whatsapp_menus.tenant_id"],
            name="fk_wa_menu_step_position_menu_tenant",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "length(step_id) BETWEEN 1 AND 64", name="ck_wa_menu_step_position_step_id"
        ),
    )

    menu_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    step_id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    x: Mapped[int] = mapped_column(Integer, nullable=False)
    y: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )


class WhatsAppMenuDraft(Base):
    """What the owner is still writing in one menu (0221): the editor's form as typed, never
    read by the process that answers customers. `form` is NULL when nothing is pending: the
    row is emptied, never deleted, so `revision` only goes up.
    """

    __tablename__ = "whatsapp_menu_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["menu_id", "tenant_id"],
            ["whatsapp_menus.id", "whatsapp_menus.tenant_id"],
            name="fk_wa_menu_draft_menu_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["from_version_id", "menu_id"],
            ["whatsapp_menu_versions.id", "whatsapp_menu_versions.menu_id"],
            name="fk_wa_menu_draft_from_version",
        ),
        CheckConstraint("jsonb_typeof(form) = 'object'", name="ck_wa_menu_draft_form_object"),
        CheckConstraint("octet_length(form::text) <= 1048576", name="ck_wa_menu_draft_form_size"),
        CheckConstraint("form_version > 0", name="ck_wa_menu_draft_form_version"),
        CheckConstraint("base_version >= 0", name="ck_wa_menu_draft_base_version"),
        CheckConstraint("revision > 0", name="ck_wa_menu_draft_revision"),
        CheckConstraint(
            "(ai_model_id IS NULL AND ai_prompt_version IS NULL) "
            "OR (length(ai_model_id) > 0 AND length(ai_prompt_version) > 0 "
            "AND ai_model_id IS NOT NULL AND ai_prompt_version IS NOT NULL)",
            name="ck_wa_menu_draft_ai",
        ),
    )

    menu_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    form: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    form_version: Mapped[int] = mapped_column(Integer, nullable=False)
    base_version: Mapped[int] = mapped_column(Integer, nullable=False)
    from_version_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    ai_model_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )


class WhatsAppTemplate(Base):
    """The mirror of one message template of a WABA (0060, WA-18).

    Natural key `(tenant_id, waba_id, name, language)`. `status`/`quality` are Meta's
    strings verbatim (no CHECK: Meta adds statuses without notice); `category` is one of
    `TEMPLATE_CATEGORIES` (lowercase — Meta's uppercase is normalized on the way in).
    `meta_template_id` is NULL until Meta answers the create call or a sync finds it.
    """

    __tablename__ = "whatsapp_templates"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "waba_id", "name", "language", name="uq_wa_template_natural_key"
        ),
        UniqueConstraint("id", "tenant_id", name="uq_wa_template_id_tenant"),
        ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_template_phone_tenant",
        ),
        CheckConstraint(
            f"category IN ({_sql_list(TEMPLATE_CATEGORIES)})", name="ck_wa_template_category"
        ),
        CheckConstraint("length(btrim(name)) > 0", name="ck_wa_template_name_not_blank"),
        Index("ix_wa_template_tenant", "tenant_id"),
        Index(
            "ix_wa_template_meta_id",
            "waba_id",
            "meta_template_id",
            postgresql_where=sql_now("meta_template_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    waba_id: Mapped[str] = mapped_column(Text, nullable=False)
    phone_number_row_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    meta_template_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    quality: Mapped[str | None] = mapped_column(Text, nullable=True)
    components: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_now("'[]'::jsonb")
    )
    rejected_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)


class WhatsAppFlow(Base):
    """The mirror of one WhatsApp Flow of a WABA (0196, m-25362553).

    `meta_flow_id` is UNIQUE globally: Meta is called first, then the row is saved.
    `flow_json` is the JSON last uploaded to Meta (the published one once `status` leaves
    `DRAFT`) and `json_version` its version; both set or both NULL. `category` is Meta's
    enum verbatim (not a closed CHECK); `status` is one of `FLOW_STATUSES`.
    """

    __tablename__ = "whatsapp_flows"
    __table_args__ = (
        UniqueConstraint("meta_flow_id", name="uq_wa_flow_meta_id"),
        ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_phone_tenant",
        ),
        CheckConstraint("length(btrim(name)) > 0", name="ck_wa_flow_name_not_blank"),
        CheckConstraint("length(btrim(waba_id)) > 0", name="ck_wa_flow_waba_not_blank"),
        CheckConstraint("length(btrim(meta_flow_id)) > 0", name="ck_wa_flow_meta_id_not_blank"),
        CheckConstraint("length(btrim(category)) > 0", name="ck_wa_flow_category_not_blank"),
        CheckConstraint(
            "length(btrim(pipeline_version)) > 0", name="ck_wa_flow_pipeline_not_blank"
        ),
        CheckConstraint(f"status IN ({_sql_list(FLOW_STATUSES)})", name="ck_wa_flow_status"),
        CheckConstraint(
            "(flow_json IS NULL) = (json_version IS NULL)", name="ck_wa_flow_json_pair"
        ),
        CheckConstraint(
            "status = 'DRAFT' OR flow_json IS NOT NULL", name="ck_wa_flow_published_json"
        ),
        CheckConstraint(
            "flow_json IS NULL OR jsonb_typeof(flow_json) = 'object'", name="ck_wa_flow_json_object"
        ),
        CheckConstraint(
            "jsonb_typeof(validation_errors) = 'array'", name="ck_wa_flow_errors_array"
        ),
        # 0203 (m-25379645): the order form behind the Flow.
        UniqueConstraint("id", "tenant_id", name="uq_wa_flow_id_tenant"),
        ForeignKeyConstraint(
            ["replaced_by_flow_id", "tenant_id"],
            ["whatsapp_flows.id", "whatsapp_flows.tenant_id"],
            name="fk_wa_flow_replaced_by_tenant",
        ),
        CheckConstraint(
            "(spec IS NULL) = (spec_hash IS NULL) AND (spec IS NULL) = (spec_version IS NULL)",
            name="ck_wa_flow_spec_triple",
        ),
        CheckConstraint(
            "spec IS NULL OR jsonb_typeof(spec) = 'object'", name="ck_wa_flow_spec_object"
        ),
        CheckConstraint(
            "(replaced_by_flow_id IS NULL) = (replaced_at IS NULL)",
            name="ck_wa_flow_replaced_pair",
        ),
        CheckConstraint("endpoint_mode IN ('none', 'live')", name="ck_wa_flow_endpoint_mode"),
        Index("ix_wa_flow_tenant", "tenant_id"),
        Index(
            "uq_wa_flow_phone_spec",
            "phone_number_row_id",
            "waba_id",
            "spec_hash",
            unique=True,
            postgresql_where=sql_now("status <> 'DEPRECATED'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    waba_id: Mapped[str] = mapped_column(Text, nullable=False)
    phone_number_row_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    meta_flow_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql_now("'DRAFT'"))
    json_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    # `none_as_null`: Python None is SQL NULL, not JSON `null` (ck_wa_flow_json_object).
    flow_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    validation_errors: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_now("'[]'::jsonb")
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    pipeline_version: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    spec: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    spec_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    spec_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    replaced_by_flow_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    endpoint_mode: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sql_now("'none'")
    )


class WhatsAppFlowDraft(Base):
    """The order form the owner is editing, one per number (0210, m-25379649). Never sent to
    Meta from here; `revision` goes up by one per save."""

    __tablename__ = "whatsapp_flow_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_draft_phone_tenant",
        ),
        CheckConstraint("jsonb_typeof(draft) = 'object'", name="ck_wa_flow_draft_object"),
        CheckConstraint("revision > 0", name="ck_wa_flow_draft_revision"),
        Index("ix_whatsapp_flow_drafts_tenant", "tenant_id"),
    )

    phone_number_row_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    draft: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )


class WhatsAppFlowTest(Base):
    """A number's current «Probar en mi teléfono» (0210, m-25379649): the single-use `code`
    the owner's message carries and, once the webhook spent it, the chat that sent it."""

    __tablename__ = "whatsapp_flow_tests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_flow_test_phone_tenant",
        ),
        ForeignKeyConstraint(
            ["flow_id", "tenant_id"],
            ["whatsapp_flows.id", "whatsapp_flows.tenant_id"],
            name="fk_wa_flow_test_flow_tenant",
        ),
        ForeignKeyConstraint(
            ["thread_id", "tenant_id"],
            ["threads.id", "threads.tenant_id"],
            name="fk_wa_flow_test_thread_tenant",
        ),
        CheckConstraint("length(code) >= 10", name="ck_wa_flow_test_code_length"),
        CheckConstraint(
            "(used_at IS NULL) = (thread_id IS NULL)", name="ck_wa_flow_test_used_pair"
        ),
        Index("ix_whatsapp_flow_tests_tenant", "tenant_id"),
    )

    phone_number_row_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    flow_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    thread_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )


class WhatsAppOptIn(Base):
    """One consent to receive a tenant's WhatsApp messages (0060, WA-19).

    One row per `(tenant_id, phone_e164)`. A revocation sets `revoked_at` and keeps the
    row: it is the evidence the audience must exclude that phone. `consent_text` is the
    text the person agreed to, stored with the row.
    """

    __tablename__ = "whatsapp_opt_ins"
    __table_args__ = (
        UniqueConstraint("tenant_id", "phone_e164", name="uq_wa_opt_in_tenant_phone"),
        CheckConstraint(f"source IN ({_sql_list(OPT_IN_SOURCES)})", name="ck_wa_opt_in_source"),
        CheckConstraint(r"phone_e164 ~ '^\+[1-9][0-9]{7,14}$'", name="ck_wa_opt_in_phone_e164"),
        CheckConstraint(
            "length(btrim(consent_text)) > 0", name="ck_wa_opt_in_consent_text_not_blank"
        ),
        Index("ix_wa_opt_in_tenant", "tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("brands.id"), nullable=True
    )
    phone_e164: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    consent_text: Mapped[str] = mapped_column(Text, nullable=False)
    consent_policy_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    proof: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class WhatsAppCampaign(Base):
    """One marketing send from one number with one template (0060, WA-20).

    `audience_filter` is evaluated against live opt-ins at launch; `send_components` is
    the `components` array of the template send body (its parameters), passed verbatim to
    `client.build_template_body`; `max_per_minute` paces the outbox rows it enqueues.
    """

    __tablename__ = "whatsapp_campaigns"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_wa_campaign_id_tenant"),
        ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["social_connections.id", "social_connections.tenant_id"],
            name="fk_wa_campaign_conn_tenant",
        ),
        ForeignKeyConstraint(
            ["template_id", "tenant_id"],
            ["whatsapp_templates.id", "whatsapp_templates.tenant_id"],
            name="fk_wa_campaign_template_tenant",
        ),
        CheckConstraint(
            f"status IN ({_sql_list(CAMPAIGN_STATUSES)})", name="ck_wa_campaign_status"
        ),
        CheckConstraint("max_per_minute BETWEEN 1 AND 1000", name="ck_wa_campaign_max_per_minute"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_wa_campaign_name_not_blank"),
        Index("ix_wa_campaign_tenant", "tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("brands.id"), nullable=True
    )
    connection_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    template_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    audience_filter: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_now("'{}'::jsonb")
    )
    send_components: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=sql_now("'[]'::jsonb")
    )
    max_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, server_default="30")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)


class WhatsAppCampaignSend(Base):
    """One recipient of one campaign (0060, WA-20). UNIQUE `(campaign_id, phone_e164)`:
    relaunching never sends twice. `wamid` and the `sent`/`failed`/`skipped` settle are
    mirrored from the outbox row by the trigger `wa_outbox_campaign_mirror`; receipts
    (`delivered`/`read`/`failed`, `price_category`) arrive by `wamid` from the webhook."""

    __tablename__ = "whatsapp_campaign_sends"
    __table_args__ = (
        UniqueConstraint("campaign_id", "phone_e164", name="uq_wa_campaign_send_phone"),
        ForeignKeyConstraint(
            ["campaign_id", "tenant_id"],
            ["whatsapp_campaigns.id", "whatsapp_campaigns.tenant_id"],
            name="fk_wa_campaign_send_campaign_tenant",
        ),
        ForeignKeyConstraint(
            ["outbox_id", "tenant_id"],
            ["whatsapp_outbox.id", "whatsapp_outbox.tenant_id"],
            name="fk_wa_campaign_send_outbox_tenant",
        ),
        CheckConstraint(
            f"status IN ({_sql_list(CAMPAIGN_SEND_STATUSES)})", name="ck_wa_campaign_send_status"
        ),
        CheckConstraint(
            "cost_estimate IS NULL OR cost_estimate >= 0", name="ck_wa_campaign_send_cost"
        ),
        Index("ix_wa_campaign_send_tenant", "tenant_id"),
        Index("ix_wa_campaign_send_campaign_status", "campaign_id", "status"),
        Index("ix_wa_campaign_send_wamid", "wamid", postgresql_where=sql_now("wamid IS NOT NULL")),
        Index(
            "ix_wa_campaign_send_outbox",
            "outbox_id",
            postgresql_where=sql_now("outbox_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    campaign_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    phone_e164: Mapped[str] = mapped_column(Text, nullable=False)
    outbox_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    wamid: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_category: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_estimate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(server_default=sql_now("now()"), nullable=False)


class BrandPaymentMethod(Base):
    """How a business takes payment (0135, m-24955648): name, currency, the customer's
    instructions (the QR's caption) and the QR image in R2. One list feeds the automatic
    menu and the chat picker (`whatsapp.payments`). Records no payment: the owner or the
    cashier confirms those by hand."""

    __tablename__ = "brand_payment_methods"
    __table_args__ = (
        ForeignKeyConstraint(
            ["brand_id", "tenant_id"],
            ["brands.id", "brands.tenant_id"],
            name="fk_brand_payment_methods_brand_tenant",
            ondelete="CASCADE",
        ),
        UniqueConstraint("brand_id", "name_key", name="uq_brand_payment_methods_key"),
        CheckConstraint(
            "NOT active OR pay_on_delivery OR btrim(instructions) <> '' "
            "OR qr_media_key IS NOT NULL",
            name="ck_brand_payment_methods_active_has_content",
        ),
        CheckConstraint("source IN ('manual', 'import')", name="ck_brand_payment_methods_source"),
        Index("ix_brand_payment_methods_tenant", "tenant_id"),
        Index("ix_brand_payment_methods_brand", "brand_id", "position"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_key: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    instructions: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    qr_media_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql_now("false"))
    pay_on_delivery: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_now("false")
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    external_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="manual")
    created_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    updated_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )


class WhatsAppWeeklyPromotion(Base):
    """The business's «Promoción de la semana» (0140, m-24945889): at most one piece per
    brand; held by the ADR 39 retention while marked. Owner input, no expiry."""

    __tablename__ = "whatsapp_weekly_promotions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["brand_id", "tenant_id"],
            ["brands.id", "brands.tenant_id"],
            name="fk_wa_weekly_promotion_brand_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "draft_id"],
            ["content_drafts.tenant_id", "content_drafts.id"],
            name="fk_wa_weekly_promotion_draft_tenant",
            ondelete="CASCADE",
        ),
        UniqueConstraint("brand_id", name="uq_wa_weekly_promotion_brand"),
        Index("ix_wa_weekly_promotion_tenant", "tenant_id"),
        Index("ix_wa_weekly_promotion_draft", "draft_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    draft_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    marked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    marked_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class BrandSeasonalMedia(Base):
    """A business's sticker or short video for a season (0145, m-24976891): provenance =
    `source_kind`/`source_ref` + `recipe` + `pipeline_version`; one per (brand, season,
    recipe, source). The file lives under `seasonal/{tenant}/{brand}/{season}/`, outside
    the ADR 39 purge. Only `approved` rows of an unarchived season reach the chat."""

    __tablename__ = "brand_seasonal_media"
    __table_args__ = (
        ForeignKeyConstraint(
            ["brand_id", "tenant_id"],
            ["brands.id", "brands.tenant_id"],
            name="fk_brand_seasonal_media_brand_tenant",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "brand_id", "season_key", "recipe", "source_ref", name="uq_brand_seasonal_media_slot"
        ),
        Index("ix_brand_seasonal_media_tenant", "tenant_id"),
        Index("ix_brand_seasonal_media_brand", "brand_id", "season_key", "status"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    season_key: Mapped[str] = mapped_column(Text, nullable=False)
    season_label: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    recipe: Mapped[str] = mapped_column(Text, nullable=False)
    source_kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False)
    object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    fail_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_version: Mapped[str] = mapped_column(Text, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, server_default="0")
    created_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- 0158 (m-25017356, ADR 48): the WhatsApp catalog upload -------------------------------

CATALOG_SOURCES: tuple[str, ...] = ("qualify", "manual")
CATALOG_ACCESS_STATES: tuple[str, ...] = ("ok", "missing_permission", "auth_error")
CATALOG_ITEM_STATES: tuple[str, ...] = ("queued", "uploading", "synced", "error", "deleted")
CATALOG_ITEM_ERRORS: tuple[str, ...] = (
    "meta_rejected",
    "meta_unconfirmed",
    "no_permission",
    "send_failed",
)
CATALOG_RUN_TRIGGERS: tuple[str, ...] = ("upload_one", "resync_one", "sync_all")
CATALOG_RUN_STATUSES: tuple[str, ...] = (
    "pending",
    "sending",
    "sent",
    "finished",
    "partial",
    "failed",
)


class WhatsAppCatalog(Base):
    """The Commerce Manager catalog connected by hand to a brand's WABA and registered by
    `qualify_api.whatsapp.catalog_sync.connect` (0158, ADR 48 §3). One per WABA and one
    per brand. `access_state` is set by the worker when Meta refuses the token."""

    __tablename__ = "whatsapp_catalogs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["brand_id", "tenant_id"],
            ["brands.id", "brands.tenant_id"],
            name="fk_wa_catalog_brand_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["phone_number_row_id", "tenant_id"],
            ["whatsapp_phone_numbers.id", "whatsapp_phone_numbers.tenant_id"],
            name="fk_wa_catalog_phone_tenant",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_wa_catalog_id_tenant"),
        UniqueConstraint("waba_id", name="uq_wa_catalog_waba"),
        UniqueConstraint("brand_id", name="uq_wa_catalog_brand"),
        CheckConstraint(
            "link_url IS NULL OR link_url LIKE 'https://%'", name="ck_wa_catalog_link_url"
        ),
        CheckConstraint("source IN ('qualify', 'manual')", name="ck_wa_catalog_source"),
        CheckConstraint(
            "access_state IN ('ok', 'missing_permission', 'auth_error')",
            name="ck_wa_catalog_access_state",
        ),
        Index("ix_wa_catalog_tenant", "tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    brand_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    phone_number_row_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    waba_id: Mapped[str] = mapped_column(Text, nullable=False)
    catalog_id: Mapped[str] = mapped_column(Text, nullable=False)
    link_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    access_state: Mapped[str] = mapped_column(Text, nullable=False, server_default="ok")
    access_checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    connected_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )


class WhatsAppCatalogSyncRun(Base):
    """One `items_batch` call (0158): the outbox the worker drains. `request_key` makes a
    repeated request a no-op; the rows are never deleted by the app (provenance)."""

    __tablename__ = "whatsapp_catalog_sync_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["catalog_row_id", "tenant_id"],
            ["whatsapp_catalogs.id", "whatsapp_catalogs.tenant_id"],
            name="fk_wa_catalog_run_catalog_tenant",
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_wa_catalog_run_id_tenant"),
        UniqueConstraint("tenant_id", "request_key", name="uq_wa_catalog_run_request_key"),
        Index("ix_wa_catalog_run_tenant", "tenant_id"),
        Index(
            "ix_wa_catalog_run_claim",
            "next_attempt_at",
            postgresql_where=sql_now("status IN ('pending', 'sending', 'sent')"),
        ),
        Index("ix_wa_catalog_run_hourly", "catalog_row_id", "sent_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    catalog_row_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    request_key: Mapped[str] = mapped_column(Text, nullable=False)
    trigger: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    item_ids: Mapped[list[UUID]] = mapped_column(ARRAY(PGUUID(as_uuid=True)), nullable=False)
    upserts: Mapped[int] = mapped_column(Integer, nullable=False)
    deletes: Mapped[int] = mapped_column(Integer, nullable=False)
    items_failed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    handle: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_error_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requested_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pipeline_version: Mapped[str] = mapped_column(Text, nullable=False)


class WhatsAppCatalogItem(Base):
    """One product ever sent to the catalog (0158). `retailer_id` is fixed at the first
    send and never recalculated (`qualify_app` cannot UPDATE it); `product_id` goes NULL
    when the product is deleted, so the item can still be deleted in Meta."""

    __tablename__ = "whatsapp_catalog_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["catalog_row_id", "tenant_id"],
            ["whatsapp_catalogs.id", "whatsapp_catalogs.tenant_id"],
            name="fk_wa_catalog_item_catalog_tenant",
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "tenant_id", name="uq_wa_catalog_item_id_tenant"),
        UniqueConstraint("catalog_row_id", "retailer_id", name="uq_wa_catalog_item_retailer"),
        Index(
            "uq_wa_catalog_item_product",
            "catalog_row_id",
            "product_id",
            unique=True,
            postgresql_where=sql_now("product_id IS NOT NULL"),
        ),
        Index("ix_wa_catalog_item_tenant", "tenant_id"),
        Index("ix_wa_catalog_item_last_run", "last_run_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=sql_now("gen_random_uuid()")
    )
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    catalog_row_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("brand_products.id", ondelete="SET NULL"), nullable=True
    )
    retailer_id: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    pending_op: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_pushed_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_error_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sync_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_run_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("whatsapp_catalog_sync_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    pipeline_version: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_now("now()"), nullable=False
    )
