"""m-25195547 «elige cómo se verá tu marca antes de crear», offline: what waits for the choice
and what goes on. The rule itself, row by row, is in `test_brand_style_gate_db.py`."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

import pytest
from packages.api.tests.test_angle_sets import (
    TENANT,
    USER,
    FakeDrafts,
    _create,
    _land,
    _service,
)
from packages.api.tests.test_content_service import (
    BRAND_ID,
    TENANT_ID,
    USER_ID,
    FakeRouter,
    _generated_draft_with_variant,
    copy_dict,
    make_brief,
    make_kit,
    make_service,
    make_voice,
    ok_outcome,
)
from packages.api.tests.test_planner_monthly_post_job import FakeDrafts as MonthDrafts
from packages.api.tests.test_planner_monthly_post_job import FakeStore, T, _job
from packages.api.tests.test_planner_monthly_post_job import _brand as _month_brand
from qualify_creative.enums import ContentKind, SlideSource
from qualify_creative.schemas import CarouselSlide, CopyPayload, MediaInputs

from qualify_api.creative import angle_sets as angles_module
from qualify_api.creative import brand_style_gate as gate
from qualify_api.creative import service as service_module
from qualify_api.creative.angle_sets import ANGLE_FAILED, AngleNotActionable


def _refuse(*_args: object) -> None:
    raise gate.StyleChoiceRequired(4)


def _carousel(*sources: SlideSource):  # noqa: ANN202
    slides = tuple(CarouselSlide.model_construct(source=source) for source in sources)
    media = MediaInputs().model_copy(update={"slides": slides})
    return make_brief().model_copy(update={"kind": ContentKind.CAROUSEL, "media": media})


def test_only_images_templates_and_carousels_wait() -> None:
    waiting = {
        kind
        for kind in ContentKind
        if gate.takes_brand_design(make_brief().model_copy(update={"kind": kind}))
    }
    assert waiting == {ContentKind.STATIC_FLYER, ContentKind.TEMPLATE, ContentKind.CAROUSEL}


def test_the_owners_own_photos_go_out_as_they_are() -> None:
    assert not gate.takes_brand_design(_carousel(SlideSource.GALLERY, SlideSource.GALLERY))
    assert gate.takes_brand_design(_carousel(SlideSource.GALLERY, SlideSource.GENERATED))


def test_with_the_switch_off_the_state_is_never_read(monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_api.creative import brand_style

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    monkeypatch.setattr(brand_style, "active_style", _refuse)
    assert gate.options_to_choose(TENANT_ID, BRAND_ID) == 0


def test_a_refused_creation_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "require_style_choice", _refuse)
    service, repo, dispatcher = make_service(kit=make_kit(), voice=make_voice())
    with pytest.raises(gate.StyleChoiceRequired):
        service.create_draft(
            tenant_id=TENANT_ID, brand_id=BRAND_ID, brief=make_brief(), user_id=USER_ID
        )
    assert not repo.drafts and not repo.briefs and not dispatcher.calls


def test_approving_editing_and_another_version_go_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "require_style_choice", _refuse)
    router = FakeRouter([ok_outcome(copy_dict())])
    service, repo, dispatcher = make_service(router=router, kit=make_kit(), voice=make_voice())
    draft_id, variant_id = _generated_draft_with_variant(service, repo)
    edited = CopyPayload.model_validate(copy_dict())
    assert not service.edit_variant(
        tenant_id=TENANT_ID, variant_id=variant_id, copy=edited, user_id=USER_ID
    )
    service.reject(
        tenant_id=TENANT_ID, draft_id=draft_id, reason="x", user_id=USER_ID, regenerate=True
    )
    assert dispatcher.calls == [(TENANT_ID, draft_id)]
    # «Crearla otra vez»: the same piece again
    again = service.recreate(tenant_id=TENANT_ID, draft_id=draft_id, user_id=USER_ID)
    assert again != draft_id
    other, repo2, _ = make_service(
        router=FakeRouter([ok_outcome(copy_dict())]), kit=make_kit(), voice=make_voice()
    )
    approved_id, chosen = _generated_draft_with_variant(other, repo2)
    other.approve(tenant_id=TENANT_ID, draft_id=approved_id, variant_id=chosen, user_id=USER_ID)


def test_variations_wait_to_make_pieces_but_not_to_redo_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, repo, generator, drafts, _ = _service()
    set_id = _create(service)
    service.generate_pieces(tenant_id=TENANT, set_id=set_id, user_id=USER)
    first, second = repo.list_angles(tenant_id=TENANT, set_id=set_id)[:2]
    _land(drafts, first)
    monkeypatch.setattr(angles_module, "require_style_choice", _refuse)
    made = len(drafts.briefs)
    with pytest.raises(gate.StyleChoiceRequired):
        _create(service)
    repo.update_angle(tenant_id=TENANT, angle_id=second.id, status="proposed")
    with pytest.raises(gate.StyleChoiceRequired):
        service.generate_pieces(tenant_id=TENANT, set_id=set_id, user_id=USER)
    with pytest.raises(gate.StyleChoiceRequired):
        service.retry_angle(tenant_id=TENANT, angle_id=second.id, user_id=USER)
    assert len(drafts.briefs) == made and repo.angles[second.id].status == "proposed"
    service.regenerate_angle(tenant_id=TENANT, angle_id=first.id, user_id=USER)
    assert len(drafts.briefs) == made + 1


class _Waiting(MonthDrafts):
    """`create_draft` with the gate in front of it."""

    chosen = False

    def create_draft(self, **kwargs: object) -> UUID:
        if not self.chosen:
            raise gate.StyleChoiceRequired(4)
        return super().create_draft(**kwargs)


def test_the_monthly_post_waits_charges_nothing_and_goes_out_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brand = _month_brand()
    store, drafts = FakeStore({T: [brand]}), _Waiting()
    job = _job(store, drafts, monkeypatch)
    job.run([T], date(2026, 5, 1))
    job.run([T], date(2026, 5, 2))
    row = store.rows[(brand.brand_id, date(2026, 5, 1))]
    assert (row["status"], row["reason"], drafts.charges) == ("skipped", "style_not_chosen", 0)
    drafts.chosen = True
    job.run([T], date(2026, 5, 3))
    job.run([T], date(2026, 5, 4))
    assert store.rows[(brand.brand_id, date(2026, 5, 1))]["status"] == "created"
    assert drafts.charges == 1


class _Gated(FakeDrafts):
    """The draft engine with the rule in front of it: only a piece that keeps its design
    passes."""

    closed = False

    def create_draft(self, **kwargs: Any) -> UUID:
        if self.closed and not kwargs.get("keeps_design"):
            raise gate.StyleChoiceRequired(4)
        kwargs.pop("keeps_design", None)
        return super().create_draft(**kwargs)


def test_regenerating_asks_to_keep_the_design_so_the_old_piece_is_not_lost() -> None:
    drafts = _Gated()
    service, repo, _, _, _ = _service(drafts=drafts)
    set_id = _create(service)
    service.generate_pieces(tenant_id=TENANT, set_id=set_id, user_id=USER)
    angle = repo.list_angles(tenant_id=TENANT, set_id=set_id)[0]
    _land(drafts, angle)
    drafts.closed = True
    new_id = service.regenerate_angle(tenant_id=TENANT, angle_id=angle.id, user_id=USER)
    assert repo.angles[angle.id].draft_id == new_id


def test_options_ready_between_the_check_and_the_piece_leave_it_to_retry() -> None:
    """The set's own check passed and `create_draft` refused: nothing is left half made."""
    drafts = _Gated()
    service, repo, _, _, _ = _service(drafts=drafts)
    set_id = _create(service)
    service.generate_pieces(tenant_id=TENANT, set_id=set_id, user_id=USER)
    angle = repo.list_angles(tenant_id=TENANT, set_id=set_id)[0]
    repo.update_angle(tenant_id=TENANT, angle_id=angle.id, status=ANGLE_FAILED)
    drafts.closed = True
    with pytest.raises(AngleNotActionable, match="elige cómo se verá tu marca"):
        service.retry_angle(tenant_id=TENANT, angle_id=angle.id, user_id=USER)
    assert repo.angles[angle.id].status == ANGLE_FAILED
