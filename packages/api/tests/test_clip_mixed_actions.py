"""m-25354788 (ADR 50 §14, step 3): the owner's actions on a Clip's AI parts and on its avatars
work with the OTHER kind present in the same Clip.

One test per action and per kind: «Intentar de nuevo», «Rehacer», «Quitar», changing the mode,
rearranging and adding a part, with avatars in the Clip; «Intentar de nuevo» (also with a
shorter text) and «Quitar avatar», with AI parts in it. A part added to a Clip made with
avatars counts the avatars as the Clip's own files; a «Sigue a la anterior» never goes
after an avatar. A mixed Clip that was not made yet is never taken for a made one with an
added part (`made`).

Offline only: the worlds of `test_clip_mixed_wait` (the Clip, its parts and its avatars live in
memory); no vendor is called."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import ContentBrief

from qualify_api.creative import clip_ai_part_actions as act
from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative import clip_avatar as ca
from qualify_api.creative.fsm import DRAFTING, GENERATED
from qualify_api.creative.part_extend import EXTEND_SWITCH
from qualify_api.mail import clip_ai_part as template

from .test_clip_ai_part_actions import (
    PHOTO,
    _edit_analysis,
    _edit_clip,
    _Snapshot,
    _split_cuts_checked,
)
from .test_clip_ai_parts import (
    _brief_of,
    _entry,
    _switches,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_avatar import BOTH_ON, SCRIPT, _presenter
from .test_clip_mixed_wait import Mixed, _avatar_switches
from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

__all__ = [  # fixtures used by name, or autouse
    "_avatar_switches",
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]

SHORT = "Hola, soy Ana."


def _actions(m: Mixed) -> act.ClipAiPartActions:
    return act.ClipAiPartActions(m.content, parts_store=m.world.store, store=m.avatars, env=BOTH_ON)


def _avatar_service(m: Mixed) -> ca.ClipAvatarService:
    m.repo.removed = set()  # one set for both kinds: what `mark_part_removed` writes
    m.avatars.removed = m.repo.removed
    return ca.ClipAvatarService(
        m.content,
        store=m.avatars,
        env=BOTH_ON,
        brand_avatar_key=lambda tenant, brand: f"t/{tenant}/brand/{brand}/avatar/a.jpg",
    )


def _done(m: Mixed) -> None:
    """Both kinds made and the Clip assembled (a made Clip with avatar spans)."""
    m.make_avatar()
    m.make_part(0)
    m.make_part(1)
    m.finish()
    assert m.clip.status == GENERATED and m.clip.active_version_id is not None


# ---------------------------------------------------------------------------
# the AI-part actions, with an avatar in the Clip


def test_retry_a_failed_part_of_a_clip_with_an_avatar_makes_it_again_and_the_wait_goes_on() -> None:
    m = Mixed()
    m.make_avatar()
    m.make_part(1)
    m.fail_part(0)
    m.run()
    part = m.made.part_ids[0]
    calls = len(m.world.dispatcher.calls)
    assert (
        _actions(m).retry_part(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=part
        )
        == part
    )
    assert (m.repo.drafts[part].status, m.repo.drafts[part].revision) == (DRAFTING, 2)
    assert m.world.ledger is not None and m.world.ledger.rows[(part, 2)].price.videos == 1
    assert m.world.dispatcher.calls[calls:] == [(TENANT_ID, part)]
    # the avatar is still in the Clip's recipe and nothing about it was touched
    assert m.brief().media.clip_avatar_plan and m.clip.status == DRAFTING
    m.run()
    m.make_part(0)
    m.finish()
    assert m.clip.status == GENERATED


def test_remove_a_failed_part_of_a_clip_with_an_avatar_assembles_it_without_the_part() -> None:
    m = Mixed()
    m.make_avatar()
    m.make_part(1)
    m.fail_part(0)
    m.run()
    part = m.made.part_ids[0]
    assert _actions(m).remove_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=part
    )
    assert part in m.repo.removed
    m.finish()
    assert m.clip.status == GENERATED
    keys = [s.key for s in m.brief().media.segments]
    assert len(keys) == 4  # the avatar, the two own videos and the part left
    assert part not in m.world.store.videos


def test_redo_a_part_of_a_made_clip_with_an_avatar_keeps_the_avatar() -> None:
    m = Mixed()
    _done(m)
    part = m.made.part_ids[0]
    avatar_key = m.brief().media.segments[0].key
    assert _actions(m).redo_part(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, part_id=part
    )
    assert m.repo.drafts[part].status == DRAFTING and m.repo.drafts[part].revision == 2
    assert m.brief().media.segments[0].key == avatar_key


def test_change_the_mode_of_a_part_of_a_made_clip_with_an_avatar() -> None:
    analysis = _edit_analysis()
    m = Mixed(_edit_clip_for(analysis))
    _done(m)
    part = m.made.part_ids[0]  # «Igual al original»
    _actions(m).change_part_mode(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=m.made.clip_id,
        part_id=part,
        mode="reference",
    )
    changed = _brief_of(m.world, part).media.part
    assert changed is not None and changed.mode == "reference" and changed.mode_changed_by_owner


def _edit_clip_for(analysis: UUID) -> ContentBrief:
    return _edit_clip(analysis)


def test_rearrange_a_made_clip_with_an_avatar_moves_the_avatar_and_the_parts_alike() -> None:
    m = Mixed()
    _done(m)
    segments = _brief_of(m.world, m.made.clip_id).media.segments
    avatar, *rest = segments
    moved = tuple(s.model_copy(update={"transition_in": None}) for s in (*rest, avatar))
    before = m.clip.brief_id
    _actions(m).rearrange(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, segments=moved
    )
    assert m.clip.brief_id != before and m.clip.status == DRAFTING
    assert [s.key for s in m.brief().media.segments] == [s.key for s in moved]
    # no part and no avatar was asked for again
    assert {m.repo.drafts[p].revision for p in m.made.part_ids} == {1}
    assert m.repo.drafts[m.blocks[0]].revision == 1


def test_add_a_part_to_a_made_clip_with_an_avatar_counts_the_avatar_as_the_clips_own() -> None:
    m = Mixed()
    _done(m)
    actions = _actions(m)
    assert actions.can_add_part(tenant_id=TENANT_ID, clip_id=m.made.clip_id)
    keys = [s.key for s in m.brief().media.segments]
    new = actions.add_part(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=m.made.clip_id,
        entry=_entry(5, description="La arepa servida en la mesa"),
        position=len(keys),
    )
    assert m.repo.drafts[new].status == DRAFTING
    # a place after every child: the parts (1, 2) and the avatar (3)
    assert m.repo.parents[new] == (m.made.clip_id, 4)
    assert m.world.ledger is not None and m.world.ledger.rows[(new, 1)].price.videos == 1


def test_a_file_the_clip_did_not_make_still_refuses_a_new_part() -> None:
    m = Mixed()
    _done(m)
    brief = m.brief()
    stranger = brief.media.segments[0].model_copy(
        update={"key": f"t/{TENANT_ID}/generated/{uuid4()}/r1/video.mp4"}
    )
    m._replace(  # noqa: SLF001
        brief.model_copy(
            update={
                "media": brief.media.model_copy(
                    update={"segments": (stranger, *brief.media.segments[1:])}
                )
            }
        )
    )
    reason = _actions(m)._add_unavailable(  # noqa: SLF001
        TENANT_ID, m.made.clip_id, m.brief()
    )
    assert reason == "a Clip that plays generated files other than its AI parts"


def test_a_clip_still_waiting_for_its_avatars_takes_no_part() -> None:
    m = Mixed()
    reason = _actions(m)._add_unavailable(  # noqa: SLF001
        TENANT_ID, m.made.clip_id, m.brief()
    )
    assert reason == "a Clip still waiting for its avatars"


def test_a_sigue_a_la_anterior_right_after_an_avatar_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    _split_cuts_checked(monkeypatch)
    m = Mixed()
    _done(m)
    snap = _Snapshot(m.world)
    follower = _entry(5, mode="extend", analysis_id=uuid4(), shot_indexes=(1,))
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _actions(m).add_part(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            clip_id=m.made.clip_id,
            entry=follower,
            position=1,  # right after the avatar, the first block of the track
        )
    assert refused.value.code == "extend_needs_block_before"
    assert snap.same(m.world), "a refusal writes, charges and dispatches nothing"


def test_the_place_before_a_new_part_is_never_an_avatar() -> None:
    m = Mixed()
    _done(m)
    brief = m.brief()
    rows = m.world.store.parts_of(tenant_id=TENANT_ID, clip_id=m.made.clip_id)
    places = _actions(m)._child_places(TENANT_ID, m.made.clip_id)  # noqa: SLF001
    assert [p for p, _ in places] == [1, 2, 3]
    # the avatar (place 3) is the highest place under the new one (4): no part continues it
    assert (
        _actions(m)._plan_right_before(  # noqa: SLF001
            TENANT_ID, m.made.clip_id, brief, rows, 1, places=places, slot=4
        )
        is None
    )


# ---------------------------------------------------------------------------
# the avatar actions, with AI parts in the Clip


def test_retry_a_failed_avatar_of_a_clip_with_parts_makes_it_again() -> None:
    m = Mixed()
    m.make_part(0)
    m.make_part(1)
    m.fail_avatar()
    m.run()
    block = m.blocks[0]
    service = _avatar_service(m)
    assert (
        service.retry_block(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=block
        )
        == block
    )
    assert (m.repo.drafts[block].status, m.repo.drafts[block].revision) == (DRAFTING, 2)
    # the parts are still the Clip's blocks, and nothing about them moved
    assert m.brief().media.ai_parts and m.clip.status == DRAFTING
    assert {m.repo.drafts[p].revision for p in m.made.part_ids} == {1}
    m.run()
    m.make_avatar()
    m.finish()
    assert m.clip.status == GENERATED


def test_retry_a_failed_avatar_with_a_shorter_text_changes_the_words() -> None:
    m = Mixed()
    m.make_part(0)
    m.make_part(1)
    m.fail_avatar()
    m.run()
    block = m.blocks[0]
    before = _brief_of(m.world, block).media.own_script
    _avatar_service(m).retry_block(
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        clip_id=m.made.clip_id,
        block_id=block,
        request=_presenter(script=SHORT),
    )
    after = _brief_of(m.world, block).media.own_script
    assert before != after and after == SHORT
    (entry,) = m.brief().media.clip_avatar_plan
    assert entry.seconds_estimate == max(1, ca.script_seconds(SHORT))
    assert ca.script_seconds(SHORT) < ca.script_seconds(SCRIPT)


def test_remove_a_failed_avatar_of_a_clip_with_parts_assembles_it_with_the_parts() -> None:
    m = Mixed()
    m.make_part(0)
    m.make_part(1)
    m.fail_avatar()
    m.run()
    assert _avatar_service(m).remove_block(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=m.blocks[0]
    )
    assert m.blocks[0] in m.avatars.removed
    m.finish()
    assert m.clip.status == GENERATED
    assert [s.key for s in m.brief().media.segments][0] == m.world.store.videos[
        m.made.part_ids[1]
    ].object_key or len(m.brief().media.segments) == 4


# ---------------------------------------------------------------------------
# `made`: a mixed Clip that was not made yet


def test_a_mixed_clip_not_made_yet_reads_its_parts_as_a_first_crear_even_when_derived() -> None:
    """After an avatar is asked for again its Clip's brief is derived (`derived_from_brief_id`)
    and still has AI blocks: with the actions' default `made=True` it passed for a made Clip
    with an added part. The actions take the Clip's real state."""
    m = Mixed()
    m.make_part(1)
    m.fail_part(0)
    m.fail_avatar()
    m.run()
    _avatar_service(m).retry_block(
        tenant_id=TENANT_ID, user_id=USER_ID, clip_id=m.made.clip_id, block_id=m.blocks[0]
    )
    # the owner removes the last avatar: the plan is gone, the brief derived, the AI blocks stay
    kept = m.brief()
    m._replace(  # noqa: SLF001
        kept.model_copy(update={"media": kept.media.model_copy(update={"clip_avatar_plan": ()})})
    )
    brief, clip = m.brief(), m.clip
    assert brief.media.derived_from_brief_id is not None and clip.active_version_id is None
    rows = m.world.store.parts_of(tenant_id=TENANT_ID, clip_id=m.made.clip_id)
    assert act._waited_slots(brief, rows) is not None  # noqa: SLF001  (the made default)
    assert act._waited_slots(brief, rows, made=False) is None  # noqa: SLF001
    # the view and the actions read the Clip's own state: the failed part is offered
    view = _actions(m).parts_view(tenant_id=TENANT_ID, clip_id=m.made.clip_id)
    assert view is not None and view.waiting
    failed = next(v for v in view.parts if v.slot == 1)
    assert "retry" in failed.actions
    seen = _actions(m)._read(  # noqa: SLF001
        TENANT_ID, m.made.clip_id, m.made.part_ids[0]
    )
    assert seen.made is False and seen.phase == "waiting"
    # and once the Clip is made, the same call says so
    m.make_part(0)
    m.make_avatar()
    m.finish()
    done = _actions(m)._read(TENANT_ID, m.made.clip_id, m.made.part_ids[0])  # noqa: SLF001
    assert done.made is True


