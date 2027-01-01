"""m-25389196: saving a made Clip and its refusals; the parts taken out are not offered."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.creative.clip_ai_part_actions import AiPartView, ClipAiPartsView, ClipFilesMissing
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.local_cap import LocalDailyCapReached
from qualify_api.creative.parts import PartChangeRefused
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline.ai_parts import CLIP_AI_PARTS_SWITCH
from qualify_api.creative.video_pipeline.recipe import RecipeRefused
from qualify_creative.effects import RecipeProblem

from . import clip_made_editor_save as save
from . import clip_made_editor_vm as vm
from . import creative_provider
from .discard_dialog import freed_text
from .test_clip_made_editor_vm import _full

_TENANT, _USER, _CLIP = UUID(int=101), UUID(int=103), UUID(int=7)


def _saved(monkeypatch: pytest.MonkeyPatch, failure: Exception | None) -> tuple[Any, list[Any]]:
    calls: list[Any] = []

    def rearrange(**asked: Any) -> None:
        calls.append(asked)
        if failure is not None:
            raise failure

    monkeypatch.setattr(save, "clip_ai_part_actions", lambda: SimpleNamespace(rearrange=rearrange))
    return save.save_made_clip(_TENANT, _USER, _CLIP, _full(), 3), calls


def test_it_saves_the_whole_clip_over_the_version_that_was_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _full()
    outcome, (asked,) = _saved(monkeypatch, None)

    assert outcome == save.SaveOutcome()
    assert asked["expected_revision"] == 3
    assert (asked["tenant_id"], asked["user_id"], asked["clip_id"]) == (_TENANT, _USER, _CLIP)
    # what was not touched goes back exactly as it was read
    assert {k: asked[k] for k in ("segments", "text_layers", "effects")} == vm.save_args(clip)


@pytest.mark.parametrize(
    ("failure", "code", "said"),
    [
        (LocalDailyCapReached(used=10, cap=10), save.DAY_SPENT, "Ya usaste los 10 cambios de hoy"),
        (ClipAiPartsRefused("clip_moved", "Cambió."), save.MOVED, "Cambió."),
        (ClipAiPartsRefused("clip_busy", "Espera."), save.OTHER, "Espera."),
        (
            ClipAiPartsRefused("queue_off", "Ahora no podemos crear con IA."),
            save.OTHER,
            "Por ahora no podemos armar tu video. Tus cambios siguen aquí",
        ),
        (PartChangeRefused("No se puede."), save.OTHER, "No se puede."),
        (UnknownDraft("x"), save.OTHER, "No pudimos guardar tus cambios."),
        (
            RecipeRefused([RecipeProblem(code="malformed_key", part=None, field="x")]),
            save.OTHER,
            "",
        ),
    ],
)
def test_every_refusal_is_said_in_the_owners_words(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, code: str, said: str
) -> None:
    outcome, _calls = _saved(monkeypatch, failure)

    assert outcome.code == code
    assert outcome.text and outcome.text.startswith(said)
    assert "malformed_key" not in outcome.text


def test_a_missing_file_is_named_as_the_timeline_names_it(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome, _calls = _saved(monkeypatch, ClipFilesMissing((0,), "x"))

    assert (outcome.code, outcome.missing) == (save.FILES_MISSING, ("block-1",))
    assert outcome.text.startswith("Ya no encontramos Foto 1.")


def test_a_part_out_of_the_video_is_not_a_child_of_the_clip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    played, out, removed = uuid4(), uuid4(), uuid4()
    brief = uuid4()
    rows = [
        SimpleNamespace(id=played, removed=False),
        SimpleNamespace(id=out, removed=False),
        SimpleNamespace(id=removed, removed=True),
    ]
    asked: list[dict[str, Any]] = []

    def unplayed_parts(**what: Any) -> frozenset[UUID]:
        asked.append(what)
        return frozenset({out})

    repo = SimpleNamespace(
        get_draft=lambda **_k: SimpleNamespace(brief_id=brief), unplayed_parts=unplayed_parts
    )
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    monkeypatch.setattr(
        creative_provider, "_plain_parts", lambda: SimpleNamespace(parts_of=lambda **_k: rows)
    )

    assert creative_provider._clip_children(_TENANT, _CLIP, ()) == [played]
    assert asked == [
        {"tenant_id": _TENANT, "clip_id": _CLIP, "brief_id": brief, "version_id": None}
    ]


@pytest.mark.parametrize(
    ("used", "said"),
    [(9, ""), (10, "Hoy ya no quedan cambios. Mañana podrás editar este video."), (None, "")],
)
def test_the_day_is_told_by_the_count_saving_goes_by(
    monkeypatch: pytest.MonkeyPatch, used: int | None, said: str
) -> None:
    monkeypatch.delenv("QUALIFY_LOCAL_DAILY_CAP", raising=False)

    def count(**_k: Any) -> int:
        if used is None:
            raise RuntimeError("sin base")  # not known: he edits, and saving decides
        return used

    repo = SimpleNamespace(local_builds_today=count)
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    assert save.day_spent_text(_TENANT) == said


def test_not_knowing_what_is_unplayed_leaves_no_part_out(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(**_k: Any) -> None:
        raise RuntimeError("sin base")

    repo = SimpleNamespace(unplayed_parts=broken)
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    assert creative_provider._unplayed_parts(_TENANT, _CLIP, uuid4()) == frozenset()


def _seen(monkeypatch: pytest.MonkeyPatch, status: str, *parts: AiPartView, out: UUID) -> None:
    """What the provider reads of the Clip, `out` taken out of its video."""
    clip = SimpleNamespace(brief_id=uuid4(), brand_id=_TENANT, active_version_id=uuid4())
    brief = SimpleNamespace(media=SimpleNamespace(clip_avatar_plan=None))
    repo = SimpleNamespace(
        get_draft=lambda **_k: clip,
        get_brief=lambda **_k: brief,
        unplayed_parts=lambda **_k: frozenset({out}),
    )
    store = SimpleNamespace(parts_of=lambda **_k: ())
    view = ClipAiPartsView(_CLIP, status, False, parts)
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    monkeypatch.setattr(creative_provider, "_plain_parts", lambda: store)
    monkeypatch.setattr(creative_provider, "clip_ai_part_reader", lambda *_a: view)
    monkeypatch.setattr(creative_provider, "_video_segments", lambda *_a: [])
    monkeypatch.setattr(creative_provider, "_ai_part_blocks", lambda *_a: ({}, {}))
    monkeypatch.setattr(creative_provider, "_previews_left", lambda *_a: None)
    monkeypatch.setattr(creative_provider, "recovering_previews", lambda *_a: frozenset())
    monkeypatch.setattr(creative_provider, "draft_queued", lambda *_a: False)


def test_the_wait_does_not_list_a_part_taken_out(monkeypatch: pytest.MonkeyPatch) -> None:
    kept, out = uuid4(), uuid4()
    one, two = (AiPartView(i, n, "reference", "ready") for n, i in enumerate((kept, out), 1))
    _seen(monkeypatch, "drafting", one, two, out=out)
    read = creative_provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and [p.part_id for p in read.parts] == [str(kept)]

    _seen(monkeypatch, "drafting", two, out=out)
    assert creative_provider.clip_parts_wait_read(_TENANT, _CLIP) is None


def test_on_its_first_create_every_part_is_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    """It waits for all of them and its video plays none yet: none was taken out."""
    parts = [AiPartView(uuid4(), n, "reference", "creating") for n in (1, 2)]
    _seen(monkeypatch, "drafting", *parts, out=parts[1].part_id)
    segments = tuple(SimpleNamespace(kind="ai_part", key=f"ai_part:{n}") for n in (0, 1))
    media = SimpleNamespace(segments=segments, derived_from_brief_id=None, clip_avatar_plan=None)
    clip = SimpleNamespace(brief_id=uuid4(), brand_id=_TENANT, active_version_id=None)
    repo = SimpleNamespace(
        get_draft=lambda **_k: clip,
        get_brief=lambda **_k: SimpleNamespace(media=media),
        unplayed_parts=lambda **_k: frozenset({parts[1].part_id}),
    )
    view = ClipAiPartsView(_CLIP, "drafting", True, tuple(parts))
    monkeypatch.setattr(creative_provider, "_plain_repository", lambda: repo)
    monkeypatch.setattr(creative_provider, "clip_ai_part_reader", lambda *_a: view)

    read = creative_provider.clip_parts_wait_read(_TENANT, _CLIP)
    assert read is not None and [p.slot for p in read.parts] == [1, 2]


def test_a_part_taken_out_is_not_offered_to_make_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server gives it no actions (`parts_view`): nothing else to leave out here."""
    kept, out = uuid4(), uuid4()
    one = AiPartView(kept, 1, "reference", "ready", actions=("redo",))
    two = AiPartView(out, 2, "reference", "ready")
    _seen(monkeypatch, "generated", one, two, out=out)
    read = creative_provider.clip_made_parts_read(_TENANT, _CLIP)
    assert read is not None and [p.part_id for p in read.parts] == [str(kept)]


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (0, ""),
        (1, "Te devolvimos 1 segundo de lo que quitaste."),
        (6, "Te devolvimos 6 segundos de lo que quitaste."),
    ],
)
def test_saving_says_the_seconds_of_what_was_taken_out(
    monkeypatch: pytest.MonkeyPatch, seconds: int, said: str
) -> None:
    done = SimpleNamespace(seconds_back=seconds)
    monkeypatch.setattr(
        save, "clip_ai_part_actions", lambda: SimpleNamespace(rearrange=lambda **_: done)
    )
    outcome = save.save_made_clip(_TENANT, _USER, _CLIP, _full(), 3)

    assert outcome == save.SaveOutcome(seconds_back=seconds)
    assert freed_text(outcome.seconds_back) == said


def test_the_logo_goes_with_the_save_only_when_he_changed_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[Any] = []
    actions = SimpleNamespace(rearrange=lambda **asked: calls.append(asked))
    monkeypatch.setattr(save, "clip_ai_part_actions", lambda: actions)
    logo = {"key": f"t/{_TENANT}/brands/b/assets/logo.png", "x": 0.1, "y": 0.2, "width": 0.3}

    save.save_made_clip(_TENANT, _USER, _CLIP, _full(), 3)
    save.save_made_clip(_TENANT, _USER, _CLIP, vm.set_logo(_full(), logo).clip, 3)

    assert "logo" not in calls[0]
    assert calls[1]["logo"].key == logo["key"] and calls[1]["logo"].placement.width == 0.3
