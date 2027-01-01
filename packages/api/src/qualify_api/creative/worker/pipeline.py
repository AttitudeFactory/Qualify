"""Production queue executors and preparation, run inside creative-worker only."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from qualify_creative.adapters.byteplus_ark import ArkAPIError, VendorBusy
from qualify_creative.adapters.byteplus_omnihuman import (
    ACCESS_ERROR_CODES,
    MAX_CONSECUTIVE_POLL_ERRORS,
    OmniHumanError,
)
from qualify_creative.providers import GenerationRequest, GenerationResult
from qualify_shared.db.creative_worker import creative_worker_session
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from sqlalchemy import text

from qualify_api.creative import final_recovery, preview_recovery
from qualify_api.creative import job_queue as q
from qualify_api.creative.clip_final import CLIP_FINAL_PHASE
from qualify_api.creative.draft_mode import FINAL_LOST
from qualify_api.creative.final_deadline import (
    FINAL_EXPIRED_TEXT,
    FinalDeadlineExpired,
    FinalNotUsed,
    final_deadline_passed,
)
from qualify_api.creative.final_orders import order_stands
from qualify_api.creative.heavy_video import LocalVideoWait, held, hold, joining
from qualify_api.creative.image_pipeline.compose_run import RenderWait
from qualify_api.creative.part_final import JOIN_FINAL_PHASE, run_join_final
from qualify_api.creative.part_join import JOIN_PHASE, run_join
from qualify_api.creative.parts import withdraw_unused_final
from qualify_api.creative.pipeline import (
    PipelineStore,
    decode_result,
    encode_result,
    lease_kept,
    preparing,
    request_from,
)
from qualify_api.creative.queue_dispatch import SubmissionUncertain, WorkerStopping
from qualify_api.creative.worker.executor import (
    FAILED_STATES,
    QUALIFY_TIMEOUT,
    TERMINAL_STATES,
    JobContext,
    TaskPoll,
)

logger = logging.getLogger(__name__)

#: VE-10a / VE-10b: the parent's local joins (its preview, its 1080p final) — run off the
#: loop, one at a time, with their lease kept alive
_JOIN_PHASES = frozenset({JOIN_PHASE, JOIN_FINAL_PHASE})
#: «No such task» at the vendor.
_UNKNOWN = "unknown"
#: The ends the vendor itself says it does not bill.
_NOT_BILLED = FAILED_STATES - {_UNKNOWN, QUALIFY_TIMEOUT}
_DOUBTFUL = frozenset({"submission_uncertain", "uncertain", "in_flight"})


class TaskNotFound(Exception):
    """The vendor does not know the task of a paid video yet to be brought (m-25419928,
    m-25419940): this try is over, a later one asks again."""


class VendorRefused(Exception):
    """VE-09, parts only: ModelArk answered the task's creation with a 4xx that is not «busy» (an
    input moderated as a real person, `PrivacyInformation`; a bad parameter): no task
    exists and nothing is billed. The step keeps the vendor's code (`refused: <code>`),
    so the generation's preparation fails the piece saying why, instead of holding a
    slot as an uncertain submission."""


def _with_a_link(state: Any) -> Any:
    """The vendor clears the link of an old video but still says what it billed."""
    content = state.data.get("content")
    content = dict(content) if isinstance(content, Mapping) else {}
    if content.get("video_url"):
        return state
    return replace(state, data={**state.data, "content": {**content, "video_url": "expired"}})


def _is_part(job: JobContext) -> bool:
    """Whether the job's piece is a part of a video by parts (VE-09 scope)."""
    try:
        with tenant_session(job.tenant_id) as session:
            return bool(
                session.execute(
                    text(
                        "SELECT parent_draft_id IS NOT NULL OR try_key IS NOT NULL "
                        "FROM content_drafts WHERE id=:d"
                    ),
                    {"d": job.draft_id},
                ).scalar()
            )
    except Exception:  # noqa: BLE001 — unknown: today's behaviour
        return False


def _refused_by_omnihuman(exc: Exception) -> bool:
    """A code on the task's own result: a render refused, nothing billed. Only a 200 speaks
    about the task (`says_about_task`): a 429, a 5xx, a refused key, no code or no status say
    nothing, and the render may still be going on, paid."""
    return (
        isinstance(exc, OmniHumanError)
        and exc.http_status == 200
        and isinstance(exc.code, int)
        and exc.code not in ACCESS_ERROR_CODES
    )


class SubmissionRecorder:
    """Keep the real id at acceptance, before the adapter returns to the loop."""

    def __init__(self, job: JobContext) -> None:
        self.job = job

    def created(self, task_id: str) -> None:
        job, now = self.job, datetime.now(UTC)
        with tenant_session(job.tenant_id) as session:
            if q.record_submission(
                session,
                job_id=job.job_id,
                claim_token=job.claim_token,
                vendor_task_id=task_id,
                now=now,
            ):
                return
            late = final_recovery.record_late_id(
                session, job_id=job.job_id, vendor_task_id=task_id, now=now
            )
        if late:
            logger.warning(
                "creative.pipeline.late_task job_id=%s vendor_task_id=%s", job.job_id, task_id
            )
        raise RuntimeError("submission lost its claim")

    def polled(self, task_id: str, status: str) -> None:
        pass