def test_kept_brief_takes_the_made_flag_like_the_gate() -> None:
    m = Mixed()
    brief = replace_derived(m)
    rows = m.world.store.parts_of(tenant_id=TENANT_ID, clip_id=m.made.clip_id)
    # nothing removed: both read the same blocks, whichever the flag
    assert act.kept_brief(brief, frozenset(), rows, made=False).media.segments == (
        act.kept_brief(brief, frozenset(), rows, made=True).media.segments
    )
    removed = frozenset({1})
    kept = act.kept_brief(brief, removed, rows, made=False)
    assert len(kept.media.segments) == len(brief.media.segments) - 1


def replace_derived(m: Mixed) -> ContentBrief:
    brief = m.brief()
    return brief.model_copy(
        update={"media": brief.media.model_copy(update={"derived_from_brief_id": uuid4()})}
    )


# ---------------------------------------------------------------------------
# the mixed email's words (ux-designer, 2026-12-18); the parts-only email is as it was


def test_the_mixed_email_asks_for_a_decision_and_says_what_it_costs() -> None:
    mail = template.mixed_failure_mail(
        to="a@example.org",
        business="Arepas Doña Clotilde",
        clip_id=uuid4(),
        wait_until=_later(),
        timezone="America/Bogota",
        base_url="https://app.qualify.test",
        idempotency_key="k",
        slots=(1,),
        actions=("retry", "remove"),
        avatar_count=1,
    )
    assert mail.subject == (
        "Arepas Doña Clotilde: tu video con avatar y partes con IA espera tu decisión"
    )
    assert "Tu video con avatar y partes con IA necesita tu decisión" in mail.html
    assert "Volver a crearla usa una vista previa de tu plan. Quitarla no cuesta nada." in mail.text


