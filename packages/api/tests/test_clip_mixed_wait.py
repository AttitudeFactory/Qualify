"""m-25354788 (ADR 50 §14, step 1): a Clip with avatar blocks AND «parte con IA» blocks waits
for both at once, and is assembled once.

The two waits are ONE: `plan_gate` and `ai_parts_gate` are judged on the same brief, with one
sign of life and one `ClipBlocksWait`. Each kind keeps its own 72 h and the Clip fails when
the first one runs out (the vistas previas of ALL its parts come back; the avatars were
charged nothing). Both kinds ready: ONE new brief, assembled once — `fit_plan` first, then
`resolve`. A Clip whose avatars and parts fail in the same pass gets ONE email, with one key
per Clip and pass (no migration: an `ai_part_failed` row whose `block_ids` end in the avatars).
A Clip with only one kind behaves as it always did.

Offline only: the Clip, its parts, its avatars and the outbox live in memory (the worlds of
`test_clip_ai_parts` and `test_clip_avatar_first_create`), the mailer is a double that
records, the clock is fixed."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import ClipAvatarSlot, ContentBrief, VideoTextLayer

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative import clip_avatar_mail as cm
from qualify_api.creative.fsm import DRAFTING, FAILED, GENERATED
from qualify_api.creative.service import ContentService
from qualify_api.creative.video_pipeline.ai_parts import CLIP_AI_PARTS_SWITCH
from qualify_api.mail import OutgoingMail
from qualify_api.mail import clip_ai_part as template

from . import test_clip_avatar_first_create as first_create
from .test_clip_ai_part_actions import _fail, _made_again
from .test_clip_ai_parts import (
    World,
    _brief_of,
    _charged,
    _clip,
    _create,
    _made,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_avatar import BOTH_ON, OWN_VIDEO, _presenter
from .test_clip_avatar_first_create import PlanStore
from .test_content_service import TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]

BASE = "https://app.qualify.test"
BUSINESS = "Arepas Doña Clotilde"
EMAIL = "clotilde.owner@example.org"
AUTH_USER = uuid4()


@pytest.fixture(autouse=True)
def _avatar_switches(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    """Both avatar kinds on in the worker's environment (the wait reads them there)."""
    for switch in BOTH_ON:
        monkeypatch.setenv(switch, "on")


class RecordingMailer:
    def __init__(self) -> None:
        self.sent: list[OutgoingMail] = []

    def send(self, mail: OutgoingMail) -> str | None:
        self.sent.append(mail)
        return f"resend-{len(self.sent)}"


class MixedOutbox(cm.MemoryAvatarFailureOutbox):
    """The in-memory outbox reading the Clip, its parts and its avatars live."""

    mixed: Mixed

    def clip_view(self, tenant_id: UUID, clip_id: UUID) -> cm.ClipView | None:
        world = self.mixed.world
        draft = world.repo.drafts.get(clip_id)
        if draft is None:
            return None
        brief = _brief_of(world, clip_id)
        return cm.ClipView(
            status=draft.status,
            business=BUSINESS,
            timezone="America/Bogota",
            plan=brief.media.clip_avatar_plan,
            blocks=self.mixed.avatars.blocks_of(tenant_id=tenant_id, clip_id=clip_id),
            ai_parts=world.store.parts_of(tenant_id=tenant_id, clip_id=clip_id),
            brief=brief,
            made=draft.active_version_id is not None,
        )


