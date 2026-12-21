"""m-25205601 «Probar esta parte» (ADR 50 §13), PR 3: «Sigue a la anterior» tried CHAINED to the
try of the part before it — D13 to D21 and cases 24-48 of the plan.

Offline only: no BytePlus, Seedance or Claude is ever called — the copy vendor is a double, the
database a set of dicts. The Postgres side (the previous file found across loose tries, the wake
up of a waiting try, the double charge in one transaction, the concurrent touches) is
`test_try_chain_db.py`."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.creations import load_weights, weight_for
from qualify_creative.enums import FailureReason
from qualify_creative.schemas import PartRef

from qualify_api.creative import clip_ai_parts as cap
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.fsm import FAILED, GENERATED
from qualify_api.creative.part_extend import (
    EXTEND_SWITCH,
    PREVIOUS_TRY_FAILED_TEXT,
    PreviousLookup,
    SiblingPart,
    pick_previous_of_try,
)
from qualify_api.creative.video_pipeline.ai_parts import (
    CLIP_AI_PARTS_SWITCH,
    CLIP_EXTEND_OWN_VIDEO_SWITCH,
)

from .test_clip_ai_parts import (
    World,
    _at,
    _block,
    _brief_of,
    _clip,
    _entry,
    _nothing_written,
    _own,
    _world,
    queue_on,
)
from .test_clip_avatar import BOTH_ON
from .test_content_service import BRAND_ID, TENANT_ID, USER_ID
from .test_creative_part_extend import _extend_brief, _produce, _setup

__all__ = ["queue_on"]  # a fixture used by name


@pytest.fixture(autouse=True)
def _switches(queue_on: None, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    from qualify_api.creative import parts

    monkeypatch.setattr(parts, "check_split_parts_for_tenant", lambda **_: None)
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    monkeypatch.delenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, raising=False)


TAKE = UUID("0f8a3c52-0000-4000-8000-000000000001")  # the one take of the reel they come from


def _chain(parts: int = 2, *, first: str | None = None, changed: int | None = None) -> Any:
    """A Clip of `parts` AI parts, one right after the other: the first a new part, every
    other one a «Sigue a la anterior» of the same take (entry n at block n). `first`: another
    description for the first part; `changed`: another one for that entry."""
    segments = tuple(_block(n, 4) for n in range(parts))
    take = {"analysis_id": TAKE, "shot_indexes": (1,)}
    entries = [_entry(4, description=first or "Una arepa en la plancha", **take)]
    for n in range(1, parts):
        entries.append(
            _entry(
                4,
                mode="extend",
                original_mode="extend",
                description="Otra continuación" if changed == n else f"Sigue {n}",
                **take,
            )
        )
    return _clip(segments, tuple(entries))


def _try(world: World, brief: Any, entry_at: int, **kw: Any) -> cap.AiPartTry:
    kw.setdefault("try_key", uuid4())
    return world.service.try_ai_part(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        user_id=USER_ID,
        brief=brief,
        entry_at=entry_at,
        **kw,
    )


def _quote(world: World, brief: Any, entry_at: int) -> cap.TryQuote:
    return world.service.try_quote(
        tenant_id=TENANT_ID, brand_id=BRAND_ID, brief=brief, entry_at=entry_at
    )


def _create(world: World, brief: Any, **kw: Any) -> cap.ClipWithAiParts:
    return world.service.create_clip_with_ai_parts(
        tenant_id=TENANT_ID, brand_id=BRAND_ID, user_id=USER_ID, brief=brief, **kw
    )


def _rows(world: World) -> dict[UUID, Any]:
    assert world.ledger is not None
    return {draft: row for (draft, _), row in world.ledger.rows.items()}


def _follows(world: World, draft_id: UUID) -> UUID | None:
    part = _brief_of(world, draft_id).media.part
    assert part is not None
    return part.follows_try


def _settle(world: World, *draft_ids: UUID, status: str = GENERATED) -> None:
    for draft_id in draft_ids:
        world.repo.drafts[draft_id] = replace(world.repo.drafts[draft_id], status=status)


def _spy_charges(world: World) -> list[int]:
    """The number of rows of every `charge_many` call."""
    assert world.ledger is not None
    seen: list[int] = []
    original = world.ledger.charge_many

    def spy(*, tenant_id: UUID, brand_id: UUID, charges: Any) -> Any:
        seen.append(len(list(charges)))
        return original(tenant_id=tenant_id, brand_id=brand_id, charges=charges)

    world.ledger.charge_many = spy  # type: ignore[method-assign]
    return seen


# ---------------------------------------------------------------------------
# case 24: E tried after A


def test_extend_try_follows_live_previous_try() -> None:
    world = _world()
    brief = _chain()
    first = _try(world, brief, 0)
    assert first.chain == (first.draft_id,) and first.charged_previews == 1
    again = _try(world, brief, 1)
    # E costs ONE vista previa: A was paid already, and E carries the link to it
    assert again.charged_previews == 1 and again.chain == (first.draft_id, again.draft_id)
    assert _follows(world, again.draft_id) == first.draft_id
    assert _follows(world, first.draft_id) is None
    assert len(_rows(world)) == 2 and len(world.repo.drafts) == 2
    assert [d for _, d in world.dispatcher.calls] == [first.draft_id, again.draft_id]
    assert again.draft_id not in world.repo.parents  # still loose


@pytest.mark.parametrize("state", ["never", "changed", "expired", "failed"])
def test_extend_try_without_previous_tries_both(state: str) -> None:
    """Case 25: no live try of the previous part — never made, changed since, expired or
    failed — and ONE touch makes the two (2 vistas previa, all together)."""
    world = _world()
    brief = _chain()
    old: cap.AiPartTry | None = None
    if state != "never":
        old = _try(world, _chain(first="Otra arepa distinta") if state == "changed" else brief, 0)
    if state == "expired":
        assert old is not None
        created = world.repo.drafts[old.draft_id].created_at
        world.clock[0] = created + cap.CLIP_AI_PART_TRY_TTL + timedelta(seconds=1)
    if state == "failed":
        assert old is not None
        _settle(world, old.draft_id, status=FAILED)
    before = len(_rows(world))
    made = _try(world, brief, 1)
    assert made.charged_previews == 2 and len(made.chain) == 2
    assert len(_rows(world)) == before + 2
    root, last = made.chain
    assert last == made.draft_id and _follows(world, last) == root
    assert old is None or root != old.draft_id


# ---------------------------------------------------------------------------
# cases 26-27, and what the client may not say


def test_extend_after_own_video_needs_no_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, "on")
    world = _world()
    brief = _clip((_own(4.0, transition_in=None), _block(0)), (_entry(mode="extend"),))
    made = _try(world, brief, 0)
    assert made.charged_previews == 1 and made.chain == (made.draft_id,)
    assert _follows(world, made.draft_id) is None


def test_extend_try_after_avatar_stays_refused() -> None:
    world = _world(env=BOTH_ON)
    brief = _chain()
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, brief, 1, avatar_blocks=(_at(1),))
    assert refused.value.code == "extend_needs_block_before"
    _nothing_written(world)


def test_a_follows_try_from_the_client_is_refused() -> None:
    """The link between two tries is the server's: a brief that brings it never gets in."""
    world = _world()
    made = _try(world, _chain(), 1)
    child = _brief_of(world, made.draft_id)
    with pytest.raises(ValueError, match="server's to write"):
        _try(_world(), child, 0)


