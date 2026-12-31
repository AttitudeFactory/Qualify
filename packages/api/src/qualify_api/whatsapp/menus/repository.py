"""Persistence for WhatsApp menus (WA-14, persistence half; migration 0058).

A Protocol plus two implementations — Postgres through the sanctioned doors, memory for
tests — so the WA-16 editor and the WA-07 handler are testable without a database while
the real writes still go through `tenant_session` (RLS-scoped, `qualify_app`).

Two doors, on purpose:

- **Everything the editor does** (`create_menu`, `save_version`, `publish_version`,
  `set_paused`, the reads) runs as `qualify_app` under `tenant_session(tenant_id)`.
- **`load_published_menu_for_phone`** runs as `qualify_webhook_worker` under
  `webhook_worker_session()` — the processor is tenant-blind when a message arrives and
  resolves the number first (0057's docstring). The worker holds SELECT on exactly the
  columns this query reads (0058's table), so the statement is a core `select` of those
  columns, never `select(WhatsAppMenu)`.

Invariants that live HERE because they are properties of the write itself:

- **Versions are immutable and validated.** `save_version` accepts a `MenuDefinition`
  or its JSON and stores `model_dump(mode="json")` plus the `ENGINE_VERSION` it was
  validated against; an invalid definition raises `pydantic.ValidationError` and writes
  nothing. Numbering is `max(version) + 1` under a row lock on the menu, so two editors
  saving at once never get two 3s (and `uq_wa_menu_version` would refuse the second
  anyway).
- **No save over unseen work (m-25434820).** `save_version` takes `expected_latest`, the
  newest version number the person had seen, and compares it under that same lock: another
  one raises `MenuVersionConflict` and writes nothing. Saving again exactly what the newest
  version holds returns that version (the retry of a save whose answer was lost). `None`
  means the caller has nothing to compare and appends.
- **Which AI changed it (m-25434965; migration 0219).** `save_version(ai=...)` stores the
  model and instructions of the last AI change the saved draft holds. `None`: none, or one the
  owner undid before saving.
- **Publishing is atomic and exclusive per number.** `publish_version` stamps the
  version (`published_at`/`published_by_user_id`, only the first time), demotes any
  other published menu on the same number and points the menu at the version — one
  transaction, so the number never has zero or two live menus mid-way, and
  `uq_wa_menu_phone_published` is never violated.
- **No order form, no publish (m-25362556).** A version with a «Formulario de pedido»
  step (`MenuDefinition.uses_order_flow`) is refused with `MenuNeedsOrderFlow`, writing
  nothing, while the number's business has no sendable Flow (`flows.find_order_flow`, in
  the same transaction).
- **A paused menu is not loaded.** `load_published_menu_for_phone` returns `None` for a
  number whose live menu `is_paused`; the handler then stays silent, which is what
  "pause" means to the person who took the counter.
- **«Eliminar» archives (m-24986800, decision D1; migration 0148).** `archive_menu`
  stamps `archived_at` and clears `published_version_id` in one UPDATE under a row lock;
  it refuses the menu that is answering (published and not paused: the owner pauses it
  first) with `MenuIsAnswering`, and is idempotent on an already archived menu. An
  archived menu is invisible to every other call here — `get_menu` and `list_menus` skip
  it and the writes raise `MenuNotFound` — and `ck_wa_menu_archived_unpublished` keeps it
  from ever being the number's live menu, so the webhook loader never selects it. Its
  versions and the chats that used them stay (provenance); its map positions go.
- **Map positions are not part of the menu (m-25434838; migration 0218).** Where the owner
  put each step lives in its own table: the three `*_step_positions` calls never write
  `whatsapp_menus` (not even `updated_at`) nor a version.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import ValidationError
from qualify_shared.db.session import tenant_session
from qualify_shared.db.webhook import webhook_worker_session
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.orm import Session

from qualify_api.tenancy.acting import require_acting_member
from qualify_api.whatsapp.flows import find_order_flow
from qualify_api.whatsapp.menus.edit import AiSource
from qualify_api.whatsapp.menus.engine import ENGINE_VERSION
from qualify_api.whatsapp.menus.schema import _NODE_ID_RE, MenuDefinition
from qualify_api.whatsapp.models import (
    WhatsAppMenu,
    WhatsAppMenuStepPosition,
    WhatsAppMenuVersion,
)

# What the WA-07 handler takes as `menu_loader`: the live definition of a number and the
# version id to record on the thread, or None (no menu, nothing published, or paused).
MenuLoader = Callable[[UUID], "tuple[MenuDefinition, UUID] | None"]

#: Step id -> (x, y) on the menu map.
StepPositions = dict[str, tuple[int, int]]
# A definition has no maximum number of steps; the biggest menus the map is designed for
# have 60 (`docs/design-system-mapa-menu.md`).
MAX_STEP_POSITIONS = 500
MAX_STEP_COORDINATE = 100_000


class MenuNotFound(LookupError):
    """No menu with that id in the tenant."""


class MenuVersionNotFound(LookupError):
    """No version with that id belonging to that menu."""


class MenuVersionConflict(Exception):
    """A version the person had not seen is stored; `latest` is its number."""

    def __init__(self, latest: int) -> None:
        super().__init__(latest)
        self.latest = latest


class MenuNeedsOrderFlow(Exception):
    """The version has a «Formulario de pedido» step and the business has no published
    WhatsApp Flow yet; `message` is the text the editor shows."""

    message = (
        "Para publicar este menú, tu formulario de pedido tiene que estar funcionando. Abre el "
        "paso «Formulario de pedido» para ver qué falta, o quita ese paso."
    )

    def __init__(self, version_id: str) -> None:
        super().__init__(version_id)


class MenuIsAnswering(Exception):
    """The menu is the number's live one (published and not paused): it cannot be
    archived until the owner pauses it — «Para eliminarlo, primero páusalo.»"""


class InvalidStepPositions(ValueError):
    """A position that is not two integers within `MAX_STEP_COORDINATE`, or more than
    `MAX_STEP_POSITIONS` steps in one save. Nothing is written."""


@dataclass(frozen=True)
class MenuRecord:
    id: UUID
    tenant_id: UUID
    brand_id: UUID | None
    phone_number_row_id: UUID
    name: str
    published_version_id: UUID | None
    is_paused: bool
    created_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None

    @property
    def is_answering(self) -> bool:
        """What a customer's message meets: published and not paused."""
        return self.published_version_id is not None and not self.is_paused