class PipelineExecutor:
    def __init__(self, service: Any, pipeline: PipelineStore, adapter: Any, provider: str) -> None:
        self.service, self.pipeline, self.adapter, self.provider = (
            service,
            pipeline,
            adapter,
            provider,
        )
        #: m-25419940, avatars: unanswered polls in a row of a job, and the jobs whose try
        #: ends for it (its one slot is not held while the vendor says nothing)
        self._unanswered: dict[UUID, int] = {}
        self._silent: set[UUID] = set()

    def _step(self, job: JobContext) -> Any:
        row = self.pipeline.job_step(job.tenant_id, job.job_id)
        if row["draft_id"] != job.draft_id or row["revision"] != job.revision:
            raise ValueError("job does not match its immutable preparation")
        return row

    def _request(self, job: JobContext) -> tuple[Any, GenerationRequest, Any]:
        row = self._step(job)
        request = request_from(row["request"])
        key = self.service._credentials.resolve(
            tenant_id=job.tenant_id, brand_id=row["brand_id"], provider=self.provider
        )
        return row, request, key

    def submit(self, job: JobContext) -> str:
        row, request, key = self._request(job)
        if row["error"] is not None:
            raise ValueError("previous submission needs reconciliation; refusing another paid call")
        # Repeat the price guard at the actual paid boundary, not just preparation.
        budget = self.service._repo.budget_state(tenant_id=job.tenant_id, brand_id=row["brand_id"])
        estimate = self.adapter.estimate_cost_usd(
            request, self.service._pricing, api_key=key.api_key
        )
        if budget is not None and estimate > budget.remaining_usd:
            raise ValueError("generation budget no longer covers this task")
        if job.kind == q.KIND_FINAL:
            with tenant_session(job.tenant_id) as session:
                unused = withdraw_unused_final(session, job.job_id, job.claim_token)
            if unused:  # committed: raised outside the transaction
                raise FinalNotUsed(job.job_id)
        self._validate_reservation(job)
        self._stamp_started(job)
        # Credentials/budget checks can take time: recheck at the paid boundary too.
        if job.kind == q.KIND_FINAL and final_deadline_passed(job.deadline, datetime.now(UTC)):
            raise FinalDeadlineExpired(FINAL_EXPIRED_TEXT)
        with tenant_session(job.tenant_id) as session:
            # first, under the job's lock: a video closed since it was claimed cancels
            # its job (m-25434896), and then nothing is asked
            held = session.execute(
                text(
                    "UPDATE creative_jobs SET not_before=:until WHERE id=:j "
                    "AND claim_token=:token AND status='claimed' AND vendor_task_id IS NULL"
                ),
                {
                    "j": job.job_id,
                    "token": job.claim_token,
                    "until": datetime.now(UTC) + q.SUBMIT_FENCE,
                },
            ).rowcount
            if not held and job.kind == q.KIND_FINAL:
                raise ValueError("job no longer belongs to the current piece revision")
            session.execute(
                text("""
                UPDATE creative_pipeline_steps SET error='submitting'
                WHERE job_id=:j AND result IS NULL AND error IS NULL
            """),
                {"j": job.job_id},
            )
        request = replace(request, observer=SubmissionRecorder(job))
        try:
            if self.provider == "seedance":
                task_id = self.adapter.submit(
                    request, api_key=key.api_key, priority=job.vendor_priority
                )
            else:
                task_id = self.adapter.submit(request, api_key=key.api_key)
        except VendorBusy:
            # A 429 proves no task was created; permit the worker's adaptive retry.
            with tenant_session(job.tenant_id) as session:
                session.execute(
                    text("""
                    UPDATE creative_pipeline_steps SET error=NULL
                    WHERE job_id=:j AND error='submitting'
                """),
                    {"j": job.job_id},
                )
            raise
        except ArkAPIError as exc:
            if (
                job.kind != q.KIND_FINAL
                and 400 <= exc.status_code < 500
                and self._refused(job, row, exc)
            ):
                raise VendorRefused(exc.code or "unknown_error") from exc
            self._uncertain(job, row)
            raise SubmissionUncertain("vendor acceptance requires reconciliation") from exc
        except Exception as exc:
            self._uncertain(job, row)
            raise SubmissionUncertain("vendor acceptance requires reconciliation") from exc
        with tenant_session(job.tenant_id) as session:
            session.execute(
                text("""
                UPDATE creative_pipeline_steps SET error=NULL
                WHERE job_id=:j AND error='submitting'
            """),
                {"j": job.job_id},
            )
            session.execute(
                text("UPDATE creative_jobs SET not_before=:now WHERE id=:j"),
                {"j": job.job_id, "now": datetime.now(UTC)},
            )
        return task_id

    def _refused(self, job: JobContext, row: Any, exc: ArkAPIError) -> bool:
        """VE-09, parts only (Deivid, 2026-11-06): a 4xx at creation proves no task
        exists, so a PART's step fails with the vendor's code — what the preparation's
        re-run reads. One transaction turns `submitting` into the refusal and dirties the
        run; any other piece, or a write that fails, returns False and the caller keeps
        today's `submission_uncertain` (the step never goes back to NULL, so it is never
        POSTed again)."""
        error = f"refused: HTTP {exc.status_code} {exc.code or 'unknown_error'}"
        try:
            with tenant_session(job.tenant_id) as session:
                refused = self._write_refusal(session, job, row, error)
        except Exception as write_error:  # noqa: BLE001 — falls back to uncertain
            logger.error(
                "creative.pipeline.refusal_not_written job_id=%s error_type=%s",
                job.job_id,
                type(write_error).__name__,
            )
            return False
        if refused:
            logger.warning(
                "creative.pipeline.vendor_refused job_id=%s code=%s", job.job_id, exc.code
            )
        return refused

    def _write_refusal(self, session: Any, job: JobContext, row: Any, error: str) -> bool:
        changed = session.execute(
            text("""
            UPDATE creative_pipeline_steps SET error=:error
            WHERE job_id=:j AND error='submitting'
              AND EXISTS (SELECT 1 FROM content_drafts d WHERE d.id=:d
                          AND (d.parent_draft_id IS NOT NULL OR d.try_key IS NOT NULL))
            RETURNING step
        """),
            {"j": job.job_id, "d": job.draft_id, "error": error},
        ).scalar()
        if changed is None:
            return False
        session.execute(
            text("""
            UPDATE creative_pipeline_runs SET dirty_version=dirty_version+1
            WHERE tenant_id=:t AND draft_id=:d AND revision=:r AND phase=:p
        """),
            {"t": job.tenant_id, "d": job.draft_id, "r": job.revision, "p": row["phase"]},
        )
        return True

    def _uncertain(self, job: JobContext, row: Any) -> None:
        """The POST may have been accepted. The pre-POST eligibility fence also survives
        a database outage here; recovery conservatively keeps its slot."""
        try:
            with tenant_session(job.tenant_id) as session:
                known = q.load_job(session, job.job_id)
                if known is not None and known.vendor_task_id is None:
                    session.execute(
                        text("""
                        UPDATE creative_pipeline_steps SET error='submission_uncertain'
                        WHERE job_id=:j AND error='submitting'
                    """),
                        {"j": job.job_id},
                    )
                    session.execute(
                        text("""
                        UPDATE creative_pipeline_runs SET dirty_version=dirty_version+1
                        WHERE tenant_id=:t AND draft_id=:d AND revision=:r AND phase=:p
                    """),
                        {
                            "t": job.tenant_id,
                            "d": job.draft_id,
                            "r": job.revision,
                            "p": row["phase"],
                        },
                    )
        except Exception:
            logger.error("creative.pipeline.reconciliation_pending job_id=%s", job.job_id)

    def _validate_reservation(self, job: JobContext) -> None:
        from qualify_api.creative.final_retries import final_phase

        with tenant_session(job.tenant_id) as session:
            row = (
                session.execute(
                    text("""
                SELECT j.status, j.claim_token, j.charge_id, d.revision, d.status AS draft_status,
                       a.id AS asset_id,
                       j.final_attempt,
                       coalesce((a.params->'draft'->>'final_attempt')::int,0) AS asset_attempt,
                       a.params->'draft'->>'status' AS asset_status,
                       c.status AS charge_status, c.videos,
                       c.final_refunded_assets,
                       (d.media_purged_at IS NOT NULL OR EXISTS (
                            SELECT 1 FROM content_drafts p
                            WHERE p.id = d.parent_draft_id AND p.media_purged_at IS NOT NULL
                       )) AS purged
                FROM creative_jobs j JOIN content_drafts d ON d.id=j.draft_id
                LEFT JOIN image_assets a ON a.draft_id=j.draft_id AND a.position=j.position
                    AND a.params ? 'draft'
                    AND (a.version_id IS NULL OR a.version_id = d.active_version_id)
                LEFT JOIN creation_charges c ON c.id=j.charge_id
                    AND c.tenant_id=j.tenant_id AND c.draft_id=j.draft_id
                    AND c.revision=j.revision
                WHERE j.id=:j FOR UPDATE OF j,d
            """),
                    {"j": job.job_id},
                )
                .mappings()
                .one()
            )
            # m-25418467: a new text leaves the final ordered before it as it was
            carried = (
                row["revision"] != job.revision
                and job.kind == q.KIND_FINAL
                and row["asset_id"] is not None
                and order_stands(
                    session,
                    draft_id=job.draft_id,
                    revision=job.revision,
                    asset_id=row["asset_id"],
                    phase=final_phase(row["asset_id"], row["final_attempt"]),
                )
            )
            if (
                row["status"] != "claimed"
                or row["claim_token"] != job.claim_token
                or (row["revision"] != job.revision and not carried)
            ):
                raise ValueError("job no longer belongs to the current piece revision")
            if row["purged"]:
                # m-24921069: the retention purge removed the piece (or its video by
                # parts): no paid call for files nobody will see. Before `submitting`,
                # so the job fails as a local validation, never as uncertain.
                raise ValueError("piece files were purged; refusing a paid call")
            if job.kind == q.KIND_FINAL:
                if (
                    # its seconds were approved; the new text alone waits for approval
                    row["draft_status"]
                    not in ({"approved", "generated"} if carried else {"approved"})
                    or row["asset_attempt"] != row["final_attempt"]
                    or row["asset_status"] not in {"final_scheduled", "rendering"}
                ):
                    raise ValueError("final attempt no longer belongs to the approved piece")
            elif row["draft_status"] != "drafting":
                raise ValueError("generation no longer belongs to a drafting piece")
            if self.service._creations is not None:
                if row["charge_id"] is None or row["charge_status"] != "charged":
                    raise ValueError("generation reservation is no longer active")
                if job.kind == q.KIND_FINAL and not row["videos"]:
                    raise ValueError("final video has no reserved plan unit")

    def _stamp_started(self, job: JobContext) -> None:
        with tenant_session(job.tenant_id) as session:
            session.execute(
                text("""
                UPDATE content_drafts SET updated_at=:now WHERE id=:d AND revision=:r
            """),
                {"d": job.draft_id, "r": job.revision, "now": datetime.now(UTC)},
            )
            if job.kind == q.KIND_FINAL:
                asset_id = _final_asset(self._step(job)["phase"])
                if asset_id is None or not _order_holds(session, job, asset_id):
                    return
                session.execute(
                    text("""
                    UPDATE image_assets SET params=jsonb_set(
                        jsonb_set(params, '{draft,rendering_at}',
                            to_jsonb(CAST(:stamp AS double precision))),
                        '{draft,status}', '"rendering"'::jsonb)
                    WHERE id=:a
                      AND coalesce((params->'draft'->>'final_attempt')::int,0)=
                          (SELECT final_attempt FROM creative_jobs WHERE id=:job)
                      AND params->'draft'->>'status' IN ('final_scheduled', 'rendering')
                """),
                    {
                        "a": asset_id,
                        "job": job.job_id,
                        "stamp": datetime.now(UTC).timestamp(),
                    },
                )

    def poll(self, job: JobContext, vendor_task_id: str) -> TaskPoll:
        row, _, key = self._request(job)
        if row["result"] is not None:
            return TaskPoll("succeeded")
        final = job.kind == q.KIND_FINAL and self.provider == "seedance"
        if row["error"] is not None and row["error"] != "submitting":
            if final and row["error"] in _DOUBTFUL:
                return self._bill_doubt(job, row, vendor_task_id)
            return TaskPoll("failed")
        preview = job.kind != q.KIND_FINAL
        if self.provider == "seedance":
            try:
                state = self.adapter.poll(vendor_task_id, api_key=key.api_key)
            except Exception as exc:
                ended = self._unreachable(job, row, exc) if final or preview else None
                if ended is None:
                    raise
                return TaskPoll(ended)
            status = state.status
            if preview:
                status = self._answered(job, row, status)
            if status == "failed" and job.kind == q.KIND_FINAL:
                from qualify_api.creative.final_retries import record_final_vendor_failure

                record_final_vendor_failure(
                    tenant_id=job.tenant_id,
                    job_id=job.job_id,
                    code=getattr(state, "error_code", None),
                )
        else:
            from qualify_api.creative.vendor_recovery import OMNIHUMAN_STATES

            try:
                data = self.adapter.get_task(vendor_task_id, api_key=key.api_key)
            except Exception as exc:
                ended = self._unreachable(job, row, exc) if preview else None
                if ended is None:
                    raise
                return TaskPoll(ended)
            status = OMNIHUMAN_STATES.get(str(data.get("status") or ""), "unknown")
            if preview:
                status = self._answered(job, row, status)
        if status == "running":
            with tenant_session(job.tenant_id) as session:
                session.execute(
                    text("""
                    UPDATE creative_jobs SET running_at=COALESCE(running_at,:now) WHERE id=:j
                """),
                    {"j": job.job_id, "now": datetime.now(UTC)},
                )
        # A job waiting on the vendor is alive; the reaper counts silence, not age.
        self._stamp_started(job)
        return TaskPoll(status, 5)

    def _recovery(self, job: JobContext, row: Any) -> final_recovery.Recovery:
        return final_recovery.recovery_of(job.tenant_id, _final_asset(row["phase"]), job.job_id)

    def _unreachable(self, job: JobContext, row: Any, exc: Exception) -> str | None:
        """How a try ends when the vendor cannot say (m-25419928): it does not know the task
        of a final being recovered (`finish` says whether that is final), or the file could
        not be downloaded any more even if it answered. None: ask again later."""
        if job.kind != q.KIND_FINAL:
            return self._preview_unreachable(job, row, exc)
        recovery = self._recovery(job, row)
        if recovery.overdue(datetime.now(UTC), job.submitted_at):
            return QUALIFY_TIMEOUT
        if isinstance(exc, ArkAPIError) and exc.status_code == 404:
            if recovery.since is not None:
                final_recovery.record_missing(job.tenant_id, _final_asset(row["phase"]), job.job_id)
            if recovery.since is not None or recovery.closing or recovery.settled:
                return _UNKNOWN
        return None

    def _answered(self, job: JobContext, row: Any, status: str) -> str:
        """The vendor answered about a video that is not a final: note it (m-25419940), and
        give up one still going past the cap counted from sending (Seedance and avatar)."""
        self._unanswered.pop(job.job_id, None)
        going = status in ("queued", "running")
        if going or status == "succeeded":
            preview_recovery.note_answer(job.tenant_id, job.job_id, row["request"], done=not going)
        if going and final_recovery.Recovery().overdue(
            datetime.now(UTC),
            job.submitted_at,
            ends=preview_recovery.task_ends(self.provider),
        ):
            return QUALIFY_TIMEOUT
        return status

    def _preview_overdue(self, job: JobContext, recovery: final_recovery.Recovery) -> bool:
        return recovery.overdue(
            datetime.now(UTC),
            job.submitted_at,
            preview_recovery.file_lives(self.provider),
            preview_recovery.task_ends(self.provider),
        )

    def _preview_unreachable(self, job: JobContext, row: Any, exc: Exception) -> str | None:
        """`_unreachable` for a video that is not a final (m-25419940). A 404 ends the try
        also before the worker ever gave up: the recovery counts them and bounds them."""
        avatar = self.provider == "omnihuman"
        if avatar and _refused_by_omnihuman(exc):
            return "failed"
        recovery = preview_recovery.recovery_in(row["request"], job.job_id)
        if self._preview_overdue(job, recovery):
            return QUALIFY_TIMEOUT
        if isinstance(exc, ArkAPIError) and exc.status_code == 404:
            return _UNKNOWN
        if avatar:
            unanswered = self._unanswered.pop(job.job_id, 0) + 1
            if unanswered >= MAX_CONSECUTIVE_POLL_ERRORS:
                self._silent.add(job.job_id)
                return _UNKNOWN
            self._unanswered[job.job_id] = unanswered
        return None

    def _close_preview_if_lost(
        self, job: JobContext, row: Any, vendor_task_id: str, status: str
    ) -> str | None:
        """m-25419940: how the job ends when this video will not come now — `preview_lost`
        (closed: spend and the step's error; the piece then fails and refunds by the usual
        path) or, for an avatar, `finish_failed` (its slot freed, the recovery asks again) —
        and None to go on as usual. A piece that no longer waits for it only gets the vendor's
        spend on record. Raises `TaskNotFound` while a 404 is not yet the last word."""
        silent = job.job_id in self._silent
        self._silent.discard(job.job_id)
        recovery = preview_recovery.recovery_in(row["request"], job.job_id)
        waits = preview_recovery.piece_waits(job.tenant_id, job.draft_id, job.revision)
        if not waits and status == "succeeded" and preview_recovery.recent(job.submitted_at):
            preview_recovery.record_unbilled(
                tenant_id=job.tenant_id,
                draft_id=job.draft_id,
                brand_id=row["brand_id"],
                usage=self._lost_usage(job, row, vendor_task_id, status),
            )
        if row["result"] is not None:
            return None
        if not waits and recovery.since is not None:
            pass  # given up once and nobody waits: nothing to bring, only to close
        elif silent:
            return q.FINISH_FAILED
        elif status == _UNKNOWN:
            if recovery.since is not None:
                recovery = preview_recovery.record_missing(job.tenant_id, job.job_id)
            if not (recovery.unknown_to_the_vendor() or self._preview_overdue(job, recovery)):
                if self.provider == "omnihuman":
                    return q.FINISH_FAILED
                raise TaskNotFound(vendor_task_id)
        elif status != QUALIFY_TIMEOUT:
            return None
        return self._close_preview(job, row, vendor_task_id, status)

    def _close_preview(self, job: JobContext, row: Any, vendor_task_id: str, status: str) -> str:
        preview_recovery.close_lost_preview(
            tenant_id=job.tenant_id,
            draft_id=job.draft_id,
            job_id=job.job_id,
            claim_token=job.claim_token,
            brand_id=row["brand_id"],
            usage=self._lost_usage(job, row, vendor_task_id, status),
        )
        return preview_recovery.PREVIEW_LOST

    def _bill_doubt(self, job: JobContext, row: Any, vendor_task_id: str) -> TaskPoll:
        """A final given up for doubtful, its seconds given back, whose id came later: it is
        not delivered nor given back again; only what the vendor billed is recorded."""
        _, _, key = self._request(job)
        try:
            state = self.adapter.poll(vendor_task_id, api_key=key.api_key)
        except Exception as exc:
            if isinstance(exc, ArkAPIError) and exc.status_code == 404:
                return TaskPoll("failed")  # the vendor never made it: nothing billed
            if not final_recovery.Recovery().overdue(datetime.now(UTC), job.submitted_at):
                raise
        else:
            if state.status not in TERMINAL_STATES:
                return TaskPoll(state.status, 5)
        final_recovery.record_spend(
            tenant_id=job.tenant_id,
            draft_id=job.draft_id,
            brand_id=row["brand_id"],
            usage=self._lost_usage(job, row, vendor_task_id, "succeeded"),
        )
        return TaskPoll("failed")

    def _lost_usage(
        self, job: JobContext, row: Any, vendor_task_id: str, status: str
    ) -> Sequence[Any]:
        """What the vendor billed for a video nobody will see: from its own answer (or the one
        already kept); estimated when it cannot be asked; nothing for a task it failed."""
        from qualify_api.creative.media import lost_final_usage, lost_preview_usage

        if status in _NOT_BILLED:
            return ()
        _, request, key = self._request(job)
        result: GenerationResult | None = None
        if row["result"] is not None:
            result = decode_result(row["result"], self.service._media._store)
        else:
            try:
                if self.provider == "seedance":
                    state = self.adapter.poll(vendor_task_id, api_key=key.api_key)
                    if state.status in _NOT_BILLED:
                        return ()
                    if state.status == "succeeded":
                        result = self.adapter.result(request, _with_a_link(state))
                else:
                    from qualify_api.creative.vendor_recovery import OMNIHUMAN_STATES

                    answer = dict(self.adapter.get_task(vendor_task_id, api_key=key.api_key))
                    state_name = OMNIHUMAN_STATES.get(str(answer.get("status") or ""), _UNKNOWN)
                    if state_name in _NOT_BILLED or (
                        # forgotten and never seen done: nothing was made
                        state_name == _UNKNOWN and not row["request"].get("seen_done")
                    ):
                        return ()
                    if state_name == "succeeded":
                        answer["task_id"] = vendor_task_id
                        result = self.adapter.result(request, answer)
            except Exception as exc:  # noqa: BLE001 — the estimate stands in for the answer
                if _refused_by_omnihuman(exc):
                    return ()
                logger.warning(
                    "creative.pipeline.lost_spend_estimated job_id=%s error_type=%s",
                    job.job_id,
                    type(exc).__name__,
                )
        if job.kind == q.KIND_FINAL:
            usage = lost_final_usage(
                self.service._pricing,
                self.adapter,
                request,
                task_id=vendor_task_id,
                result=result,
            )
        else:
            usage = lost_preview_usage(
                self.service._pricing,
                self.adapter,
                request,
                provider=self.provider,
                task_id=vendor_task_id,
                result=result,
            )
        return self.service._media_usage((usage,))

    def _close_lost(
        self,
        job: JobContext,
        row: Any,
        vendor_task_id: str,
        status: str,
        *,
        only_if_failed: bool = False,
    ) -> str:
        asset_id = _final_asset(row["phase"])
        if asset_id is None or job.draft_id is None:
            raise ValueError("not a final's job")
        closed = final_recovery.close_lost_final(
            tenant_id=job.tenant_id,
            draft_id=job.draft_id,
            job_id=job.job_id,
            claim_token=job.claim_token,
            asset_id=asset_id,
            brand_id=row["brand_id"],
            usage=self._lost_usage(job, row, vendor_task_id, status),
            only_if_failed=only_if_failed,
        )
        if not closed:
            raise TaskNotFound(vendor_task_id)  # the video waits for this job again
        return FINAL_LOST

    def finish(self, job: JobContext, vendor_task_id: str | None, status: str) -> str | None:
        row = self._step(job)
        recovery = final_recovery.Recovery()
        final = job.kind == q.KIND_FINAL and self.provider == "seedance"
        if final and vendor_task_id:
            recovery = self._recovery(job, row)
            if row["error"] in (None, "submitting"):
                # nothing of this job is delivered: the video is another order's, or it failed
                # and its seconds are back
                over = recovery.closing or (recovery.settled and row["result"] is None)
                if (
                    status == _UNKNOWN
                    and recovery.since is not None
                    and not (over or recovery.unknown_to_the_vendor())
                    and not recovery.overdue(datetime.now(UTC), job.submitted_at)
                ):
                    # ends this try, not the final: the next one asks again after its wait
                    raise TaskNotFound(vendor_task_id)
                if over or status in (_UNKNOWN, QUALIFY_TIMEOUT):
                    return self._close_lost(
                        job,
                        row,
                        vendor_task_id,
                        status,
                        # m-25434896: closed only for reading `failed`: asked again, locked
                        only_if_failed=recovery.settled and not recovery.closing,
                    )
        preview = job.kind != q.KIND_FINAL
        if preview and vendor_task_id and row["error"] in (None, "submitting"):
            ended = self._close_preview_if_lost(job, row, vendor_task_id, status)
            if ended is not None:
                return ended
        identity = {
            "t": job.tenant_id,
            "d": job.draft_id,
            "r": job.revision,
            "p": row["phase"],
            "s": row["step"],
        }
        if row["result"] is not None or row["error"] not in (None, "submitting"):
            return None
        if row["error"] == "submitting":
            # A task id on the queue proves acceptance even if the process died before
            # clearing the intent. Without an id we preserve an explicit uncertain
            # result, never silently submit it twice.
            with tenant_session(job.tenant_id) as session:
                session.execute(
                    text("""
                    UPDATE creative_pipeline_steps SET error=NULL
                    WHERE job_id=:j AND error='submitting'
                """),
                    {"j": job.job_id},
                )
            if vendor_task_id is None:
                status = "submission_uncertain"
        if status == "expired" and vendor_task_id is None and job.kind == q.KIND_FINAL:
            self._expire_final(job, row["phase"])
        data = None
        if status == "succeeded" and vendor_task_id:
            try:
                data = self._bring(job, vendor_task_id)
            except Exception:
                # m-25419928: the last try of a file that can no longer be downloaded
                if preview:
                    kept = preview_recovery.recovery_in(row["request"], job.job_id)
                    if self._preview_overdue(job, kept):
                        return self._close_preview(job, row, vendor_task_id, status)
                    if self.provider != "omnihuman":
                        raise
                    logger.warning("creative.pipeline.avatar_not_brought job_id=%s", job.job_id)
                    return q.FINISH_FAILED
                if not final or not recovery.overdue(datetime.now(UTC), job.submitted_at):
                    raise
                return self._close_lost(job, row, vendor_task_id, status)
        self.pipeline.complete_step(
            job.tenant_id,
            identity=identity,
            result=data,
            error=(
                None if data is not None else self._failed_with_code(job, vendor_task_id, status)
            ),
        )
        return None

    def _bring(self, job: JobContext, vendor_task_id: str) -> dict[str, Any]:
        """The result of a task that ended well, with its file kept in our store."""
        from qualify_api.creative.media import _http_download, generated_object_key

        _, request, key = self._request(job)
        if self.provider == "seedance":
            state = self.adapter.poll(vendor_task_id, api_key=key.api_key)
            result = self.adapter.result(request, state)
        else:
            answer = dict(self.adapter.get_task(vendor_task_id, api_key=key.api_key))
            answer["task_id"] = vendor_task_id
            result = self.adapter.result(request, answer)
        media = self.service._media
        data = encode_result(result, media._store, "", job.tenant_id)
        if result.media_url:
            raw_key = generated_object_key(
                job.tenant_id, job.draft_id, job.revision, f"queue-{job.job_id}.bin"
            )
            # A crash after keeping bytes but before PG must not require a live vendor URL.
            checkpoint = getattr(media._store, "checkpoint_download", None)
            if checkpoint is not None:
                checkpoint(job.tenant_id, raw_key, result.media_url)
            else:
                # Small in-memory/local stores used by engine callers and tests.
                # Production's R2 store always streams through checkpoint_download.
                try:
                    raw = media._store.read(raw_key)
                except Exception:
                    raw = _http_download(result.media_url)
                    keep = getattr(media._store, "keep", None)
                    if keep is not None:
                        if not keep(job.tenant_id, raw_key, raw, "video/mp4"):
                            raise RuntimeError("could not checkpoint the paid video")
                    else:
                        media._store.write(raw_key, raw)
            data["checkpoint_media"] = raw_key
        return data

    def _failed_with_code(self, job: JobContext, vendor_task_id: str | None, status: str) -> str:
        """VE-09, parts only: a preview task Seedance ended `failed` keeps the vendor's code in the
        step (`failed: <code>`), so the preparation's re-run says why — a real person
        refused is `refused_face`, not a provider error. Read with one status GET (not
        billed); without it the step says `failed`, as before."""
        if status != "failed" or not vendor_task_id or job.kind == q.KIND_FINAL:
            return status
        if self.provider != "seedance" or not _is_part(job):
            return status
        try:
            _, _, key = self._request(job)
            code = getattr(
                self.adapter.poll(vendor_task_id, api_key=key.api_key), "error_code", None
            )
        except Exception as exc:  # noqa: BLE001 — the reason is a nicety, the failure is not
            logger.warning(
                "creative.pipeline.failure_code_unread job_id=%s error_type=%s",
                job.job_id,
                type(exc).__name__,
            )
            return status
        return f"{status}: {code}" if code else status

    def _expire_final(self, job: JobContext, phase: str) -> None:
        """Fail only this revision's asset, without credentials or any vendor call."""
        asset_id = UUID(phase.split(":", 1)[1].split("@", 1)[0])
        with tenant_unit_of_work(job.tenant_id), tenant_session(job.tenant_id) as session:
            current = session.execute(
                text("""
                SELECT a.id FROM image_assets a
                JOIN content_drafts d ON d.id=a.draft_id AND d.tenant_id=a.tenant_id
                JOIN creative_jobs j ON j.draft_id=d.id AND j.tenant_id=d.tenant_id
                WHERE j.id=:j AND j.claim_token=:token AND j.status='claimed'
                  AND j.vendor_task_id IS NULL
                  AND a.id=:a AND a.position=:pos
                  AND coalesce((a.params->'draft'->>'final_attempt')::int,0)=j.final_attempt
                FOR UPDATE OF a,d,j
                """),
                {
                    "j": job.job_id,
                    "token": job.claim_token,
                    "a": asset_id,
                    "pos": job.position,
                },
            ).scalar_one_or_none()
            if current is None or not _order_holds(session, job, asset_id):
                raise ValueError("expired final no longer belongs to this claim")
            session.execute(
                text("""
                UPDATE image_assets
                SET params=jsonb_set(COALESCE(params, '{}'::jsonb), '{draft}',
                    COALESCE(params->'draft', '{}'::jsonb) || CAST(:changes AS jsonb))
                WHERE id=:a
                """),
                {
                    "a": asset_id,
                    "changes": json.dumps(
                        {
                            "status": "failed",
                            "error": FINAL_EXPIRED_TEXT,
                        }
                    ),
                },
            )
            if self.service._creations is not None:
                self.service._creations.refund_final(
                    tenant_id=job.tenant_id,
                    draft_id=job.draft_id,
                    revision=job.revision,
                    reason="draft_expired",
                    asset_ids=(asset_id,),
                )