def _mixed_mail(**over: Any) -> Any:
    kw: dict[str, Any] = {
        "to": "a@example.org",
        "business": "Arepas Doña Clotilde",
        "clip_id": uuid4(),
        "wait_until": _later(),
        "timezone": "America/Bogota",
        "base_url": "https://app.qualify.test",
        "idempotency_key": "k",
        "slots": (1,),
        "actions": ("retry", "remove"),
        "avatar_count": 1,
    }
    return template.mixed_failure_mail(**(kw | over))


@pytest.mark.parametrize(
    ("over", "cost", "removable"),
    [
        # one part, «Quitar» offered: the short sentence stays
        ({}, "MIXED_COST", True),
        # several parts
        ({"slots": (1, 2)}, "MIXED_COST_MANY", True),
        # one part «Quitar» cannot take out: the parts email's own sentence
        ({"actions": ("retry",)}, "COST_NO_REMOVE", False),
        ({"slots": (1, 2), "actions": ("retry",)}, "MIXED_COST_MANY_NO_REMOVE", False),
        # the owner's own video, one part and several
        (
            {
                "actions": ("edit", "remove"),
                "own_video": ("extend_after_own_media",),
                "own_slots": (1,),
            },
            "MIXED_OWN_VIDEO_COST",
            True,
        ),
        (
            {
                "slots": (1, 2),
                "actions": ("edit", "remove"),
                "own_video": ("extend_after_own_media",),
                "own_slots": (1, 2),
            },
            "MIXED_OWN_VIDEO_COST_MANY",
            True,
        ),
        (
            {
                "actions": ("edit",),
                "own_video": ("extend_after_own_media",),
                "own_slots": (1,),
            },
            "MIXED_OWN_VIDEO_COST_NO_REMOVE",
            False,
        ),
        (
            {
                "slots": (1, 2),
                "actions": ("edit",),
                "own_video": ("extend_after_own_media",),
                "own_slots": (1, 2),
            },
            "MIXED_OWN_VIDEO_COST_MANY_NO_REMOVE",
            False,
        ),
        # new and own-video parts together
        ({"slots": (1, 2), "own_slots": (2,)}, "MIXED_COST_MANY_MIXED", True),
        (
            {"slots": (1, 2), "actions": ("retry",), "own_slots": (2,), "own_removable": False},
            "MIXED_COST_MANY_MIXED_NO_REMOVE",
            False,
        ),
        # own-video parts where «Quitar» is offered on one and not on the other: it exists
        (
            {
                "slots": (1, 2, 3),
                "actions": ("retry",),
                "own_slots": (2, 3),
                "own_removable": False,
                "own_any_removable": True,
            },
            "MIXED_COST_MANY_MIXED",
            True,
        ),
    ],
)
def test_the_mixed_email_prices_each_case_and_waits_by_what_can_be_removed(
    over: dict[str, Any], cost: str, removable: bool
) -> None:
    """Review of m-25354788 (ux-designer, 2026-12-18): the cost sentence follows the case
    (one part, several, the owner's own video, both kinds) and drops «Quitar» when no failed
    part offers it; the wait names «Quitar» only for the avatars then."""
    mail = _mixed_mail(**over)
    text = getattr(template, cost)
    assert text in mail.text
    # no other cost sentence of the mixed email shows in the same mail
    for other in (
        "MIXED_COST",
        "MIXED_COST_MANY",
        "MIXED_COST_MANY_NO_REMOVE",
        "MIXED_OWN_VIDEO_COST",
        "MIXED_OWN_VIDEO_COST_NO_REMOVE",
        "MIXED_OWN_VIDEO_COST_MANY",
        "MIXED_OWN_VIDEO_COST_MANY_NO_REMOVE",
        "MIXED_COST_MANY_MIXED",
        "MIXED_COST_MANY_MIXED_NO_REMOVE",
    ):
        if getattr(template, other) not in text and other != cost:
            assert getattr(template, other) not in mail.text, other
    assert ("Quit" in text) is removable
    expected = template.WAIT_MIXED if removable else template.WAIT_MIXED_NO_REMOVE
    assert expected.split("{")[0] in mail.text
    assert ("Si quitas un avatar o una parte" in mail.text) is removable
    assert ("Si quitas un avatar, armamos" in mail.text) is (not removable)