class Mixed:
    """A Clip with two AI parts (slots 1 and 2) and `avatars` avatar blocks (slots 3...), in
    its first «Crear»: the Clip's plan holds the avatars at the start of the timeline."""

    def __init__(self, brief: ContentBrief | None = None, *, avatars: int = 1) -> None:
        self.world: World = _world()
        self.avatars = PlanStore(self.world.repo)
        content = self.world.content
        content._clip_avatar_store = self.avatars  # noqa: SLF001
        content._clip_avatar_sources = lambda tenant, keys: self.avatars.generated_sources(  # noqa: SLF001
            tenant_id=tenant, keys=keys
        )
        self.outbox = MixedOutbox()
        self.outbox.mixed = self
        self.outbox.recipients[(TENANT_ID, UUID(int=0))] = cm.Recipient(EMAIL, AUTH_USER)
        content._clip_failure_outbox = self.outbox  # noqa: SLF001
        self.mailer = RecordingMailer()
        self.made = _create(self.world, brief)
        asked = _brief_of(self.world, self.made.clip_id)
        self.blocks: list[UUID] = []
        plan: list[ClipAvatarSlot] = []
        for n in range(avatars):
            slot = len(self.made.part_ids) + 1 + n
            self.blocks.append(
                self.world.repo.insert_brief_and_draft(
                    tenant_id=TENANT_ID,
                    user_id=USER_ID,
                    brief=ca.block_brief(asked, _presenter()),
                    voice_profile_version=1,
                    pipeline_version="creative-v1",
                    parent_draft_id=self.made.clip_id,
                    part_index=slot,
                )
            )
            plan.append(ClipAvatarSlot(slot=slot, at=0, seconds_estimate=5))
        self.asked_id = self._replace(
            asked.model_copy(
                update={"media": asked.media.model_copy(update={"clip_avatar_plan": tuple(plan)})}
            )
        )

    @property
    def repo(self) -> Any:
        return self.world.repo

    @property
    def content(self) -> ContentService:
        return self.world.content

    @property
    def clip(self) -> Any:
        return self.repo.drafts[self.made.clip_id]

    def _replace(self, brief: ContentBrief) -> UUID:
        self.repo.replace_brief(
            tenant_id=TENANT_ID, draft_id=self.made.clip_id, user_id=USER_ID, brief=brief
        )
        return self.clip.brief_id

    def brief(self) -> ContentBrief:
        return _brief_of(self.world, self.made.clip_id)

    def make_part(self, index: int, seconds: float = 5.0) -> str:
        return _made(self.world, self.made.part_ids[index], seconds)

    def make_avatar(self, index: int = 0, seconds: float = 4.4) -> str:
        block = self.blocks[index]
        key = f"t/{TENANT_ID}/generated/{block}/r1/video.mp4"
        self.repo.drafts[block] = replace(self.repo.drafts[block], status=GENERATED)
        self.avatars.videos[block] = ca.BlockVideo(
            asset_id=uuid4(), object_key=key, seconds=seconds
        )
        return key

    def fail_part(self, index: int = 0, reason: str = "provider_error") -> None:
        _fail(self.world, self.made.part_ids[index], reason)

    def fail_avatar(self, index: int = 0, reason: str = "timeout") -> None:
        block = self.blocks[index]
        self.repo.drafts[block] = replace(
            self.repo.drafts[block], status=FAILED, failure_reason=reason
        )

    def run(self) -> None:
        """One pass of the Clip's run while it waits."""
        with pytest.raises(ca.ClipBlocksWait):
            self.content.run_generation(tenant_id=TENANT_ID, draft_id=self.made.clip_id)

    def finish(self) -> None:
        """One pass of the Clip's run that does not wait: it was assembled or it failed."""
        self.content.run_generation(tenant_id=TENANT_ID, draft_id=self.made.clip_id)

    def after(self, delta: timedelta) -> None:
        self.world.clock[0] += delta

    def send(self) -> int:
        return cm.send_pending(
            self.outbox,
            TENANT_ID,
            now=self.world.clock[0],
            mailer=self.mailer,
            base_url=BASE,
            verify=lambda auth, email: email if auth == AUTH_USER else None,
        )

    def charged(self, draft_id: UUID) -> bool:
        return _charged(self.world, draft_id)


# ---------------------------------------------------------------------------
# one wait, one sign of life


@pytest.mark.parametrize(
    "ready",
    ["nothing", "avatar", "parts", "avatar_and_one_part"],
)
def test_the_clip_waits_for_both_kinds_with_one_heartbeat_and_writes_nothing(
    ready: str,
) -> None:
    m = Mixed()
    if ready in ("avatar", "avatar_and_one_part"):
        m.make_avatar()
    if ready == "parts":
        m.make_part(0)
        m.make_part(1)
    if ready == "avatar_and_one_part":
        m.make_part(0)
    brief_id, briefs = m.clip.brief_id, len(m.repo.briefs)
    for _ in range(3):
        m.run()
    assert m.clip.status == DRAFTING and m.clip.brief_id == brief_id
    assert len(m.repo.briefs) == briefs and m.outbox.rows == []
    # ONE sign of life per pass, not one per kind
    assert m.world.beats == [(TENANT_ID, m.made.clip_id)] * 3
    assert m.repo.variants_for(tenant_id=TENANT_ID, draft_id=m.made.clip_id) == ()