def test_follows_try_only_on_extend() -> None:
    world = _world()
    made = _try(world, _chain(), 1)
    part = _brief_of(world, made.draft_id).media.part
    assert part is not None and part.mode == "extend"
    PartRef.model_validate({**part.model_dump(), "follows_try": uuid4()})
    with pytest.raises(ValueError, match="follows the try"):
        PartRef.model_validate({**part.model_dump(), "mode": "reference", "follows_try": uuid4()})
    # a part that follows nothing dumps exactly as one stored before the field
    plain = PartRef.model_validate({**part.model_dump(), "follows_try": None})
    assert "follows_try" not in plain.model_dump(mode="json")
    assert "follows_try" in part.model_dump(mode="json")


# ---------------------------------------------------------------------------
# the previous file, as the pure branch reads it


def _sibling(**over: Any) -> SiblingPart:
    base = {
        "index": 1,
        "draft_id": uuid4(),
        "status": GENERATED,
        "params": {"part": {"raw_key": f"t/{TENANT_ID}/generated/x/raw.mp4"}},
    }
    return SiblingPart(**(base | over))


def test_previous_lookup_follows_try() -> None:
    """D14, D15: the previous TRY is read as the one part right before; still being made it
    waits; failed, purged, expired, removed or gone it is `missing` with the owner's text."""
    ready = pick_previous_of_try(2, _sibling())
    assert ready.state == "ready" and ready.source is not None and ready.source.index == 1
    assert pick_previous_of_try(2, _sibling(status="drafting")).state == "waiting"
    for broken in (
        pick_previous_of_try(2, None),
        pick_previous_of_try(2, _sibling(status=FAILED)),
        pick_previous_of_try(2, _sibling(purged=True)),
        pick_previous_of_try(2, _sibling(removed=True)),
        pick_previous_of_try(2, _sibling(), expired=True),
    ):
        assert broken.state == "missing" and broken.detail == PREVIOUS_TRY_FAILED_TEXT
    # made, but with no file to continue, or its draft expired at the provider: nothing will
    # wake it again, so it fails (and gives its vista previa back) instead of waiting for good
    assert pick_previous_of_try(2, _sibling(params=None)).state == "missing"
    old = {"part": {"raw_key": "x/raw.mp4"}, "draft": {"created_at": 1.0}}
    assert pick_previous_of_try(2, _sibling(params=old), now=1e9).state == "missing"
    assert PREVIOUS_TRY_FAILED_TEXT == (
        "La parte anterior ya no está disponible, así que esta no se pudo hacer. "
        "No se descontó nada de tu plan."
    )