@dataclass(frozen=True)
class MenuVersionRecord:
    id: UUID
    tenant_id: UUID
    menu_id: UUID
    version: int
    definition: MenuDefinition
    engine_version: str
    published_at: datetime | None
    published_by_user_id: UUID | None
    created_at: datetime
    ai: AiSource | None = None


def coerce_definition(definition: MenuDefinition | Mapping[str, Any]) -> MenuDefinition:
    """A `MenuDefinition` as given; a mapping validated into one (raises
    `pydantic.ValidationError` with the field errors the editor can show)."""
    if isinstance(definition, MenuDefinition):
        return definition
    return MenuDefinition.model_validate(dict(definition))


def accepted_positions(
    positions: Mapping[str, tuple[int, int]], step_ids: Collection[str]
) -> StepPositions:
    """The positions to store, or `InvalidStepPositions`. A step outside `step_ids` is
    skipped, not refused: it was removed while it was being dropped (or before «Deshacer»),
    and refusing would lose the other steps of the same batch."""
    known = {
        step_id: value
        for step_id, value in positions.items()
        if step_id in step_ids and _NODE_ID_RE.fullmatch(step_id)
    }
    if len(known) > MAX_STEP_POSITIONS:
        raise InvalidStepPositions(f"{len(known)} steps, at most {MAX_STEP_POSITIONS}")
    for step_id, value in known.items():
        # `type`, not `isinstance`: a bool is an int. The browser sends lists, hence both.
        if (
            not isinstance(value, tuple | list)
            or len(value) != 2
            or any(type(n) is not int or abs(n) > MAX_STEP_COORDINATE for n in value)
        ):
            raise InvalidStepPositions(f"step {step_id!r}: not a valid position")
    return {step_id: (value[0], value[1]) for step_id, value in known.items()}


