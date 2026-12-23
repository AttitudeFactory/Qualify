"""The daily cleanup of copies that never became a piece (m-25389671).

«Editar» an approved Clip (`creative.clip_copy`) copies its files to
`t/{tenant}/generated/{new id}/` BEFORE the transaction that creates the rows. When that
transaction is refused and nobody retries, the folders stay with no `content_drafts` row,
and the piece purge (`creative.retention`) never sees them: it starts from rows.

A folder is deleted only if ALL of this holds (anything else is kept):

- it is named by a UUID and holds at least one file under a `copied-…` revision folder
  (other folders without a row are only counted, never deleted);
- every file has a date and is more than `ORPHAN_AGE` (7 days) old;
- the business has no `content_drafts` row with that id, in any state (purged included),
  read under RLS and read again right before the delete.

**RLS makes a hidden row look missing.** So nothing is listed or deleted unless the
business itself and at least one of its pieces are visible (a copy always comes from a
piece, and pieces are never deleted), and a failed read deletes nothing.

**Switches.** It only lists and logs unless ALL of this holds: `QUALIFY_COPY_ORPHANS_EXECUTE`
is on (OFF by default), the retention switch `QUALIFY_PIECE_PURGE_EXECUTE` is not off, and
`QUALIFY_DEPLOY_ENV=production`. Development and production share the R2 bucket, and a
missing row in one database says nothing about the other, so only production may delete.

**Restoring a backup.** With a database more than 7 days old, the copies made after it
look orphaned, and the worker runs this pass before its first tick: set
`QUALIFY_COPY_ORPHANS_EXECUTE=0` before bringing the stack up and review a listing pass
(`docs/despliegue-hetzner.md` §8). It protects production's files, not development's: a
business with the same UUID in both databases (seed) would lose its test copies.

**Known limit.** A repeated attempt of the same tap does not rewrite files it already
copied, so they keep their old date: one retried more than 7 days later, while this pass
runs, could commit a piece without its files.

**Production deletes nothing yet.** The bucket keeps a lock rule on `t/` that refuses
deletes (m-24973441). A refusal is logged once per business and that business is left
for the next pass.

Cost: per business with pieces, one listing of its whole `generated/` root a day (one R2
request per 1,000 files, so it grows with the business's files), plus two per folder it
deletes.

It runs in the calendar worker's daily chore (`retention_job.daily_chore`); by hand,
`just copy-orphans --tenant <uuid>` (a dry run unless `--execute`).
"""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from qualify_shared.objects.gate import PieceFolder, PrefixDeletion

from qualify_api.creative import retention_job
from qualify_api.creative.retention import is_delete_refused
from qualify_api.inbox.simulator import is_production

logger = logging.getLogger("qualify_api.creative.copy_orphans")

EXECUTE_ENV = "QUALIFY_COPY_ORPHANS_EXECUTE"
_ON = ("1", "true", "yes", "on")
#: A repeated attempt reuses the files already copied, old date included: 7 days leaves
#: almost no chance of one arriving while this pass deletes them.
ORPHAN_AGE = timedelta(days=7)


class CopyGate(Protocol):
    """The slice of `ObjectGate` this module uses."""

    def list_piece_folders(self, tenant_id: UUID) -> list[PieceFolder]: ...

    def delete_copy_folder(
        self, tenant_id: UUID, draft_id: UUID, *, written_before: datetime
    ) -> PrefixDeletion | None: ...


class PieceRows(Protocol):
    def __call__(self, tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID] | None:
        """Which of `draft_ids` have a row, or None when the business's pieces cannot be
        seen at all (nothing may then be judged an orphan)."""
        ...


@dataclass
class OrphanReport:
    tenant_id: UUID
    execute: bool
    #: Old copy folders with no row, with their files and bytes.
    folders: int = 0
    objects: int = 0
    bytes: int = 0
    deleted: int = 0
    #: Folders with no row and no `copied-…` file: only reported.
    unmarked: int = 0
    refused: bool = False
    failed: bool = False


def execute_from_env() -> bool:
    """True only in production, with `QUALIFY_COPY_ORPHANS_EXECUTE` on and the retention
    switch not off."""
    own = os.environ.get(EXECUTE_ENV, "").strip().lower() in _ON
    return own and retention_job.execute_from_env() and is_production()


def piece_rows(tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID] | None:
    """Production `PieceRows`: read under RLS (`qualify_app`)."""
    from qualify_shared.db.session import tenant_session  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    from qualify_api.creative.models import ContentDraft  # noqa: PLC0415
    from qualify_api.tenancy.models import Tenant  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        # positive controls: an unset or wrong tenant shows neither
        if session.scalar(select(Tenant.id).where(Tenant.id == tenant_id)) is None:
            return None
        if session.scalar(select(ContentDraft.id).limit(1)) is None:
            return None
        if not draft_ids:
            return set()
        found = select(ContentDraft.id).where(ContentDraft.id.in_(list(draft_ids)))
        return set(session.scalars(found).all())