def test_a_try_after_a_failed_try_fails_without_a_paid_call() -> None:
    """D15: the producer, told the previous try did not come out, fails the part with the
    owner's text — before any file is read or any request sent to the provider."""
    producer, store, seedance, _previous, links = _setup(
        PreviousLookup("missing", detail=PREVIOUS_TRY_FAILED_TEXT)
    )
    before = dict(store.files)
    outcome = _produce(producer, _extend_brief(), uuid4())
    assert outcome.failure == FailureReason.PART_FAILED.value
    assert outcome.detail == PREVIOUS_TRY_FAILED_TEXT
    assert seedance.requests == [] and links.calls == [] and store.files == before


def test_a_try_after_a_settled_try_with_an_expired_draft_fails_in_production() -> None:
    """Through the producer, not only the lookup: the previous try came out but its provider
    draft expired — the part fails with the owner's text, before any paid call."""
    previous = _sibling(
        params={
            "part": {"raw_key": f"t/{TENANT_ID}/generated/x/raw.mp4"},
            "draft": {"created_at": 1.0},
        }
    )
    lookup = pick_previous_of_try(2, previous)
    assert lookup.state == "missing"
    producer, store, seedance, _p, links = _setup(lookup)
    outcome = _produce(producer, _extend_brief(), uuid4())
    assert outcome.failure == FailureReason.PART_FAILED.value
    assert outcome.detail == PREVIOUS_TRY_FAILED_TEXT
    assert seedance.requests == [] and links.calls == []


# ---------------------------------------------------------------------------
# cases 39-41, 43: the double touch


def test_double_try_charges_two_in_one_call() -> None:
    world = _world()
    charged = _spy_charges(world)
    made = _try(world, _chain(), 1)
    assert charged == [2]  # ONE `charge_many`, two rows
    assert [d for _, d in world.dispatcher.calls] == list(made.chain)  # the root first
    assert set(_rows(world)) == set(made.chain)
    assert _follows(world, made.chain[1]) == made.chain[0]


def test_double_try_short_balance_writes_nothing() -> None:
    world = _world(previews_used=load_weights().monthly_preview_quota - 1)  # ONE left
    with pytest.raises(NotEnoughCreations):
        _try(world, _chain(), 1)
    _nothing_written(world)