class MenuRepository(Protocol):
    def create_menu(
        self,
        *,
        tenant_id: UUID,
        phone_number_row_id: UUID,
        name: str,
        brand_id: UUID | None = None,
        created_by_user_id: UUID | None = None,
    ) -> MenuRecord: ...

    def get_menu(
        self, *, tenant_id: UUID, menu_id: UUID, include_archived: bool = False
    ) -> MenuRecord | None: ...

    def list_menus(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> list[MenuRecord]: ...

    def save_version(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        definition: MenuDefinition | Mapping[str, Any],
        expected_latest: int | None,
        ai: AiSource | None = None,
    ) -> MenuVersionRecord: ...

    def list_versions(self, *, tenant_id: UUID, menu_id: UUID) -> list[MenuVersionRecord]: ...

    def publish_version(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        version_id: UUID,
        user_id: UUID | None,
        now: datetime | None = None,
    ) -> MenuRecord: ...

    def set_paused(self, *, tenant_id: UUID, menu_id: UUID, paused: bool) -> MenuRecord: ...

    def get_published(self, *, tenant_id: UUID, menu_id: UUID) -> MenuDefinition | None: ...

    def archive_menu(
        self, *, tenant_id: UUID, menu_id: UUID, now: datetime | None = None
    ) -> MenuRecord: ...

    def step_positions(self, *, tenant_id: UUID, menu_id: UUID) -> StepPositions: ...

    def save_step_positions(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        positions: Mapping[str, tuple[int, int]],
        step_ids: Collection[str],
    ) -> StepPositions: ...

    def restore_step_positions(
        self, *, tenant_id: UUID, menu_id: UUID, positions: Mapping[str, tuple[int, int]]
    ) -> StepPositions: ...

    def clear_step_positions(self, *, tenant_id: UUID, menu_id: UUID) -> StepPositions: ...

    def load_published_menu_for_phone(
        self, phone_number_row_id: UUID
    ) -> tuple[MenuDefinition, UUID] | None: ...


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


# --- Memory ----------------------------------------------------------------------------


class MemoryMenuRepository:
    """Same contract, dicts underneath. Tenant scoping is by filter (the production door
    scopes by RLS); the one-live-menu-per-number and immutable-version rules are kept."""

    def __init__(self, *, order_flow: Callable[[UUID], bool] | None = None) -> None:
        # By `phone_number_row_id`: whether the number's business has a sendable Flow
        # (the Postgres repository asks `flows.find_order_flow`). Default: none has one.
        self._order_flow = order_flow or (lambda _phone_row_id: False)
        self._menus: dict[UUID, MenuRecord] = {}
        self._versions: dict[UUID, MenuVersionRecord] = {}
        self._positions: dict[UUID, StepPositions] = {}

    def create_menu(
        self,
        *,
        tenant_id: UUID,
        phone_number_row_id: UUID,
        name: str,
        brand_id: UUID | None = None,
        created_by_user_id: UUID | None = None,
    ) -> MenuRecord:
        if not name.strip():
            raise ValueError("menu name must not be blank")
        for existing in self._menus.values():
            if (
                existing.tenant_id == tenant_id
                and existing.phone_number_row_id == phone_number_row_id
                and existing.archived_at is None
                and existing.name.lower() == name.lower()
            ):
                raise ValueError(f"a menu named {name!r} already exists for this number")
        now = _now(None)
        record = MenuRecord(
            id=uuid4(),
            tenant_id=tenant_id,
            brand_id=brand_id,
            phone_number_row_id=phone_number_row_id,
            name=name,
            published_version_id=None,
            is_paused=False,
            created_by_user_id=created_by_user_id,
            created_at=now,
            updated_at=now,
        )
        self._menus[record.id] = record
        return record

    def get_menu(
        self, *, tenant_id: UUID, menu_id: UUID, include_archived: bool = False
    ) -> MenuRecord | None:
        menu = self._menus.get(menu_id)
        if menu is None or menu.tenant_id != tenant_id:
            return None
        if menu.archived_at is not None and not include_archived:
            return None
        return menu

    def _require(self, tenant_id: UUID, menu_id: UUID) -> MenuRecord:
        menu = self.get_menu(tenant_id=tenant_id, menu_id=menu_id)
        if menu is None:
            raise MenuNotFound(str(menu_id))
        return menu

    def list_menus(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> list[MenuRecord]:
        rows = [
            m
            for m in self._menus.values()
            if m.tenant_id == tenant_id
            and m.phone_number_row_id == phone_number_row_id
            and m.archived_at is None
        ]
        return sorted(rows, key=lambda m: (m.created_at, m.name))

    def save_version(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        definition: MenuDefinition | Mapping[str, Any],
        expected_latest: int | None,
        ai: AiSource | None = None,
    ) -> MenuVersionRecord:
        self._require(tenant_id, menu_id)
        parsed = coerce_definition(definition)
        newest = max(
            (v for v in self._versions.values() if v.menu_id == menu_id),
            key=lambda v: v.version,
            default=None,
        )
        current = newest.version if newest else 0
        if expected_latest is not None and expected_latest != current:
            if newest and newest.definition == parsed and newest.engine_version == ENGINE_VERSION:
                return newest
            raise MenuVersionConflict(current)
        record = MenuVersionRecord(
            id=uuid4(),
            tenant_id=tenant_id,
            menu_id=menu_id,
            version=current + 1,
            definition=parsed,
            engine_version=ENGINE_VERSION,
            published_at=None,
            published_by_user_id=None,
            created_at=_now(None),
            ai=ai,
        )
        self._versions[record.id] = record
        return record

    def list_versions(self, *, tenant_id: UUID, menu_id: UUID) -> list[MenuVersionRecord]:
        rows = [
            v for v in self._versions.values() if v.tenant_id == tenant_id and v.menu_id == menu_id
        ]
        return sorted(rows, key=lambda v: v.version)

    def publish_version(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        version_id: UUID,
        user_id: UUID | None,
        now: datetime | None = None,
    ) -> MenuRecord:
        menu = self._require(tenant_id, menu_id)
        version = self._versions.get(version_id)
        if version is None or version.menu_id != menu_id:
            raise MenuVersionNotFound(str(version_id))
        if version.definition.uses_order_flow() and not self._order_flow(menu.phone_number_row_id):
            raise MenuNeedsOrderFlow(str(version_id))
        at = _now(now)
        if version.published_at is None:
            self._versions[version_id] = replace(
                version, published_at=at, published_by_user_id=user_id
            )
        for other in list(self._menus.values()):
            if (
                other.id != menu.id
                and other.phone_number_row_id == menu.phone_number_row_id
                and other.published_version_id is not None
            ):
                self._menus[other.id] = replace(other, published_version_id=None, updated_at=at)
        updated = replace(menu, published_version_id=version_id, updated_at=at)
        self._menus[menu.id] = updated
        return updated

    def set_paused(self, *, tenant_id: UUID, menu_id: UUID, paused: bool) -> MenuRecord:
        menu = self._require(tenant_id, menu_id)
        updated = replace(menu, is_paused=paused, updated_at=_now(None))
        self._menus[menu.id] = updated
        return updated

    def get_published(self, *, tenant_id: UUID, menu_id: UUID) -> MenuDefinition | None:
        menu = self._require(tenant_id, menu_id)
        if menu.published_version_id is None:
            return None
        return self._versions[menu.published_version_id].definition

    def archive_menu(
        self, *, tenant_id: UUID, menu_id: UUID, now: datetime | None = None
    ) -> MenuRecord:
        menu = self._menus.get(menu_id)
        if menu is None or menu.tenant_id != tenant_id:
            raise MenuNotFound(str(menu_id))
        if menu.archived_at is not None:
            return menu
        if menu.is_answering:
            raise MenuIsAnswering(str(menu_id))
        at = _now(now)
        updated = replace(menu, archived_at=at, published_version_id=None, updated_at=at)
        self._menus[menu.id] = updated
        self._positions.pop(menu_id, None)
        return updated

    def step_positions(self, *, tenant_id: UUID, menu_id: UUID) -> StepPositions:
        self._require(tenant_id, menu_id)
        return dict(self._positions.get(menu_id, {}))

    def save_step_positions(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        positions: Mapping[str, tuple[int, int]],
        step_ids: Collection[str],
    ) -> StepPositions:
        accepted = accepted_positions(positions, step_ids)
        self._require(tenant_id, menu_id)
        self._positions.setdefault(menu_id, {}).update(accepted)
        return accepted

    def restore_step_positions(
        self, *, tenant_id: UUID, menu_id: UUID, positions: Mapping[str, tuple[int, int]]
    ) -> StepPositions:
        self._require(tenant_id, menu_id)
        self._positions[menu_id] = {**positions, **self._positions.get(menu_id, {})}
        return dict(self._positions[menu_id])

    def clear_step_positions(self, *, tenant_id: UUID, menu_id: UUID) -> StepPositions:
        self._require(tenant_id, menu_id)
        return self._positions.pop(menu_id, {})

    def load_published_menu_for_phone(
        self, phone_number_row_id: UUID
    ) -> tuple[MenuDefinition, UUID] | None:
        for menu in self._menus.values():
            if (
                menu.phone_number_row_id == phone_number_row_id
                and menu.archived_at is None
                and menu.is_answering
            ):
                version = self._versions[menu.published_version_id]
                return version.definition, version.id
        return None


# --- Postgres --------------------------------------------------------------------------


def _menu_record(row: WhatsAppMenu) -> MenuRecord:
    return MenuRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        brand_id=row.brand_id,
        phone_number_row_id=row.phone_number_row_id,
        name=row.name,
        published_version_id=row.published_version_id,
        is_paused=row.is_paused,
        created_by_user_id=row.created_by_user_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
    )


def _live_menu(menu_id: UUID) -> Select[tuple[WhatsAppMenu]]:
    """The menu by id, unless archived: what every editor read and write starts from."""
    return select(WhatsAppMenu).where(
        WhatsAppMenu.id == menu_id, WhatsAppMenu.archived_at.is_(None)
    )


def _hold_live_menu(session: Session, menu_id: UUID) -> None:
    """`MenuNotFound` unless the menu is live, and keep it live until the commit: `FOR KEY
    SHARE` waits for an «Eliminar» in progress without changing the row."""
    held = _live_menu(menu_id).with_for_update(read=True, key_share=True)
    if session.scalars(held).one_or_none() is None:
        raise MenuNotFound(str(menu_id))


def _stored_positions(session: Session, menu_id: UUID) -> StepPositions:
    rows = session.execute(
        select(
            WhatsAppMenuStepPosition.step_id,
            WhatsAppMenuStepPosition.x,
            WhatsAppMenuStepPosition.y,
        ).where(WhatsAppMenuStepPosition.menu_id == menu_id)
    )
    return {step_id: (x, y) for step_id, x, y in rows}


def _insert_positions(
    tenant_id: UUID, menu_id: UUID, positions: Mapping[str, tuple[int, int]]
) -> Insert:
    # Sorted: two tabs saving the same steps never lock them in opposite order.
    return insert(WhatsAppMenuStepPosition).values(
        [
            {"menu_id": menu_id, "step_id": step_id, "tenant_id": tenant_id, "x": x, "y": y}
            for step_id, (x, y) in sorted(positions.items())
        ]
    )


def _version_record(row: WhatsAppMenuVersion) -> MenuVersionRecord:
    return MenuVersionRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        menu_id=row.menu_id,
        version=row.version,
        definition=MenuDefinition.model_validate(row.definition),
        engine_version=row.engine_version,
        published_at=row.published_at,
        published_by_user_id=row.published_by_user_id,
        created_at=row.created_at,
        ai=AiSource(row.ai_model_id, row.ai_prompt_version or "") if row.ai_model_id else None,
    )


