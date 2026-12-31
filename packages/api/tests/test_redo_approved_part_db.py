"""m-25460059: «Rehacer esta parte» of a Clip that went back to «Por aprobar»: its parts
are still `approved`, and the final of the version replaced is retired as in a video by
parts."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from typing import Any
from uuid import UUID

import pytest
from qualify_creative.schemas import ClipLogo, CopyPayload
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.failed_final_discard import discard_failed_final
from qualify_api.creative.parts import PART_FINAL_IN_FLIGHT_TEXT
from qualify_api.creative.queue_visibility import cancel_queued

from . import test_clip_mixed_db as mixed
from .test_charge_again_db import _assets, _final_fails, _mixed_clip, _set_job
from .test_clip_ai_part_actions_db import _Made
from .test_clip_cancel_db import _approve as _approve_made
from .test_clip_cancel_db import _family
from .test_unfinishable_db import (
    _at_once,
    _dies,
    _job_is,
    _set_block,
    _settle,
    _used,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
)
from .test_unsent_finals_db import _claim, _due, _jobs

pytestmark = pytest.mark.db

__all__ = [  # fixtures used by name
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
]


class _Clip:
    """The mixed Clip approved: its finals queued. `part`: the AI part made again."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.world, self.clip, self.variant, self.children = _mixed_clip(monkeypatch)
        self.tenant, self.user = self.world["tenant"], self.world["user"]
        self.content = self.world["content"]
        self.part = self.children[0]
        self.approve()
        self.total = _used(self.world)
        self.seconds = self.charges(self.part)[0][3]
        assert 0 < self.seconds < self.total

    def approve(self) -> None:
        (variant,) = self.content.repository.variants_for(tenant_id=self.tenant, draft_id=self.clip)
        self.content.approve(
            tenant_id=self.tenant, draft_id=self.clip, variant_id=variant.id, user_id=self.user
        )

    def status(self, draft: UUID) -> str:
        return self.content.repository.get_draft(tenant_id=self.tenant, draft_id=draft).status

    def charges(self, draft: UUID) -> list[tuple[Any, ...]]:
        with tenant_session(self.tenant) as session:
            return [
                tuple(row)
                for row in session.execute(
                    text(
                        "SELECT revision, status, videos, video_seconds, "
                        "cardinality(final_refunded_assets), final_refund_reason "
                        "FROM creation_charges WHERE draft_id = :d ORDER BY revision"
                    ),
                    {"d": draft},
                )
            ]

    def everything(self) -> Any:
        return (
            _family(self.tenant, self.clip),
            [self.charges(c) for c in self.children],
            _used(self.world),
        )

    def final_made(self, child: UUID) -> None:
        _job_is(self.tenant, child, "succeeded")
        key = f"t/{self.tenant}/generated/{child}/f.mp4"
        made = (
            {"status": "final_ready", "final_object_key": key}
            if child == self.children[2]
            else {"status": "part_final", "part_final_key": key}
        )
        _set_block(self.content, self.tenant, child, made)

    def final_failed(self) -> None:
        _final_fails(self.tenant, self.part, "vendor_failed")
        _set_block(self.content, self.tenant, self.part, {"status": "failed", "error": "no salió"})

    def edit_text(self) -> None:
        (variant,) = self.content.repository.variants_for(tenant_id=self.tenant, draft_id=self.clip)
        assert not self.content.edit_variant(
            tenant_id=self.tenant,
            variant_id=variant.id,
            copy=CopyPayload.model_validate({**variant.copy, "caption": "Otro texto"}),
            user_id=self.user,
        )

    def restore_version(self) -> None:
        draft = self.content.repository.get_draft(tenant_id=self.tenant, draft_id=self.clip)
        self.content.restore_version(
            tenant_id=self.tenant, draft_id=self.clip, version_id=draft.active_version_id
        )

    def discard_and_restore(self) -> None:
        discard_failed_final(
            tenant_id=self.tenant,
            draft_id=self.clip,
            user_id=self.user,
            reason="no",
            service=self.content,
        )
        self.restore_version()

    def redo(self) -> UUID:
        return ClipAiPartActions(self.content).redo_part(
            tenant_id=self.tenant, user_id=self.user, clip_id=self.clip, part_id=self.part
        )

    def made_again(self) -> None:
        """The part's new version and the Clip assembled with it, waiting for approval."""
        mixed._part_made(self.world, self.part)
        repo = self.content.repository
        record = repo.get_draft(tenant_id=self.tenant, draft_id=self.clip)
        asked = repo.get_brief(tenant_id=self.tenant, brief_id=record.brief_id)
        fresh, _ = self.content._clip_children_ready(self.tenant, record, asked)  # noqa: SLF001
        scene = self.children[2]
        (asset,) = _assets(self.tenant, scene)
        laid = {"character_scenes": [{"draft_id": str(scene), "asset_id": str(asset)}]}
        key = f"t/{self.tenant}/generated/{self.clip}/r2/local.mp4"
        mixed._finish(self.world, fresh.id, mixed._video(key, "qualify", {"local": laid}))

    def made_again_around_the_old_video(self) -> None:
        """The Clip's new version assembled with the part's previous video."""
        repo = self.content.repository
        record = repo.get_draft(tenant_id=self.tenant, draft_id=self.clip)
        if record.status != "drafting":
            return
        asked = repo.get_brief(tenant_id=self.tenant, brief_id=record.brief_id)
        fresh, _ = self.content._clip_children_ready(self.tenant, record, asked)  # noqa: SLF001
        scene = self.children[2]
        (asset,) = _assets(self.tenant, scene)
        laid = {"character_scenes": [{"draft_id": str(scene), "asset_id": str(asset)}]}
        key = f"t/{self.tenant}/generated/{self.clip}/r2/local.mp4"
        mixed._finish(self.world, fresh.id, mixed._video(key, "qualify", {"local": laid}))

    def approve_as_said(self) -> None:
        """Approving uses what «Al aprobar usas…» says, and a second tap nothing."""
        said = self.content.approval_videos(tenant_id=self.tenant, draft_id=self.clip)
        before = _used(self.world)
        self.approve()
        expected = 0 if said is None else said[0]  # None: approving uses nothing
        assert _used(self.world) - before == expected
        self.approve()
        assert _used(self.world) - before == expected