def test_double_try_same_key_returns_same_chain() -> None:
    world = _world()
    key = uuid4()
    first = _try(world, _chain(), 1, try_key=key)
    rows, calls = dict(_rows(world)), list(world.dispatcher.calls)
    again = _try(world, _chain(), 1, try_key=key)
    assert again.chain == first.chain and again.draft_id == first.draft_id
    assert again.charged_previews == 0
    assert _rows(world).keys() == rows.keys() and world.dispatcher.calls == calls
    assert len(world.repo.drafts) == 2


def test_the_links_behind_the_touched_one_get_derived_keys() -> None:
    """D20: the touched try has the touch's key; the one made behind it a key derived from it
    and its fingerprint — the same touch always gives the same ones."""
    world = _world()
    key = uuid4()
    made = _try(world, _chain(), 1, try_key=key)
    root, last = made.chain
    assert world.repo.drafts[last].try_key == key
    derived = world.repo.drafts[root].try_key
    other = _world()
    again = _try(other, _chain(), 1, try_key=key)
    assert other.repo.drafts[again.chain[0]].try_key == derived != key


def test_try_previous_alone_reuses_chain_link() -> None:
    """Case 43 (P5 = A): after the double touch, touching A alone returns A, no charge."""
    world = _world()
    brief = _chain()
    made = _try(world, brief, 1)
    rows = dict(_rows(world))
    alone = _try(world, brief, 0)
    assert alone.draft_id == made.chain[0] and alone.charged_previews == 0
    assert _rows(world).keys() == rows.keys() and len(world.repo.drafts) == 2


# ---------------------------------------------------------------------------
# cases 45-46b, 47-48: how many tries a touch may make


def test_long_chain_three_untried_refused_writes_nothing() -> None:
    world = _world()
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, _chain(3), 2)
    assert refused.value.code == cap.AI_PART_TRY_CHAIN_TOO_LONG == "ai_part_try_chain_too_long"
    assert refused.value.owner_message == "Primero prueba la parte 1; después podrás probar esta."
    _nothing_written(world)


def test_long_chain_after_root_tried_two_pass() -> None:
    """Case 45b: A first (1), then F (E and F: 2), A reused as the anchor."""
    world = _world()
    brief = _chain(3)
    root = _try(world, brief, 0)
    last = _try(world, brief, 2)
    assert last.charged_previews == 2 and len(last.chain) == 3 and last.chain[0] == root.draft_id
    assert _follows(world, last.chain[1]) == root.draft_id
    assert _follows(world, last.chain[2]) == last.chain[1]
    assert len(_rows(world)) == 3


def test_try_quote_chain_too_long() -> None:
    world = _world()
    quote = _quote(world, _chain(3), 2)
    assert quote.previews is None and quote.refusal is not None
    assert quote.refusal.first_untried == 1 and quote.refusal.code == cap.AI_PART_TRY_CHAIN_TOO_LONG
    assert quote.refusal.text == "Primero prueba la parte 1; después podrás probar esta."
    _nothing_written(world)


def test_chain_too_long_names_first_untried() -> None:
    """Case 45d: A live, E, F and G untried, G touched — the part to try first is E (2), the
    first part with no try in the stretch, not the root."""
    world = _world()
    brief = _chain(4)
    _try(world, brief, 0)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, brief, 3)
    assert refused.value.owner_message == "Primero prueba la parte 2; después podrás probar esta."
    quote = _quote(world, brief, 3)
    assert quote.refusal is not None and quote.refusal.first_untried == 2
    # E costs ONE, and then G only two
    _try(world, brief, 1)
    assert _quote(world, brief, 3).previews == 2


def test_long_chain_reuses_live_anchor() -> None:
    world = _world()
    brief = _chain(3)
    root = _try(world, brief, 0)
    quote = _quote(world, brief, 2)
    assert quote.previews == 2 and quote.reused == root.draft_id and quote.slots == (2, 3)


def test_live_identical_try_reused_no_charge() -> None:
    """Case 46b (P5 = A): the same part tried again under another key is the live try."""
    world = _world()
    brief = _chain()
    made = _try(world, brief, 1)
    rows = dict(_rows(world))
    again = _try(world, brief, 1)
    assert again.draft_id == made.draft_id and again.chain == made.chain
    assert again.charged_previews == 0 and _rows(world).keys() == rows.keys()
    assert len(world.repo.drafts) == 2