def test_the_wait_message_names_what_each_kind_is_waiting_for() -> None:
    m = Mixed()
    m.make_avatar()
    with pytest.raises(ca.ClipBlocksWait, match=r"avatar blocks \(ready\).*AI parts \(creating\)"):
        m.content.run_generation(tenant_id=TENANT_ID, draft_id=m.made.clip_id)


# ---------------------------------------------------------------------------
# assembly: one brief, `fit_plan` and then `resolve`


def test_both_kinds_ready_write_one_brief_and_assemble_once() -> None:
    texts = (VideoTextLayer(text="al final", start_s=15.0, end_s=16.0),)
    m = Mixed(_clip(text_layers=texts))
    avatar = m.make_avatar(seconds=4.4)
    first = m.make_part(0, seconds=4.0)  # asked 5 s: it came out 4 s
    second = m.make_part(1, seconds=4.0)
    asked_id = m.asked_id
    briefs = len(m.repo.briefs)
    m.finish()
    assert m.clip.status == GENERATED
    # ONE new brief, no intermediate one, derived from the one the owner sent
    assert len(m.repo.briefs) == briefs + 1
    brief = m.brief()
    assert brief.media.derived_from_brief_id == asked_id
    assert brief.media.clip_avatar_plan == () and brief.media.ai_parts == ()
    assert [s.key for s in brief.media.segments] == [
        avatar,
        OWN_VIDEO,
        first,
        f"uploads/{TENANT_ID}/otro.mp4",
        second,
    ]
    assert [s.kind for s in brief.media.segments] == ["video"] * 5
    # the text moved twice, in order: the avatar came out 0.6 s short of its estimate
    # (`fit_plan`: 15 -> 14.4) and the first part 1 s short of its 5 s (`resolve`: -> 13.4)
    (text,) = brief.media.text_layers
    assert (text.start_s, text.end_s) == (13.4, 14.4)
    # a replay writes nothing again
    m.finish()
    assert len(m.repo.briefs) == briefs + 1


def test_a_mixed_clip_keeps_the_cut_wanted_of_a_short_part_and_recovers_it() -> None:
    """m-25400156."""
    m = Mixed()
    m.make_avatar()
    short = _made(m.world, m.made.part_ids[0], 5.0, made_seconds=4.7)
    m.make_part(1)
    m.finish()
    (cut,) = [s for s in m.brief().media.segments if s.key == short]
    assert (cut.start_s, cut.end_s) == (0.0, 4.7)
    part = m.made.part_ids[0]
    old = m.world.store.videos[part]
    assert old.params["part"]["cut_wish"]["cuts"] == [[0.0, 4.7, 0.0, 5.0]]
    draft = m.repo.drafts[part]
    m.repo.drafts[part] = replace(draft, revision=draft.revision + 1)  # asked again
    longer = _made_again(m.world, part, 5.0)
    assert longer != short
    made = m.world.store.videos[part]
    meta = {**made.params["part"], "made_seconds": 5.0}
    m.world.store.videos[part] = replace(made, params={**made.params, "part": meta})
    again = cap.refresh_gate(
        tenant_id=TENANT_ID, clip_id=m.made.clip_id, brief=m.brief(), store=m.world.store
    )
    assert isinstance(again, cap.AiPartsReady)
    (cut,) = [s for s in again.brief.media.segments if s.key == longer]
    assert (cut.start_s, cut.end_s) == (0.0, 5.0)