def purge_copy_orphans(
    *,
    tenant_id: UUID,
    gate: CopyGate,
    rows: PieceRows,
    now: datetime,
    execute: bool,
) -> OrphanReport:
    """Delete (or, without `execute`, only count) one business's orphan copies. Raises
    nothing; the report says what happened."""
    report = OrphanReport(tenant_id=tenant_id, execute=execute)
    cutoff = now - ORPHAN_AGE
    try:
        if rows(tenant_id, ()) is None:
            return report
        folders = gate.list_piece_folders(tenant_id)
        held = rows(tenant_id, [f.draft_id for f in folders])
        if held is None:
            return report
        for folder in folders:
            if folder.draft_id in held:
                continue
            if not folder.copied:
                report.unmarked += 1
                continue
            if folder.newest is None or folder.newest > cutoff:
                continue
            report.folders += 1
            report.objects += folder.objects
            report.bytes += folder.bytes
            if not execute:
                continue
            again = rows(tenant_id, [folder.draft_id])
            if again is None:
                break
            if folder.draft_id in again:
                continue
            if gate.delete_copy_folder(tenant_id, folder.draft_id, written_before=cutoff):
                report.deleted += 1
    except Exception as exc:  # noqa: BLE001 — this business waits for the next pass
        if is_delete_refused(exc):
            report.refused = True
            logger.warning(
                "copies.orphans.refused tenant=%s: R2 refused to delete (bucket lock on t/, "
                "m-24973441); kept, the next pass tries again. Its counts stop at the first "
                "refused folder",
                tenant_id,
            )
        else:
            report.failed = True
            logger.exception("copies.orphans failed tenant=%s", tenant_id)
    return report


def run_copy_orphans(
    tenant_ids: Iterable[UUID] | None,
    *,
    execute: bool,
    now: datetime | None = None,
    gate: CopyGate | None = None,
    rows: PieceRows = piece_rows,
    discover: Callable[[datetime], list[UUID]] | None = None,
) -> list[OrphanReport]:
    """One pass over the scope (`None` = every business, in production). One business
    failing or refused never stops the others."""
    moment = now or datetime.now(UTC)
    if tenant_ids is not None:
        scope = list(dict.fromkeys(tenant_ids))
    else:
        if discover is None:
            from qualify_api.referentes.reel_window_retention import (  # noqa: PLC0415
                all_tenant_ids,
            )

            discover = all_tenant_ids
        scope = discover(moment)
    if not scope:
        logger.info("copies.orphans nothing to do execute=%s", execute)
        return []
    deleter = gate or retention_job.production_gate()
    reports: list[OrphanReport] = []
    for tenant_id in scope:
        report = purge_copy_orphans(
            tenant_id=tenant_id, gate=deleter, rows=rows, now=moment, execute=execute
        )
        reports.append(report)
        if report.folders or report.unmarked:
            logger.info(
                "copies.orphans tenant=%s execute=%s folders=%d objects=%d bytes=%d "
                "deleted=%d unmarked=%d",
                tenant_id,
                execute,
                report.folders,
                report.objects,
                report.bytes,
                report.deleted,
                report.unmarked,
            )
    logger.info(
        "copies.orphans tenants=%d folders=%d objects=%d bytes=%d deleted=%d refused=%d "
        "failed=%d execute=%s",
        len(reports),
        sum(r.folders for r in reports),
        sum(r.objects for r in reports),
        sum(r.bytes for r in reports),
        sum(r.deleted for r in reports),
        sum(r.refused for r in reports),
        sum(r.failed for r in reports),
        execute,
    )
    return reports


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m qualify_api.creative.copy_orphans")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--tenant", dest="tenants", action="append", type=UUID)
    scope.add_argument("--all-tenants", action="store_true")
    parser.add_argument("--execute", action="store_true", help="Delete (production only).")
    args = parser.parse_args(argv)

    from qualify_api.planner.worker import _load_dotenv  # noqa: PLC0415

    _load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    execute = args.execute and execute_from_env()
    if args.execute and not execute:
        logger.warning(
            "copies.orphans: listing only; deleting also needs %s=1, %s not off "
            "and QUALIFY_DEPLOY_ENV=production",
            EXECUTE_ENV,
            retention_job.EXECUTE_ENV,
        )
    reports = run_copy_orphans(None if args.all_tenants else args.tenants, execute=execute)
    return 1 if any(r.failed for r in reports) else 0


__all__ = [
    "EXECUTE_ENV",
    "ORPHAN_AGE",
    "OrphanReport",
    "execute_from_env",
    "piece_rows",
    "purge_copy_orphans",
    "run_copy_orphans",
]


if __name__ == "__main__":
    raise SystemExit(main())