def test_try_quote_zero_when_reused() -> None:
    world = _world()
    brief = _chain()
    made = _try(world, brief, 1)
    quote = _quote(world, brief, 1)
    assert quote.previews == 0 and quote.reused == made.draft_id and quote.slots == ()
    assert cap.try_button_text(0) == "Ver la prueba"


def test_try_quote_changed_writes_nothing() -> None:
    """Case 47: the screen showed 2; by the touch A is alive, so it would be 1 — refused,
    nothing written, nothing charged."""
    world = _world()
    brief = _chain()
    shown = _quote(world, brief, 1)
    assert shown.previews == 2
    _try(world, brief, 0)
    rows, drafts = dict(_rows(world)), dict(world.repo.drafts)
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _try(world, brief, 1, expected_previews=shown.previews)
    assert refused.value.code == cap.AI_PART_TRY_QUOTE_CHANGED == "ai_part_try_quote_changed"
    assert refused.value.owner_message == (
        "El costo cambió: ahora es 1 vista previa. Revísalo y vuelve a tocar."
    )
    assert _rows(world).keys() == rows.keys() and world.repo.drafts == drafts
    assert cap.quote_changed_text(2) == (
        "El costo cambió: ahora son 2 vistas previas. Revísalo y vuelve a tocar."
    )


def test_a_stale_quote_with_nothing_left_to_make_shows_the_live_try() -> None:
    """P5 = A, D20: two touches at once with other keys — the second finds everything made, so
    whatever the screen expected, it gets the live try («Ver la prueba»), charged nothing."""
    world = _world()
    brief = _chain()
    made = _try(world, brief, 1)
    rows = dict(_rows(world))
    again = _try(world, brief, 1, expected_previews=2)
    assert again.draft_id == made.draft_id and again.charged_previews == 0
    assert _rows(world).keys() == rows.keys()


@pytest.mark.parametrize("previews", [0, 1, 2])
def test_try_quote_matches_charge(previews: int) -> None:
    """Case 48: the free read says what the touch charges, and reads nothing it writes."""
    world = _world()
    brief = _chain()
    if previews == 0:
        _try(world, brief, 1)
    elif previews == 1:
        _try(world, brief, 0)
    before = len(_rows(world))
    quote = _quote(world, brief, 1)
    assert quote.previews == previews and quote.refusal is None
    assert len(_rows(world)) == before  # the read charged nothing
    made = _try(world, brief, 1, expected_previews=quote.previews)
    assert made.charged_previews == previews and len(_rows(world)) == before + previews
    assert len(quote.slots) == previews
    assert cap.try_button_text(1) == "Probar esta parte · 1 vista previa"
    assert cap.try_button_text(2) == "Probar las 2 partes · 2 vistas previas"


# ---------------------------------------------------------------------------
# the fingerprint and the expiry of a chain


def test_extend_fingerprint_includes_previous() -> None:
    """D16, case 33: a change in the previous part changes the next one's fingerprint."""
    one, other = _world(), _world()
    same = _try(one, _chain(), 1)
    again = _try(other, _chain(), 1)
    assert same.fingerprint == again.fingerprint
    changed = _try(_world(), _chain(first="Otra arepa distinta"), 1)
    assert changed.fingerprint != same.fingerprint
    child = _brief_of(one, same.draft_id)
    price = weight_for(child)
    draft = one.repo.drafts[same.draft_id]
    args = {
        "voice_version": draft.voice_profile_version or 0,
        "pipeline_version": draft.pipeline_version,
        "price": price,
    }
    bare = cap.part_fingerprint(child, **args)
    after_a = cap.part_fingerprint(child, previous="a", **args)
    after_b = cap.part_fingerprint(child, previous="b", **args)
    assert len({bare, after_a, after_b}) == 3
    # the stored one is read back chained: the same answer the touch gave
    listed = {t.draft_id: t for t in one.service.tries_of(TENANT_ID, BRAND_ID)}
    assert listed[same.draft_id].fingerprint == same.fingerprint