def test_the_assembly_runs_fit_plan_then_resolve_on_its_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    m = Mixed()
    m.make_avatar()
    m.make_part(0)
    m.make_part(1)
    calls: list[tuple[str, bool]] = []
    real_fit, real_resolve = ca.fit_plan, cap.resolve

    def fit(*args: Any, **kwargs: Any) -> Any:
        calls.append(("fit_plan", bool(args[0].media.clip_avatar_plan)))
        return real_fit(*args, **kwargs)

    def resolve(brief: ContentBrief, videos: Any, **kwargs: Any) -> Any:
        calls.append(("resolve", bool(brief.media.clip_avatar_plan)))
        return real_resolve(brief, videos, **kwargs)

    monkeypatch.setattr(ca, "fit_plan", fit)
    monkeypatch.setattr(cap, "resolve", resolve)
    m.finish()
    # `fit_plan` first, on the brief with its plan; the LAST `resolve` takes what it
    # returned (no plan left in it) — the gate's own check resolves on the brief as it was
    assert calls[0] == ("fit_plan", True)
    assert calls[-1] == ("resolve", False)
    assert [name for name, _ in calls].count("fit_plan") == 1


def test_an_avatar_too_long_with_its_parts_is_refused_and_the_clip_waits() -> None:
    m = Mixed()
    m.make_avatar(seconds=60.0)  # 60 s of avatar + the owner's and the parts' seconds
    m.make_part(0)
    m.make_part(1)
    briefs = len(m.repo.briefs)
    m.run()
    (entry,) = m.brief().media.clip_avatar_plan
    assert entry.refused == "clip_too_long" and len(m.repo.briefs) == briefs + 1
    # the parts' failure is none: ONE email for the avatar that is refused
    (row,) = m.outbox.rows
    assert row.kind == cm.CLIP_TOO_LONG
    # the next pass waits without writing again
    m.run()
    assert len(m.repo.briefs) == briefs + 1 and len(m.outbox.rows) == 1


# ---------------------------------------------------------------------------
# failures: each kind its own, each its own clock


def test_only_an_avatar_failing_waits_for_the_owner_then_fails_and_gives_every_preview_back() -> (
    None
):
    m = Mixed()
    m.make_part(0)  # one part made, one still being made: ALL come back
    m.fail_avatar()
    m.run()
    (entry,) = m.brief().media.clip_avatar_plan
    stamp = entry.failed_at
    assert stamp == m.world.clock[0]
    (row,) = m.outbox.rows  # the avatar's own email, as ever
    assert row.kind == cm.BLOCK_FAILED
    assert row.source_version == cm.TEMPLATE_VERSION
    assert all(m.charged(d) for d in (m.made.clip_id, *m.made.part_ids))
    m.after(ca.CLIP_AVATAR_OWNER_WAIT - timedelta(minutes=1))
    m.run()
    assert m.clip.status == DRAFTING and len(m.outbox.rows) == 1
    m.after(timedelta(minutes=1))
    m.finish()
    assert m.clip.status == FAILED
    assert m.clip.failure_reason == ca.AVATAR_BLOCK_FAILED
    assert m.clip.failure_detail == ca.AVATAR_BLOCK_FAILED_TEXT
    # the vistas previas of ALL its parts (made or not) and the Clip's own come back...
    assert not any(m.charged(d) for d in (m.made.clip_id, *m.made.part_ids))
    # ...and the avatar was never charged: nothing of it in the ledger
    assert m.world.ledger is not None
    assert all(draft != m.blocks[0] for draft, _ in m.world.ledger.rows)


def test_only_a_part_failing_waits_for_the_owner_then_fails_and_gives_every_preview_back() -> None:
    m = Mixed()
    m.make_avatar()
    m.make_part(1)
    m.fail_part(0)
    m.run()
    (row,) = m.outbox.rows
    assert row.kind == template.AI_PART_FAILED and row.slots == (1,)
    assert row.source_version == template.AI_PART_TEMPLATE_VERSION
    m.after(cap.CLIP_AI_PART_OWNER_WAIT - timedelta(minutes=1))
    m.run()
    assert m.clip.status == DRAFTING
    m.after(timedelta(minutes=1))
    m.finish()
    assert m.clip.status == FAILED and m.clip.failure_reason == cap.AI_PART_EXPIRED
    assert not any(m.charged(d) for d in (m.made.clip_id, *m.made.part_ids))


def test_a_part_that_is_broken_fails_the_clip_at_once_giving_every_preview_back() -> None:
    m = Mixed()
    m.make_avatar()
    del m.repo.parents[m.made.part_ids[1]]  # a part never created
    m.finish()
    assert m.clip.status == FAILED and m.clip.failure_reason == cap.AI_PART_FAILED
    assert m.outbox.rows == []