_BACK: dict[str, Callable[[_Clip], None]] = {
    "text_edited": _Clip.edit_text,
    "version_restored": _Clip.restore_version,
}


@pytest.mark.parametrize("final", ["queued", "failed", "made"])
@pytest.mark.parametrize("back", sorted(_BACK))
def test_a_part_of_a_clip_back_at_the_gate_is_made_again_db(
    monkeypatch: pytest.MonkeyPatch, back: str, final: str
) -> None:
    clip = _Clip(monkeypatch)
    if final == "made":
        clip.final_made(clip.part)
    elif final == "failed":
        clip.final_failed()
    _BACK[back](clip)
    assert (clip.status(clip.clip), clip.status(clip.part)) == ("generated", "approved")
    others = [clip.charges(c) for c in clip.children[1:]]

    clip.redo()
    assert clip.status(clip.part) == "drafting"
    given = 0 if final == "made" else clip.seconds
    # once, whether going back to the gate or making it again withdrew it
    assert _used(clip.world) == clip.total - given
    assert clip.charges(clip.part)[0][4] == (0 if final == "made" else 1)
    if final == "queued":
        assert _jobs(clip.tenant, clip.part)[0][0] == "cancelled"
    assert [clip.charges(c) for c in clip.children[1:]] == others

    clip.made_again()
    clip.approve_as_said()
    assert _used(clip.world) == clip.total + (clip.seconds if final == "made" else 0)
    assert [clip.charges(c) for c in clip.children[1:]] == others


@pytest.mark.parametrize("final", ["failed", "made"])
def test_a_part_of_a_discarded_and_restored_clip_is_made_again_db(
    monkeypatch: pytest.MonkeyPatch, final: str
) -> None:
    clip = _Clip(monkeypatch)
    failing = clip.children[1] if final == "made" else clip.part
    for child in clip.children[:3]:
        if child != failing:
            clip.final_made(child)
    _final_fails(clip.tenant, failing, "vendor_failed")
    _set_block(clip.content, clip.tenant, failing, {"status": "failed", "error": "no salió"})
    clip.discard_and_restore()
    assert _used(clip.world) == 0

    clip.redo()
    assert _used(clip.world) == 0  # nothing given back twice
    clip.made_again()
    clip.approve_as_said()
    assert _used(clip.world) == clip.total