def load_published_menu_for_phone(phone_number_row_id: UUID) -> tuple[MenuDefinition, UUID] | None:
    """The live menu of a number, read as `qualify_webhook_worker` (tenant-blind, the
    worker's column grants only). None when the number has no published menu or its
    menu is paused. An archived menu is never found: archiving clears its
    `published_version_id` and `ck_wa_menu_archived_unpublished` (0148) keeps it so —
    which is why the worker needs no grant on `archived_at`."""
    stmt = (
        select(WhatsAppMenuVersion.id, WhatsAppMenuVersion.definition)
        .join(WhatsAppMenu, WhatsAppMenu.published_version_id == WhatsAppMenuVersion.id)
        .where(
            WhatsAppMenu.phone_number_row_id == phone_number_row_id,
            WhatsAppMenu.is_paused.is_(False),
        )
    )
    with webhook_worker_session() as session:
        row = session.execute(stmt).first()
        if row is None:
            return None
        return MenuDefinition.model_validate(row.definition), row.id


def load_menu_version(version_id: UUID) -> MenuDefinition | None:
    """One version by id, read as `qualify_webhook_worker` like the live menu: the one a
    customer was answering when another was published (m-25396782). None when it is gone or
    this engine cannot read it any more."""
    stmt = select(WhatsAppMenuVersion.definition).where(WhatsAppMenuVersion.id == version_id)
    with webhook_worker_session() as session:
        definition = session.scalar(stmt)
    try:
        return None if definition is None else MenuDefinition.model_validate(definition)
    except ValidationError:
        return None