def test_the_first_clock_to_run_out_fails_the_clip_whichever_kind_it_is() -> None:
    """The avatar failed first: its 72 h run out before the part's, and the Clip fails
    with the avatar's reason — never waiting for the second clock."""
    m = Mixed()
    m.make_part(1)
    m.fail_avatar()
    m.run()  # the avatar's failure is seen at t0
    m.after(timedelta(hours=10))
    m.fail_part(0)
    m.run()  # the part's failure is seen at t0 + 10 h
    m.after(ca.CLIP_AVATAR_OWNER_WAIT - timedelta(hours=10))  # t0 + 72 h: the avatar's end
    m.finish()
    assert m.clip.status == FAILED and m.clip.failure_reason == ca.AVATAR_BLOCK_FAILED
    assert not any(m.charged(d) for d in (m.made.clip_id, *m.made.part_ids))

    other = Mixed()
    other.make_avatar()
    other.make_part(1)
    other.fail_part(0)
    other.run()  # the part's failure at t0
    other.after(timedelta(hours=10))
    other.fail_avatar()
    other.run()  # the avatar's failure at t0 + 10 h
    other.after(cap.CLIP_AI_PART_OWNER_WAIT - timedelta(hours=10))  # the part's end
    other.finish()
    assert other.clip.failure_reason == cap.AI_PART_EXPIRED


# ---------------------------------------------------------------------------
# both failing in one pass: ONE email


def test_both_kinds_failing_in_one_pass_stage_one_email_with_one_key() -> None:
    m = Mixed()
    m.make_part(1)
    m.fail_part(0)
    m.fail_avatar()
    m.run()
    (row,) = m.outbox.rows
    part, avatar = m.made.part_ids[0], m.blocks[0]
    assert row.kind == template.AI_PART_FAILED
    assert row.slots == (1, 3) and row.block_ids == (part, avatar)
    assert row.revisions == (m.repo.drafts[part].revision, cm.AVATAR_REVISION)
    assert row.source_version == template.MIXED_TEMPLATE_VERSION
    assert row.failed_at == m.world.clock[0]
    # per Clip and per pass: the key of the Clip and the moment of the pass
    assert row.key == cm.failure_key(
        TENANT_ID, m.made.clip_id, template.AI_PART_FAILED, m.world.clock[0]
    )
    # the avatar's stamp is in the same write: the Clip's brief carries it
    (entry,) = m.brief().media.clip_avatar_plan
    assert entry.failed_at == m.world.clock[0]
    # later passes read the same failures and stage nothing, write nothing
    briefs = len(m.repo.briefs)
    for _ in range(3):
        m.after(timedelta(minutes=5))
        m.run()
    assert len(m.outbox.rows) == 1 and len(m.repo.briefs) == briefs
    assert m.send() == 1 and m.send() == 0
    assert len(m.mailer.sent) == 1 and m.mailer.sent[0].idempotency_key == row.key


def test_the_one_email_names_both_failures_each_with_its_own_actions() -> None:
    m = Mixed()
    m.make_part(1)
    m.fail_part(0)
    m.fail_avatar()
    m.run()
    assert m.send() == 1
    (mail,) = m.mailer.sent
    assert mail.to == EMAIL
    assert mail.subject == f"{BUSINESS}: tu video con avatar y partes con IA espera tu decisión"
    assert template.HEADING_MIXED == "Tu video con avatar y partes con IA necesita tu decisión"
    assert template.HEADING_MIXED in mail.html
    assert template.MIXED_COST == (
        "Volver a crearla usa una vista previa de tu plan. Quitarla no cuesta nada."
    )
    assert template.MIXED_COST in mail.text
    assert "La Parte con IA 1 no se pudo crear" in mail.text
    assert "Elige «Intentar de nuevo»" in mail.text and "«Quitar»." in mail.text  # the part's
    assert template.MIXED_AVATAR in mail.text  # the avatar's
    assert template.WAIT_MIXED.split("{")[0] in mail.text
    assert f"{BASE}/drafts/{m.made.clip_id}" in mail.text
    # the part's cost paragraph ("Quitarla") stays next to the part, before the avatar's
    assert mail.text.index("Volver a crearla") < mail.text.index(template.MIXED_AVATAR)