def test_making_a_part_again_keeps_the_clips_logo_db(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = _Clip(monkeypatch)
    clip.edit_text()
    repo = clip.content.repository

    def brief() -> Any:
        record = repo.get_draft(tenant_id=clip.tenant, draft_id=clip.clip)
        return repo.get_brief(tenant_id=clip.tenant, brief_id=record.brief_id)

    before = brief()
    key = f"brand/{clip.tenant}/logo.png"
    place = ClipLogo(x=0.8, y=0.1, width=0.2)
    media = before.media.model_copy(update={"brand_logo_key": key, "clip_logo": place})
    repo.replace_brief(
        tenant_id=clip.tenant,
        draft_id=clip.clip,
        user_id=clip.user,
        brief=before.model_copy(update={"media": media}),
    )
    clip.redo()
    after = brief().media
    assert (after.brand_logo_key, after.clip_logo) == (key, place)


def test_a_part_cancelled_by_the_close_is_made_again_giving_nothing_twice_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _Clip(monkeypatch)
    _dies(clip.content, clip.tenant, clip.children[1], "lost")
    _settle(clip.content, clip.tenant, clip.clip)
    closed = [clip.charges(c) for c in clip.children]
    assert _used(clip.world) == 0
    clip.edit_text()

    clip.redo()
    assert _used(clip.world) == 0
    assert [clip.charges(c) for c in clip.children[1:]] == closed[1:]
    assert clip.charges(clip.part)[0] == closed[0][0]


def test_a_final_on_its_way_refuses_and_writes_nothing_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _Clip(monkeypatch)
    _set_job(clip.tenant, clip.part, "submitted", "cgt-sent")
    clip.edit_text()
    before = clip.everything()
    with pytest.raises(ClipAiPartsRefused) as refused:
        clip.redo()
    assert (refused.value.code, refused.value.owner_message) == (
        "part_final_in_flight",
        PART_FINAL_IN_FLIGHT_TEXT,
    )
    assert clip.everything() == before
    with tenant_session(clip.tenant) as session:  # out of the vendor's pool
        session.execute(
            text("UPDATE creative_jobs SET status='succeeded' WHERE kind='final' AND draft_id=:d"),
            {"d": clip.part},
        )


def test_a_failure_half_way_writes_nothing_db(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = _Clip(monkeypatch)
    clip.edit_text()
    before = clip.everything()

    def boom(*_args: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(ClipAiPartActions, "_restart_part", boom)
    with pytest.raises(RuntimeError, match="boom"):
        clip.redo()
    assert clip.everything() == before


def test_two_taps_at_once_charge_and_give_back_once_db(monkeypatch: pytest.MonkeyPatch) -> None:
    clip = _Clip(monkeypatch)
    clip.edit_text()
    results = _at_once(clip.redo, clip.redo)
    assert all(r == clip.part or isinstance(r, ClipAiPartsRefused) for r in results), results
    assert len(clip.charges(clip.part)) == 2
    assert _used(clip.world) == clip.total - clip.seconds


@pytest.mark.parametrize("first", ["send", "redo"])
def test_making_it_again_against_the_send_of_its_final_db(
    monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    clip = _Clip(monkeypatch)
    clip.edit_text()
    _due(clip.tenant, clip.part)
    if first == "send":
        assert _claim(clip.tenant, clip.part) is not None
        with pytest.raises(ClipAiPartsRefused, match="part_final_in_flight"):
            clip.redo()
        assert _used(clip.world) == clip.total
    else:
        inside, go = Event(), Event()
        real = ClipAiPartActions._restart_part  # noqa: SLF001

        def held(*args: Any) -> None:
            inside.set()  # retired, not committed
            assert go.wait(timeout=30)
            real(*args)

        monkeypatch.setattr(ClipAiPartActions, "_restart_part", held)
        with ThreadPoolExecutor(max_workers=2) as pool:
            redoing = pool.submit(clip.redo)
            assert inside.wait(timeout=60)
            assert pool.submit(_claim, clip.tenant, clip.part).result(timeout=30) is None
            go.set()
            redoing.result(timeout=60)
        assert _claim(clip.tenant, clip.part) is None
        assert _used(clip.world) == clip.total - clip.seconds
    if first == "send":
        _job_is(clip.tenant, clip.part, "failed", "failed")  # out of the vendor's pool


def test_cancelling_the_change_gives_the_version_back_without_charging_more_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _Clip(monkeypatch)
    clip.edit_text()
    clip.redo()
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)
    assert clip.status(clip.clip) == "generated"
    clip.approve_as_said()
    assert _used(clip.world) == clip.total


def test_the_way_a_part_is_made_changes_on_a_clip_back_at_the_gate_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = _Made(monkeypatch, entries=2)
    _approve_made(made)
    part = made.parts[1]
    made.content.restore_version(
        tenant_id=made.tenant, draft_id=made.clip, version_id=made.draft().active_version_id
    )
    assert made.repo.get_draft(tenant_id=made.tenant, draft_id=part).status == "approved"
    made.world["actions"].change_part_mode(**made.args(part), mode="reference")
    assert made.repo.get_draft(tenant_id=made.tenant, draft_id=part).status == "drafting"


def _doubted(monkeypatch: pytest.MonkeyPatch) -> _Clip:
    """A part's final in doubt, the Clip back at the gate and the part asked again."""
    clip = _Clip(monkeypatch)
    _dies(clip.content, clip.tenant, clip.part, "uncertain")
    clip.edit_text()
    clip.redo()
    return clip


def _did_not_come_out(clip: _Clip) -> None:
    child = clip.content.repository.get_draft(tenant_id=clip.tenant, draft_id=clip.part)
    clip.content._keep_previous_version(  # noqa: SLF001
        tenant_id=clip.tenant, draft=child, usage=[], spent=Decimal(0)
    )
    clip.made_again_around_the_old_video()


def _cancelled(clip: _Clip) -> None:
    assert cancel_queued(tenant_id=clip.tenant, draft_id=clip.clip)


def _attempts(clip: _Clip, draft: UUID) -> list[tuple[int, int, str]]:
    with tenant_session(clip.tenant) as session:
        return [
            tuple(row)
            for row in session.execute(
                text(
                    "SELECT revision, final_attempt, status FROM creative_jobs "
                    "WHERE kind = 'final' AND draft_id = :d ORDER BY revision, final_attempt"
                ),
                {"d": draft},
            )
        ]


@pytest.mark.parametrize("back", [_cancelled, _did_not_come_out], ids=["cancelled", "failed"])
def test_a_final_in_doubt_is_not_asked_again_when_the_old_video_comes_back_db(
    monkeypatch: pytest.MonkeyPatch, back: Callable[[_Clip], None]
) -> None:
    clip = _doubted(monkeypatch)
    back(clip)
    assert clip.status(clip.part) == "generated"
    jobs, used = _jobs(clip.tenant, clip.part), _used(clip.world)
    assert clip.content.approval_videos(tenant_id=clip.tenant, draft_id=clip.clip) is None
    clip.approve()
    assert (_jobs(clip.tenant, clip.part), _used(clip.world)) == (jobs, used)
    view = clip.content.clip_final_view(tenant_id=clip.tenant, clip_id=clip.clip)
    # the words of an approved part in doubt
    assert view.state == "expired" and view.owner_text.startswith("No pudimos confirmar si")


def test_a_part_in_doubt_made_again_is_asked_and_charged_once_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _doubted(monkeypatch)
    ((revision, *old),) = _attempts(clip, clip.part)
    assert old == [0, "failed"]
    clip.made_again()
    clip.approve_as_said()
    assert _used(clip.world) == clip.total
    # the old one stays as it was; one more, at the new version's revision
    assert _attempts(clip, clip.part) == [(revision, 0, "failed"), (revision + 1, 0, "queued")]


@pytest.mark.parametrize("back", [_cancelled, _did_not_come_out], ids=["cancelled", "failed"])
@pytest.mark.parametrize("final", ["made", "failed"])
def test_the_old_video_back_keeps_or_asks_its_final_as_before_db(
    monkeypatch: pytest.MonkeyPatch, final: str, back: Callable[[_Clip], None]
) -> None:
    clip = _Clip(monkeypatch)
    if final == "made":
        clip.final_made(clip.part)
    else:
        clip.final_failed()
    clip.edit_text()
    clip.redo()
    back(clip)
    jobs = _jobs(clip.tenant, clip.part)
    clip.approve_as_said()
    assert _used(clip.world) == clip.total
    if final == "made":
        assert _jobs(clip.tenant, clip.part) == jobs
    else:
        assert _jobs(clip.tenant, clip.part)[-1][0] == "queued"