class PostgresMenuRepository:
    """All editor access through `tenant_session` — RLS scopes every statement and the
    composite FKs keep a row's tenant agreeing with its number's and its menu's."""

    def create_menu(
        self,
        *,
        tenant_id: UUID,
        phone_number_row_id: UUID,
        name: str,
        brand_id: UUID | None = None,
        created_by_user_id: UUID | None = None,
    ) -> MenuRecord:
        with tenant_session(tenant_id) as session:
            row = WhatsAppMenu(
                tenant_id=tenant_id,
                brand_id=brand_id,
                phone_number_row_id=phone_number_row_id,
                name=name,
                created_by_user_id=created_by_user_id,
            )
            session.add(row)
            session.flush()
            session.refresh(row)
            return _menu_record(row)

    def get_menu(
        self, *, tenant_id: UUID, menu_id: UUID, include_archived: bool = False
    ) -> MenuRecord | None:
        """None for an unknown id, another tenant's menu (RLS) and — unless
        `include_archived` — an archived one."""
        stmt = (
            select(WhatsAppMenu).where(WhatsAppMenu.id == menu_id)
            if include_archived
            else _live_menu(menu_id)
        )
        with tenant_session(tenant_id) as session:
            row = session.scalars(stmt).one_or_none()
            return _menu_record(row) if row is not None else None

    def list_menus(self, *, tenant_id: UUID, phone_number_row_id: UUID) -> list[MenuRecord]:
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                select(WhatsAppMenu)
                .where(
                    WhatsAppMenu.phone_number_row_id == phone_number_row_id,
                    WhatsAppMenu.archived_at.is_(None),
                )
                .order_by(WhatsAppMenu.created_at, WhatsAppMenu.name)
            ).all()
            return [_menu_record(r) for r in rows]

    def save_version(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        definition: MenuDefinition | Mapping[str, Any],
        expected_latest: int | None,
        ai: AiSource | None = None,
    ) -> MenuVersionRecord:
        parsed = coerce_definition(definition)
        with tenant_session(tenant_id) as session:
            menu = session.scalars(_live_menu(menu_id).with_for_update()).one_or_none()
            if menu is None:
                raise MenuNotFound(str(menu_id))
            newest = session.scalars(
                select(WhatsAppMenuVersion)
                .where(WhatsAppMenuVersion.menu_id == menu_id)
                .order_by(WhatsAppMenuVersion.version.desc())
                .limit(1)
            ).one_or_none()
            current = newest.version if newest else 0
            payload = parsed.model_dump(mode="json")
            if expected_latest is not None and expected_latest != current:
                if newest and (newest.definition, newest.engine_version) == (
                    payload,
                    ENGINE_VERSION,
                ):
                    return _version_record(newest)
                raise MenuVersionConflict(current)
            row = WhatsAppMenuVersion(
                tenant_id=tenant_id,
                menu_id=menu_id,
                version=current + 1,
                definition=payload,
                engine_version=ENGINE_VERSION,
                ai_model_id=ai.model_id if ai else None,
                ai_prompt_version=ai.prompt_version if ai else None,
            )
            session.add(row)
            session.flush()
            session.refresh(row)
            return _version_record(row)

    def list_versions(self, *, tenant_id: UUID, menu_id: UUID) -> list[MenuVersionRecord]:
        with tenant_session(tenant_id) as session:
            rows = session.scalars(
                select(WhatsAppMenuVersion)
                .where(WhatsAppMenuVersion.menu_id == menu_id)
                .order_by(WhatsAppMenuVersion.version)
            ).all()
            return [_version_record(r) for r in rows]

    def publish_version(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        version_id: UUID,
        user_id: UUID | None,
        now: datetime | None = None,
    ) -> MenuRecord:
        # S5 (m-24849192): publishing a menu makes it answer customers; the acting
        # login's membership is checked fresh first (no-op for system callers).
        require_acting_member(tenant_id)
        at = _now(now)
        with tenant_session(tenant_id) as session:
            menu = session.scalars(_live_menu(menu_id).with_for_update()).one_or_none()
            if menu is None:
                raise MenuNotFound(str(menu_id))
            version = session.scalars(
                select(WhatsAppMenuVersion).where(
                    WhatsAppMenuVersion.id == version_id,
                    WhatsAppMenuVersion.menu_id == menu_id,
                )
            ).one_or_none()
            if version is None:
                raise MenuVersionNotFound(str(version_id))
            if (
                MenuDefinition.model_validate(version.definition).uses_order_flow()
                and find_order_flow(session, phone_number_row_id=menu.phone_number_row_id) is None
            ):
                raise MenuNeedsOrderFlow(str(version_id))
            if version.published_at is None:
                # The only UPDATE `qualify_app` holds on versions: these two columns.
                version.published_at = at
                version.published_by_user_id = user_id
            # Demote the number's current live menu BEFORE pointing this one, so the
            # partial unique index never sees two.
            session.execute(
                update(WhatsAppMenu)
                .where(
                    WhatsAppMenu.phone_number_row_id == menu.phone_number_row_id,
                    WhatsAppMenu.id != menu.id,
                    WhatsAppMenu.published_version_id.is_not(None),
                )
                .values(published_version_id=None, updated_at=at)
            )
            menu.published_version_id = version.id
            menu.updated_at = at
            session.flush()
            session.refresh(menu)
            return _menu_record(menu)

    def set_paused(self, *, tenant_id: UUID, menu_id: UUID, paused: bool) -> MenuRecord:
        with tenant_session(tenant_id) as session:
            menu = session.scalars(_live_menu(menu_id).with_for_update()).one_or_none()
            if menu is None:
                raise MenuNotFound(str(menu_id))
            menu.is_paused = paused
            menu.updated_at = _now(None)
            session.flush()
            session.refresh(menu)
            return _menu_record(menu)

    def get_published(self, *, tenant_id: UUID, menu_id: UUID) -> MenuDefinition | None:
        with tenant_session(tenant_id) as session:
            menu = session.scalars(_live_menu(menu_id)).one_or_none()
            if menu is None:
                raise MenuNotFound(str(menu_id))
            if menu.published_version_id is None:
                return None
            version = session.get(WhatsAppMenuVersion, menu.published_version_id)
            assert version is not None  # FK: a published id always resolves
            return MenuDefinition.model_validate(version.definition)

    def archive_menu(
        self, *, tenant_id: UUID, menu_id: UUID, now: datetime | None = None
    ) -> MenuRecord:
        """«Eliminar» (m-24986800): archive under a row lock, so a publish or a «Reanudar»
        racing it either lands first (and this refuses) or waits and then finds no menu.
        Idempotent: an already archived menu is returned as it is. Another tenant's menu
        is invisible under RLS — `MenuNotFound`, exactly like an unknown id."""
        # Removing what a number answers with is the owner's call: membership checked
        # fresh, as for publishing (no-op for system callers).
        require_acting_member(tenant_id)
        at = _now(now)
        with tenant_session(tenant_id) as session:
            menu = session.scalars(
                select(WhatsAppMenu).where(WhatsAppMenu.id == menu_id).with_for_update()
            ).one_or_none()
            if menu is None:
                raise MenuNotFound(str(menu_id))
            if menu.archived_at is not None:
                return _menu_record(menu)
            if menu.published_version_id is not None and not menu.is_paused:
                raise MenuIsAnswering(str(menu_id))
            # One UPDATE: archived and unpublished together (0148's CHECK holds both).
            menu.archived_at = at
            menu.published_version_id = None
            menu.updated_at = at
            # The row stays, so the database's cascade does not remove these (0218).
            session.execute(
                delete(WhatsAppMenuStepPosition).where(WhatsAppMenuStepPosition.menu_id == menu_id)
            )
            session.flush()
            session.refresh(menu)
            return _menu_record(menu)

    def step_positions(self, *, tenant_id: UUID, menu_id: UUID) -> StepPositions:
        """Every step of the menu a person placed, for all its versions. It may name steps
        the draft no longer has: the reader ignores those."""
        with tenant_session(tenant_id) as session:
            if session.scalars(_live_menu(menu_id)).one_or_none() is None:
                raise MenuNotFound(str(menu_id))
            return _stored_positions(session, menu_id)

    def save_step_positions(
        self,
        *,
        tenant_id: UUID,
        menu_id: UUID,
        positions: Mapping[str, tuple[int, int]],
        step_ids: Collection[str],
    ) -> StepPositions:
        """Remember where the person dropped these steps; the other steps' rows stay as
        they are and the last write of each step wins. `step_ids` are the steps of the draft
        on screen, saved or not. Returns what was stored (see `accepted_positions`)."""
        accepted = accepted_positions(positions, step_ids)
        with tenant_session(tenant_id) as session:
            _hold_live_menu(session, menu_id)
            if not accepted:
                return {}
            statement = _insert_positions(tenant_id, menu_id, accepted)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=["menu_id", "step_id"],
                    set_={
                        "x": statement.excluded.x,
                        "y": statement.excluded.y,
                        "updated_at": func.now(),
                    },
                )
            )
        return accepted

    def restore_step_positions(
        self, *, tenant_id: UUID, menu_id: UUID, positions: Mapping[str, tuple[int, int]]
    ) -> StepPositions:
        """«Deshacer» of «Ordenar automáticamente»: put back what `clear_step_positions`
        returned, except the steps placed since, here or in another tab. Returns every position
        of the menu. They were rows of this menu, so the limit of one save does not apply."""
        with tenant_session(tenant_id) as session:
            _hold_live_menu(session, menu_id)
            if positions:
                session.execute(
                    _insert_positions(tenant_id, menu_id, positions).on_conflict_do_nothing(
                        index_elements=["menu_id", "step_id"]
                    )
                )
            return _stored_positions(session, menu_id)

    def clear_step_positions(self, *, tenant_id: UUID, menu_id: UUID) -> StepPositions:
        """«Ordenar automáticamente»: forget every position of the menu and return them, so
        «Deshacer» can hand them back to `restore_step_positions`."""
        with tenant_session(tenant_id) as session:
            _hold_live_menu(session, menu_id)
            rows = session.execute(
                delete(WhatsAppMenuStepPosition)
                .where(WhatsAppMenuStepPosition.menu_id == menu_id)
                .returning(
                    WhatsAppMenuStepPosition.step_id,
                    WhatsAppMenuStepPosition.x,
                    WhatsAppMenuStepPosition.y,
                )
            )
            return {step_id: (x, y) for step_id, x, y in rows}

    def load_published_menu_for_phone(
        self, phone_number_row_id: UUID
    ) -> tuple[MenuDefinition, UUID] | None:
        return load_published_menu_for_phone(phone_number_row_id)


__all__ = [
    "MAX_STEP_COORDINATE",
    "MAX_STEP_POSITIONS",
    "InvalidStepPositions",
    "MemoryMenuRepository",
    "MenuIsAnswering",
    "MenuLoader",
    "MenuNotFound",
    "MenuRecord",
    "MenuRepository",
    "MenuVersionNotFound",
    "MenuVersionRecord",
    "PostgresMenuRepository",
    "StepPositions",
    "accepted_positions",
    "coerce_definition",
    "load_menu_version",
    "load_published_menu_for_phone",
]