def test_two_avatars_and_a_too_long_one_use_their_own_words() -> None:
    many = Mixed(avatars=2)
    many.make_part(1)
    many.fail_part(0)
    many.fail_avatar(0)
    many.fail_avatar(1)
    many.run()
    assert many.send() == 1
    assert template.MIXED_AVATAR_MANY in many.mailer.sent[0].text


def test_a_failure_seen_in_an_earlier_pass_is_not_mailed_again_with_the_next_one() -> None:
    """The avatar failed at t0 (its email), the part fails later: the part's failure is its
    own pass and email — never the avatar's again."""
    m = Mixed()
    m.make_part(1)
    m.fail_avatar()
    m.run()
    assert m.send() == 1
    m.after(timedelta(hours=1))
    m.fail_part(0)
    m.run()
    kinds = [row.kind for row in m.outbox.rows]
    assert kinds == [cm.BLOCK_FAILED, template.AI_PART_FAILED]
    assert m.outbox.rows[1].slots == (1,)
    assert m.send() == 1 and len(m.mailer.sent) == 2


def test_a_combined_row_with_an_avatar_removed_says_only_what_still_waits() -> None:
    m = Mixed()
    m.make_part(1)
    m.fail_part(0)
    m.fail_avatar()
    m.run()
    # the owner removed the avatar before the email left: only the part still waits
    m.avatars.removed.add(m.blocks[0])
    assert m.send() == 1
    (mail,) = m.mailer.sent
    assert "La Parte con IA 1 de tu video no salió" in mail.text
    assert template.MIXED_AVATAR not in mail.text and "avatar" not in mail.subject
    # and the other way: the part is gone, the avatar's own words
    other = Mixed()
    other.make_part(1)
    other.fail_part(0)
    other.fail_avatar()
    other.run()
    other.repo.removed.add(other.made.part_ids[0])
    assert other.send() == 1
    assert other.mailer.sent[0].subject != mail.subject
    assert "Parte con IA" not in other.mailer.sent[0].text


# ---------------------------------------------------------------------------
# `is_added_part_brief`: never a brief of a Clip that was not made yet


def _derived(world: World, clip_id: UUID) -> ContentBrief:
    brief = _brief_of(world, clip_id)
    return brief.model_copy(
        update={"media": brief.media.model_copy(update={"derived_from_brief_id": uuid4()})}
    )


def test_a_derived_brief_with_ai_blocks_is_an_added_part_only_when_the_clip_was_made() -> None:
    world = _world()
    made = _create(world)
    brief = _derived(world, made.clip_id)
    assert cap.is_added_part_brief(brief, made=True)
    assert cap.is_added_part_brief(brief)  # a made Clip is what its actions are about
    assert not cap.is_added_part_brief(brief, made=False)
    assert not cap.is_added_part_brief(_brief_of(world, made.clip_id), made=True)  # not derived
    # the places: a Clip still on its first «Crear» keeps the timeline's order
    rows = world.store.parts_of(tenant_id=TENANT_ID, clip_id=made.clip_id)
    assert cap.entry_slots(brief, rows, made=False) == cap.ai_part_slots(brief.media.segments)


def test_a_mixed_clip_left_with_its_parts_never_takes_them_for_an_added_part() -> None:
    """The owner removed the last avatar while the Clip waits: its brief is derived (the
    avatar's failure was stamped on a new one), has AI blocks and no plan — and the Clip was
    never made. A part that ran out of its owner's time FAILS the Clip, as in its first
    «Crear»; taken for an added part it would be left out and the Clip assembled."""
    m = Mixed()
    m.make_avatar()
    m.make_part(1)
    m.fail_part(0)
    derived = _derived(m.world, m.made.clip_id)
    m._replace(  # noqa: SLF001
        derived.model_copy(
            update={"media": derived.media.model_copy(update={"clip_avatar_plan": ()})}
        )
    )
    m.run()
    assert m.clip.active_version_id is None
    m.after(cap.CLIP_AI_PART_OWNER_WAIT)
    m.finish()
    assert m.clip.status == FAILED and m.clip.failure_reason == cap.AI_PART_EXPIRED
    assert not any(m.charged(d) for d in (m.made.clip_id, *m.made.part_ids))