def test_a_chain_with_an_expired_link_is_not_live() -> None:
    """A on day 0, E on day 3, F on day 4: on day 5.1 A is gone, so E and F — still inside
    their own 5 days — are no longer live, listed or reused."""
    world = _world()
    brief = _chain(3)
    day0 = world.clock[0]
    ids = []
    for at, entry in ((0, 0), (3, 1), (4, 2)):
        world.clock[0] = day0 + timedelta(days=at)
        ids.append(_try(world, brief, entry).draft_id)
        world.repo.drafts[ids[-1]] = replace(
            world.repo.drafts[ids[-1]], created_at=day0 + timedelta(days=at)
        )
    world.clock[0] = day0 + timedelta(days=4.5)
    assert len(world.service.tries_of(TENANT_ID, BRAND_ID)) == 3
    world.clock[0] = day0 + timedelta(days=5.1)
    assert world.service.tries_of(TENANT_ID, BRAND_ID) == ()
    quote = _quote(world, brief, 2)
    assert quote.previews is None and quote.reused is None  # F is not reused: 3 untried


def test_chain_expires_at_first_link() -> None:
    """D17, case 37: a link is adoptable until the FIRST of its chain expires."""
    world = _world()
    brief = _chain()
    root = _try(world, brief, 0)
    created = world.repo.drafts[root.draft_id].created_at
    world.clock[0] = created + timedelta(days=2)
    made = _try(world, brief, 1)
    # E was made 2 days after A, yet it is only adoptable for A's days
    assert made.expires_at == created + cap.CLIP_AI_PART_TRY_TTL
    own = world.repo.drafts[made.draft_id].created_at + cap.CLIP_AI_PART_TRY_TTL
    assert made.expires_at <= own
    listed = {t.draft_id: t for t in world.service.tries_of(TENANT_ID, BRAND_ID)}
    assert listed[made.draft_id].expires_at == made.expires_at
    assert listed[made.draft_id].chain == (root.draft_id, made.draft_id)
    # A expired and E not: E leaves the list, it is not adopted, and nothing is given back
    world.repo.drafts[made.draft_id] = replace(
        world.repo.drafts[made.draft_id], created_at=created + timedelta(days=4)
    )
    world.clock[0] = created + cap.CLIP_AI_PART_TRY_TTL + timedelta(seconds=1)
    assert world.service.tries_of(TENANT_ID, BRAND_ID) == ()
    assert [r.status for r in _rows(world).values()] == ["charged", "charged"]


# ---------------------------------------------------------------------------
# «Crear» takes a chain by its longest valid prefix (D16)


def test_create_adopts_chain_no_second_charge() -> None:
    """Case 29: A and E tried, then «Crear»: both are the Clip's parts, in their places, and
    only the Clip itself is charged."""
    world = _world()
    brief = _chain()
    made = _try(world, brief, 1)
    rows_before = len(_rows(world))
    clip = _create(world, brief)
    assert set(clip.part_ids) == set(made.chain) and clip.part_ids == made.chain
    assert world.repo.parents[made.chain[0]] == (clip.clip_id, 1)
    assert world.repo.parents[made.chain[1]] == (clip.clip_id, 2)
    assert world.repo.adopt_calls == 1  # ONE statement for the whole chain
    assert len(_rows(world)) == rows_before + 1  # the Clip, nothing else
    assert [r.status for d, r in _rows(world).items() if d in made.chain] == ["charged"] * 2
    sent = [d for _, d in world.dispatcher.calls]
    assert sent.count(made.chain[0]) == 1 and sent.count(made.chain[1]) == 1


@pytest.mark.parametrize("state", ["changed", "expired", "failed"])
def test_create_chain_broken_at_previous_charges_both(state: str) -> None:
    """Case 30: A is no longer valid — E is not taken either; both are made and charged."""
    world = _world()
    made = _try(world, _chain(), 1)
    root, last = made.chain
    if state == "changed":
        brief = _chain(first="Otra arepa distinta")
    else:
        brief = _chain()
    if state == "expired":
        created = world.repo.drafts[root].created_at
        world.clock[0] = created + cap.CLIP_AI_PART_TRY_TTL + timedelta(seconds=1)
    if state == "failed":
        _settle(world, root, status=FAILED)
    before = len(_rows(world))
    clip = _create(world, brief)
    assert root not in clip.part_ids and last not in clip.part_ids
    assert len(clip.part_ids) == 2 and world.repo.adopt_calls == 0
    assert len(_rows(world)) == before + 3  # the two parts and the Clip