def test_the_mixed_texts_are_the_reviewed_ones() -> None:
    assert template.MIXED_COST_MANY == (
        "Volver a crear una parte usa una vista previa de tu plan. Quitar una parte no cuesta nada."
    )
    assert template.MIXED_OWN_VIDEO_COST == (
        "Cambiarla a «Nueva» usa una vista previa de tu plan. Quitarla no cuesta nada."
    )
    assert template.MIXED_COST_MANY_MIXED.startswith("Volver a crear una parte, o cambiarla a")
    assert template.WAIT_MIXED_NO_REMOVE == (
        "Tienes hasta el {deadline} (hora de {business}). Si no eliges antes, el video se "
        "descarta y habría que crearlo de nuevo. Si quitas un avatar, armamos tu video sin él "
        "y tú lo apruebas antes de publicar."
    )
    assert template.MIXED_TEMPLATE_VERSION == "clip-avatar-and-ai-part-failed-v1"
    # every new text is registered for the copy checks
    for name in dir(template):
        if name.startswith(("MIXED_COST", "MIXED_OWN_VIDEO_COST", "WAIT_MIXED")):
            assert getattr(template, name) in template.TEXTS, name


def test_the_too_long_avatar_asks_with_elige_and_never_with_toca() -> None:
    assert template.MIXED_AVATAR_LONG == (
        "Con tu avatar, el video dura más de 60 segundos y así no se puede armar. Elige "
        "«Intentar de nuevo» y escribe un texto más corto para tu avatar, o elige «Quitar avatar»."
    )
    assert "Toca" not in template.MIXED_AVATAR_LONG and "toca" not in template.MIXED_AVATAR_LONG


def test_the_parts_only_email_keeps_its_words() -> None:
    mail = template.ai_part_failure_mail(
        to="a@example.org",
        business="Arepas Doña Clotilde",
        clip_id=uuid4(),
        wait_until=_later(),
        timezone="America/Bogota",
        base_url="https://app.qualify.test",
        idempotency_key="k",
        slots=(1,),
        actions=("retry", "remove"),
    )
    assert mail.subject == "Arepas Doña Clotilde: una parte con IA de tu video no salió"
    assert template.MIXED_COST not in mail.text


def _later() -> Any:
    from datetime import UTC, datetime

    return datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


_ = (BRAND_ID, PHOTO, GENERATED)