def test_the_email_of_a_clip_not_made_yet_never_speaks_of_an_added_part() -> None:
    m = Mixed()
    m.make_part(1)
    m.fail_part(0)
    derived = _derived(m.world, m.made.clip_id)
    m._replace(  # noqa: SLF001
        derived.model_copy(
            update={"media": derived.media.model_copy(update={"clip_avatar_plan": ()})}
        )
    )
    m.run()
    mail = m.outbox.claim(TENANT_ID, now=m.world.clock[0], include_new=True)
    assert mail is not None
    view = m.outbox.clip_view(TENANT_ID, m.made.clip_id)
    assert view is not None and view.made is False
    env = {CLIP_AI_PARTS_SWITCH: "on"}
    _, due = cm._ai_part_due(mail, view, env)  # noqa: SLF001
    assert due is not None and due.added is False
    _, due_made = cm._ai_part_due(mail, replace(view, made=True), env)  # noqa: SLF001
    assert due_made is not None and due_made.added is True


# ---------------------------------------------------------------------------
# the outbox groups


def _failure(slot: int, kind: str, at: Any, revision: int | None = None) -> cm.AvatarFailure:
    return cm.AvatarFailure(
        block_id=uuid4(),
        slot=slot,
        block_kind=cm.AI_PART_MAIL_KIND if kind == "part" else "presenter",
        code="timeout" if kind == "avatar" else "provider_error",
        failed_at=at,
        revision=revision,
    )


def test_a_pass_with_both_kinds_is_one_group_and_two_passes_are_two() -> None:
    from datetime import UTC, datetime

    t0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=1)
    both = [_failure(2, "part", t0, 1), _failure(1, "part", t0, 3), _failure(3, "avatar", t0)]
    (group,) = cm.mail_groups(both)
    assert group.combined and group.kind == template.AI_PART_FAILED
    assert group.slots == (1, 2, 3) and group.revisions == (3, 1, cm.AVATAR_REVISION)
    assert group.template_version == template.MIXED_TEMPLATE_VERSION
    apart = [_failure(1, "part", t0, 1), _failure(3, "avatar", t1)]
    groups = cm.mail_groups(apart)
    assert [g.combined for g in groups] == [False, False]
    assert {g.kind for g in groups} == {template.AI_PART_FAILED, cm.BLOCK_FAILED}
    # parts alone, avatars alone: as they always were
    (only_parts,) = cm.mail_groups([_failure(1, "part", t0, 1)])
    assert not only_parts.combined and only_parts.template_version == (
        template.AI_PART_TEMPLATE_VERSION
    )
    (only_avatars,) = cm.mail_groups([_failure(3, "avatar", t0)])
    assert not only_avatars.combined and only_avatars.revisions is None


# ---------------------------------------------------------------------------
# a Clip with one kind behaves as it always did


def test_a_clip_with_one_kind_never_goes_through_the_joint_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the joint wait is for a Clip with both kinds")

    monkeypatch.setattr(ContentService, "_clip_children_ready", never)
    # only AI parts
    parts = _world()
    made = _create(parts)
    _made(parts, made.part_ids[0], 5.0)
    _made(parts, made.part_ids[1], 4.2)
    parts.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    assert parts.repo.drafts[made.clip_id].status == GENERATED
    # only avatars
    avatars = first_create._world()  # noqa: SLF001
    block = first_create._create(avatars, first_create._at(_presenter(), 0))  # noqa: SLF001
    first_create._made(avatars, block.block_ids[0])  # noqa: SLF001
    avatars.content.run_generation(tenant_id=TENANT_ID, draft_id=block.clip_id)
    assert avatars.repo.drafts[block.clip_id].status == GENERATED


def test_a_clip_with_both_kinds_always_goes_through_the_joint_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[UUID] = []
    real = ContentService._clip_children_ready  # noqa: SLF001

    def spy(self: ContentService, tenant_id: UUID, draft: Any, brief: ContentBrief) -> Any:
        seen.append(draft.id)
        return real(self, tenant_id, draft, brief)

    monkeypatch.setattr(ContentService, "_clip_children_ready", spy)
    m = Mixed()
    m.run()
    assert seen == [m.made.clip_id]