def test_create_chain_broken_at_extend_charges_only_extend() -> None:
    """Case 31: only E changed — A is taken (no charge), E is made and charged."""
    world = _world()
    made = _try(world, _chain(), 1)
    root, last = made.chain
    changed = _chain(changed=1)
    before = len(_rows(world))
    clip = _create(world, changed)
    assert root in clip.part_ids and last not in clip.part_ids
    assert world.repo.parents[root] == (clip.clip_id, 1)
    assert len(_rows(world)) == before + 2  # E and the Clip


def test_create_chain_prefix_only() -> None:
    """Case 32: A→E→F with E changed — A is taken; E and F are made and charged (F follows
    the new E, so the old F would continue a file the Clip does not show)."""
    world = _world()
    brief = _chain(3)
    _try(world, brief, 0)
    old = _try(world, brief, 2)
    root = old.chain[0]
    changed = _chain(3, changed=1)
    before = len(_rows(world))
    clip = _create(world, changed)
    assert root in clip.part_ids and not set(old.chain[1:]) & set(clip.part_ids)
    assert len(_rows(world)) == before + 3  # E, F and the Clip


def test_a_chained_try_taken_meanwhile_rolls_the_create_back() -> None:
    """D10 + D16: one try of the chain taken by another «Crear» — ONE statement, fewer rows
    back, and the whole «Crear» is refused: never a Clip with half a chain."""
    world = _world()
    made = _try(world, _chain(), 1)
    world.repo.stolen.add(made.chain[1])
    with pytest.raises(cap.ClipAiPartsRefused) as refused:
        _create(world, _chain())
    assert refused.value.code == cap.AI_PART_TRY_TAKEN
    assert world.repo.adopt_calls == 1


def test_a_reordered_chain_is_taken_and_its_places_rewritten() -> None:
    """The chain moves on the timeline (an own video before it): both are taken, in the new
    places, with their links intact."""
    world = _world()
    made = _try(world, _chain(), 1)
    flat = _chain()
    moved = _clip((_own(4.0), *flat.media.segments), flat.media.ai_parts)
    clip = _create(world, moved)
    assert clip.part_ids == made.chain
    assert _follows(world, made.chain[1]) == made.chain[0]


# ---------------------------------------------------------------------------
# the generation queue off: charged work would run in the screen's own process


@pytest.mark.parametrize("value", ["inline", "", "nope"])
def test_queue_off_refuses_before_writing_or_charging(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """«Probar esta parte» and «Crear» with AI parts, with the queue off (the default `inline`,
    or a malformed switch, which fails closed): refused before any row or charge."""
    from qualify_api.creative.queue_dispatch import QUEUE_OFF_TEXT, SWITCH

    monkeypatch.setenv(SWITCH, value)
    world = _world()
    brief = _chain()
    with pytest.raises(cap.ClipAiPartsRefused) as touched:
        _try(world, brief, 1)
    with pytest.raises(cap.ClipAiPartsRefused) as created:
        _create(world, brief)
    for refused in (touched, created):
        assert refused.value.code == cap.QUEUE_OFF_CODE == "queue_off"
        assert refused.value.owner_message == QUEUE_OFF_TEXT
    assert QUEUE_OFF_TEXT == (
        "Ahora no podemos crear con IA. Inténtalo más tarde; mientras, puedes armar tu video "
        "con tus fotos y videos."
    )
    quote = _quote(world, brief, 1)
    assert quote.previews is None and quote.refusal is not None
    assert quote.refusal.code == "queue_off" and quote.refusal.text == QUEUE_OFF_TEXT
    _nothing_written(world)


def test_queue_on_changes_nothing() -> None:
    world = _world()
    made = _try(world, _chain(), 1)
    assert made.charged_previews == 2
    assert _quote(world, _chain(), 1).refusal is None
