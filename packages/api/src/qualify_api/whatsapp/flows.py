"""WhatsApp Flows (m-25362553, epic m-25362551): the mirror table's record and repository.

Schema: migration 0196 / `models.WhatsAppFlow`. Meta is called FIRST and the row saved
after, like `templates.py`; the Meta client and the service come in the next tickets.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from qualify_api.whatsapp.models import FLOW_STATUSES, WhatsAppFlow


@dataclass(frozen=True)
class FlowRecord:
    id: UUID
    tenant_id: UUID
    waba_id: str
    meta_flow_id: str
    name: str
    category: str
    pipeline_version: str
    status: str = "DRAFT"
    phone_number_row_id: UUID | None = None
    json_version: str | None = None
    flow_json: dict[str, Any] | None = None
    validation_errors: list[Any] = field(default_factory=list)
    created_by_user_id: UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _record(row: WhatsAppFlow) -> FlowRecord:
    return FlowRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        waba_id=row.waba_id,
        meta_flow_id=row.meta_flow_id,
        name=row.name,
        category=row.category,
        pipeline_version=row.pipeline_version,
        status=row.status,
        phone_number_row_id=row.phone_number_row_id,
        json_version=row.json_version,
        flow_json=row.flow_json,
        validation_errors=list(row.validation_errors or []),
        created_by_user_id=row.created_by_user_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class PostgresFlowRepository:
    """`qualify_app` through `tenant_session(tenant_id)` — RLS bounds every statement."""

    def get(self, *, tenant_id: UUID, flow_id: UUID) -> FlowRecord | None:
        with tenant_session(tenant_id) as session:
            row = session.get(WhatsAppFlow, flow_id)
            return _record(row) if row else None

    def list(self, *, tenant_id: UUID, waba_id: str | None = None) -> list[FlowRecord]:
        with tenant_session(tenant_id) as session:
            query = select(WhatsAppFlow).order_by(WhatsAppFlow.name, WhatsAppFlow.id)
            if waba_id is not None:
                query = query.where(WhatsAppFlow.waba_id == waba_id)
            return [_record(r) for r in session.scalars(query)]

    def save(self, record: FlowRecord) -> FlowRecord:
        """Insert, or update the Flow with the same `meta_flow_id` and return the stored row.

        The first save keeps its id, waba, number, creator, `created_at` and status: only
        `set_status` changes the status of an existing row, so a stale copy cannot undo a
        status Meta already changed. A
        `meta_flow_id` owned by another tenant raises (RLS refuses the DO UPDATE) and
        changes nothing.
        """
        values = {
            "name": record.name,
            "category": record.category,
            "json_version": record.json_version,
            "flow_json": record.flow_json,
            "validation_errors": record.validation_errors,
            "pipeline_version": record.pipeline_version,
        }
        stmt = pg_insert(WhatsAppFlow).values(
            id=record.id,
            tenant_id=record.tenant_id,
            waba_id=record.waba_id,
            phone_number_row_id=record.phone_number_row_id,
            meta_flow_id=record.meta_flow_id,
            status=record.status,
            created_by_user_id=record.created_by_user_id,
            **values,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_wa_flow_meta_id",
            set_={**{k: stmt.excluded[k] for k in values}, "updated_at": text("now()")},
        ).returning(WhatsAppFlow)
        with tenant_session(record.tenant_id) as session:
            return _record(session.execute(stmt).scalar_one())

    def set_status(self, *, tenant_id: UUID, flow_id: UUID, status: str) -> bool:
        """Set the status; False when the tenant has no such Flow."""
        if status not in FLOW_STATUSES:
            raise ValueError(f"unknown flow status: {status!r}")
        with tenant_session(tenant_id) as session:
            result = session.execute(
                update(WhatsAppFlow)
                .where(WhatsAppFlow.id == flow_id)
                .values(status=status, updated_at=text("now()"))
            )
            return result.rowcount > 0