def _order_holds(session: Any, job: JobContext, asset_id: UUID) -> bool:
    """The piece is at the revision that ordered this final, or the order stands since."""
    revision = session.execute(
        text("SELECT revision FROM content_drafts WHERE id=:d"), {"d": job.draft_id}
    ).scalar()
    if revision == job.revision:
        return True
    from qualify_api.creative.final_retries import final_phase

    attempt = session.execute(
        text("SELECT final_attempt FROM creative_jobs WHERE id=:j"), {"j": job.job_id}
    ).scalar_one()
    return order_stands(
        session,
        draft_id=job.draft_id,
        revision=job.revision,
        asset_id=asset_id,
        phase=final_phase(asset_id, attempt),
    )


def _final_asset(phase: str) -> UUID | None:
    """The asset of a `final:<uuid>[@attempt]` phase, or None for any other name."""
    if not phase.startswith("final:"):
        return None
    try:
        return UUID(phase.split(":", 1)[1].split("@", 1)[0])
    except ValueError:
        return None


#: How long a stopping worker waits for a join in flight before abandoning it (Docker
#: gives `stop_grace_period`; the join is redone or reused on the next start).
JOIN_SHUTDOWN_GRACE_SECONDS = 20.0


class BackgroundJoins:
    """VE-10a: the parents' joins off the worker's main loop — ONE at a time, on its own
    daemon thread, so `claim_round`, `recover` and the heartbeat (`monitor.beat`) keep
    running while a slow arm64 encodes. The thread owns the run it was handed: it keeps
    its lease alive (`lease_kept`) and releases it when done (marked prepared only when
    the join finished). A stopping worker waits `JOIN_SHUTDOWN_GRACE_SECONDS`, then
    abandons it: renewals stop and the lease is released NOT done, so the next start
    redoes the join or reuses its file (the key is its fingerprint; the save is one
    transaction fenced by the lease, so an abandoned thread can never write after)."""

    def __init__(self, store: PipelineStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._run: Any = None
        self._halt = threading.Event()

    def busy(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self, run: Any, work: Callable[[Any], object]) -> bool:
        """Run `work(run)` in the background; False (nothing started) while another
        join is in flight or after shutdown. `work` gets the RUN — everything it
        needs (tenant, draft) comes from it, never from the caller's loop variables,
        which have moved on by the time the thread runs."""
        with self._lock:
            if self.busy() or self._halt.is_set():
                return False

            def body() -> None:
                completed = False
                try:
                    with preparing(run), lease_kept(self.store, run, halt=self._halt):
                        work(run)
                    completed = True
                except LocalVideoWait as wait:
                    # m-25103284: a part's final composed off the loop waits for a local
                    # assembly holding the heavy-video gate — made on a later pass
                    hold(run.draft_id, wait.retry_after_s)
                    logger.info(
                        "creative.pipeline.local_waits draft_id=%s reason=%s",
                        run.draft_id,
                        type(wait).__name__,
                    )
                except Exception as exc:
                    logger.error(
                        "creative.pipeline.preparation_failed draft_id=%s error_type=%s",
                        run.draft_id,
                        type(exc).__name__,
                    )
                finally:
                    self.store.release(run, completed=completed)

            self._run = run
            self._thread = threading.Thread(target=body, name="creative-join", daemon=True)
            self._thread.start()
            return True

    def shutdown(self, timeout: float | None = JOIN_SHUTDOWN_GRACE_SECONDS) -> bool:
        """Stop taking joins; wait for the one in flight (`timeout=None`: as long as it
        takes, `--once`). True when none is left running."""
        from qualify_creative.video.join_child import WORKER_STOPPING  # noqa: PLC0415

        with self._lock:
            if timeout is not None:
                self._halt.set()
                # a join child killed from here on is not lost to its part (VE-10b)
                WORKER_STOPPING.set()
            thread, run = self._thread, self._run
        if thread is None:
            return True
        thread.join(timeout)
        if not thread.is_alive():
            return True
        self._halt.set()
        logger.warning(
            "creative.pipeline.join_abandoned draft_id=%s (redone or reused on next start)",
            run.draft_id,
        )
        try:
            self.store.release(run, completed=False)  # token-matched: never another's
        except Exception as exc:  # noqa: BLE001 — the lease then just runs out
            logger.warning(
                "creative.pipeline.join_release_failed error_type=%s", type(exc).__name__
            )
        return False


class PipelinePreparation:
    def __init__(
        self,
        service: Any,
        store: PipelineStore,
        tenant_ids: Sequence[UUID] | None,
        *,
        background_joins: bool = False,
        stop: threading.Event | None = None,
    ) -> None:
        self.service, self.store, self.tenant_ids = service, store, tenant_ids
        #: m-25382874: set on SIGTERM; a pass then starts no further run (the one in
        #: flight ends and saves)
        self.stop = stop or threading.Event()
        #: VE-10a: the worker loop joins in the background (one at a time); tests and the
        #: memory harness join inline, the same code on the calling thread
        self.joins = BackgroundJoins(store) if background_joins else None
        #: m-24921081: built on the first `generation` run (`_after_generation`)
        self.parts_requests: Any = None

    def shutdown(self, timeout: float | None = JOIN_SHUTDOWN_GRACE_SECONDS) -> bool:
        """The worker is stopping: wait for (or abandon) the join in flight."""
        if timeout is not None:
            from qualify_creative.video.join_child import WORKER_STOPPING  # noqa: PLC0415

            WORKER_STOPPING.set()  # also for an inline join (tests, the memory harness)
        return True if self.joins is None else self.joins.shutdown(timeout)

    def __call__(self) -> None:
        if self.tenant_ids is None:
            # Only opaque queue metadata crosses tenants. Content is always read again
            # through the owning tenant door, never this restricted worker role.
            with creative_worker_session() as session:
                tenants = (
                    session.execute(text("SELECT DISTINCT tenant_id FROM creative_jobs"))
                    .scalars()
                    .all()
                )
        else:
            tenants = self.tenant_ids
        # m-25042483: a local video waiting for its sources' normalization is held out
        # of the pass for a while — it never takes the turn of the pieces behind it
        waiting = [str(draft_id) for draft_id in held()]
        for tenant_id in tenants:
            with tenant_session(tenant_id) as session:
                runs = (
                    session.execute(
                        text("""
                    SELECT draft_id,revision,phase FROM creative_pipeline_runs
                    WHERE dirty_version > prepared_version
                      AND draft_id <> ALL(CAST(:waiting AS uuid[]))
                    ORDER BY draft_id,revision,phase LIMIT 20
                """),
                        {"waiting": waiting},
                    )
                    .mappings()
                    .all()
                )
            for item in runs:
                if self.stop.is_set():
                    return
                if item["phase"] in _JOIN_PHASES and self.joins is not None and self.joins.busy():
                    continue  # one join at a time: this one waits for the next pass
                queued_asset = _final_asset(item["phase"])
                if (
                    queued_asset is not None
                    and self.joins is not None
                    and self.joins.busy()
                    and self._final_composes(tenant_id, item["draft_id"], queued_asset)
                ):
                    # m-25103284: one heavy job at a time — a part's composed final waits
                    # for the next pass without being claimed (an ordinary final goes on)
                    continue
                run = self.store.acquire(
                    tenant_id, item["draft_id"], item["revision"], item["phase"]
                )
                if run is None:
                    continue
                run.stop = self.stop  # no further paid step of this piece after SIGTERM
                completed = handed = False
                try:
                    draft = self.service._repo.get_draft(tenant_id=tenant_id, draft_id=run.draft_id)
                    asset_id = _final_asset(run.phase)
                    if draft is None or (
                        draft.revision != run.revision
                        and (asset_id is None or not self._stands(run, asset_id))
                    ):
                        completed = True
                        continue
                    if (
                        run.phase != "generation"
                        and run.phase != CLIP_FINAL_PHASE
                        and run.phase not in _JOIN_PHASES
                        and asset_id is None
                    ):
                        # VE-10a: a phase this worker does not know is failed ONCE —
                        # done, logged — never retried in a loop as a preparation error
                        logger.error(
                            "creative.pipeline.unknown_phase draft_id=%s phase=%s",
                            run.draft_id,
                            run.phase,
                        )
                        completed = True
                        continue
                    if run.phase in _JOIN_PHASES and self.joins is not None:
                        # the thread owns the run (and its release) from here on
                        handed = self.joins.start(run, self._join_run)
                        continue
                    if (
                        asset_id is not None
                        and self.joins is not None
                        and self._final_composes(run.tenant_id, run.draft_id, asset_id)
                    ):
                        # m-25103284: a part's final composed again takes minutes (10-bit
                        # H.265): off the loop, one heavy job at a time, its lease kept —
                        # so `claim_round`, `recover` and the heartbeat keep running. Busy:
                        # released not done, taken on a later pass
                        handed = self.joins.start(run, self._final_run)
                        continue
                    with preparing(run):
                        if run.phase == "generation":
                            self.service.run_generation(tenant_id=tenant_id, draft_id=run.draft_id)
                        elif run.phase == CLIP_FINAL_PHASE:
                            # m-25129408: an approved Clip assembled again with its AI
                            # children's finals — a local assembly (cost 0) on this loop,
                            # as a local Clip's generation is: it takes the heavy-video
                            # gate itself (`assembling`, it waits for a part join in
                            # flight) and its lease is kept alive while it encodes
                            with lease_kept(self.store, run):
                                self.service.run_clip_final(
                                    tenant_id=tenant_id, clip_id=run.draft_id
                                )
                        elif run.phase in _JOIN_PHASES:
                            # VE-10a/VE-10b: the parent of a video by parts joins its parts'
                            # previews or raw finals (local, cost 0); it has no job of its
                            # own to settle. The encode can outlast the lease: kept alive.
                            with lease_kept(self.store, run):
                                self._join_run(run)
                        else:
                            self.service.run_queued_final(
                                tenant_id=tenant_id, draft_id=run.draft_id, asset_id=asset_id
                            )
                    if run.phase not in _JOIN_PHASES and run.phase != CLIP_FINAL_PHASE:
                        self._settle_local(run)
                    if run.phase == "generation":
                        # m-24921081: a video by parts whose owner asked for its parts
                        # gets them now — no screen open, first generation only. A
                        # refusal is kept on the parent; an error is logged and the run
                        # still completes (never retried in a loop): the owner asks
                        # again from the screen («Crear las que faltan», `request_parts`)
                        self._after_generation_safely(run)
                    completed = True
                except WorkerStopping:
                    # released not done: the next worker resumes it from its saved steps
                    logger.info("creative.pipeline.stopped_midway draft_id=%s", run.draft_id)
                except RenderWait:
                    # m-25040499: the piece waits for the render service (logged there at
                    # WARNING, once a minute): not a failed preparation, retried next pass
                    pass
                except LocalVideoWait as wait:
                    hold(run.draft_id, wait.retry_after_s)
                    # m-25042483: a local video waits — for the part join in flight
                    # (`LocalAssemblyWait`) or for its sources' normalization on the
                    # media-worker (`LocalSourceNormalizing`): not a failed preparation,
                    # made on a later pass, nothing said to the owner
                    logger.info(
                        "creative.pipeline.local_waits draft_id=%s reason=%s",
                        run.draft_id,
                        type(wait).__name__,
                    )
                except Exception as exc:
                    logger.error(
                        "creative.pipeline.preparation_failed draft_id=%s error_type=%s",
                        run.draft_id,
                        type(exc).__name__,
                    )
                finally:
                    if not handed:
                        self.store.release(run, completed=completed)

    def _stands(self, run: Any, asset_id: UUID) -> bool:
        """m-25418467: a final ordered before the piece's text changed is still its final."""
        with tenant_session(run.tenant_id) as session:
            return order_stands(
                session,
                draft_id=run.draft_id,
                revision=run.revision,
                asset_id=asset_id,
                phase=run.phase,
            )

    def _after_generation_safely(self, run: Any) -> None:
        """`_after_generation`, never failing the `generation` run it follows. When it
        breaks before keeping an outcome, `refused="error"` is kept on the parent (its
        own session) so the screen never waits forever; a second failure is only logged."""
        try:
            self._after_generation(run)
        except Exception:
            logger.exception("creative.pipeline.parts_request_failed draft_id=%s", run.draft_id)
            try:
                if self.parts_requests is not None:
                    self.parts_requests.record_failure(
                        tenant_id=run.tenant_id, parent_id=run.draft_id
                    )
            except Exception:
                logger.exception(
                    "creative.pipeline.parts_request_unrecorded draft_id=%s", run.draft_id
                )

    def _after_generation(self, run: Any) -> None:
        """The parts the owner asked for when he created a video by parts (UI-6): made
        once its text passed, the outcome kept on the parent (`part_request`). Outside
        the preparation's context: the parts are new drafts with their own jobs."""
        from qualify_api.creative.part_request import PartsRequests  # noqa: PLC0415

        if self.parts_requests is None:
            self.parts_requests = PartsRequests(self.service)
        self.parts_requests.after_generation(tenant_id=run.tenant_id, parent_id=run.draft_id)

    def _join(self, tenant_id: UUID, parent_id: UUID) -> None:
        run_join(self.service._media, tenant_id, parent_id)

    def _join_run(self, run: Any) -> None:
        """The join of `run`: its own tenant and parent, bound from the run (never from
        the loop's variables) — the preview (`join`) or the 1080p final (`join_final`)."""
        # m-25042483: never alongside a local assembly (it waits for this one to end)
        with joining():
            if run.phase == JOIN_FINAL_PHASE:
                run_join_final(self.service._media, run.tenant_id, run.draft_id)
            else:
                self._join(run.tenant_id, run.draft_id)

    def _final_composes(self, tenant_id: UUID, draft_id: UUID, asset_id: UUID) -> bool:
        """Whether a queued final is a part's raw 1080p composed again (m-25103284)."""
        check = getattr(self.service, "queued_final_composes", None)
        if not callable(check):
            return False
        return bool(check(tenant_id=tenant_id, draft_id=draft_id, asset_id=asset_id))

    def _final_run(self, run: Any) -> None:
        """A queued final made on the background thread (m-25103284): its own tenant,
        draft and asset, bound from the run, as the inline path makes it."""
        asset_id = _final_asset(run.phase)
        if asset_id is None:
            return
        self.service.run_queued_final(
            tenant_id=run.tenant_id, draft_id=run.draft_id, asset_id=asset_id
        )
        self._settle_local(run)

    def _settle_local(self, run: Any) -> None:
        """Image/copy-only jobs finish in preparation; videos are settled by executors."""
        with tenant_session(run.tenant_id) as session:
            session.execute(
                text("""
                UPDATE creative_jobs j SET status=CASE WHEN d.status='failed' THEN 'failed'
                    ELSE 'succeeded' END, finished_at=:now
                FROM content_drafts d
                WHERE j.tenant_id=:t AND j.draft_id=:d AND j.revision=:r
                  AND j.draft_id=d.id AND j.kind<>'final' AND j.status='queued'
                  AND d.status IN ('generated','failed')
                  AND NOT EXISTS (SELECT 1 FROM creative_pipeline_steps s WHERE s.job_id=j.id)
            """),
                {**run.params(), "now": datetime.now(UTC)},
            )
