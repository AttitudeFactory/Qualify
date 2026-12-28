"""`db`-marked tests of «Diseño libre»: the real steps, lease and layer rows in Postgres; Claude,
the render service and the vendor are the fakes of `test_free_run`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import select, text

from qualify_api.business_info.stale import stale_piece
from qualify_api.catalog.models import BrandProduct
from qualify_api.creative import media, pipeline
from qualify_api.creative import models as orm
from qualify_api.creative.free_design_switch import FREE_DESIGN, FREE_DESIGN_SWITCH_ENV
from qualify_api.creative.image_pipeline import compose, compose_run
from qualify_api.creative.image_pipeline.compose_run import RenderWait
from qualify_api.creative.image_pipeline.free_steps import design_step
from qualify_api.creative.image_pipeline.style_context import DbStyleContext
from qualify_api.creative.image_pipeline.style_notices import (
    FREE_NOTE_ON_THE_PAGE,
    FREE_NOTE_START,
    FREE_NOTE_THEIRS,
    LEFT_OUT_PARAM,
)
from qualify_api.planner.draft_post_reader import DraftPostReader

from .test_free_run import BAD, GOOD, YES, Piece, _fallback, _html, _png
from .test_image_style_run import CHAIR, flyer, on  # noqa: F401 - `on` is autouse
from .test_image_style_run_db import _asked_again, _chair, _queued, _shown_file
from .test_piece_style_db import (
    _draft,
    _finish,
    _layers,
    _use,
    _version,
    world,  # noqa: F401 - a fixture
)
from .test_text_edit import Composer
from .test_text_edit_db import Business, _approve, _event, _service

pytestmark = pytest.mark.db

CONTEXT = DbStyleContext()


@pytest.fixture(autouse=True)
def fakes(world, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, str(world["a"].tenant))
    for module in (media, compose, compose_run):
        monkeypatch.setattr(module, "to_meta_jpeg", lambda data: data)
    monkeypatch.setattr(media, "to_reference_jpeg", lambda data: data)
    monkeypatch.setattr(compose, "render_ad_slides", lambda **kwargs: kwargs["scenes"])


def _made(monkeypatch: pytest.MonkeyPatch, w: Business, *script: Any) -> Piece:
    product, key = _chair(w)
    brief = flyer(product_keys=(key,)).model_copy(update={"brand_id": w.brand})
    piece = Piece(monkeypatch, *script, brief=brief, products=(replace(CHAIR, product_id=product),))
    logo = f"t/{w.tenant}/brand/logo.png"
    piece.kit = piece.kit.model_copy(update={"logo_asset_key": logo})
    piece.files.files |= {key: _png((9, 90, 9)), logo: _png((1, 1, 200))}
    piece.producer._style_context = piece.producer._layer_context = None
    piece.tenant, piece.draft, piece.product = w.tenant, _draft(w), product
    return piece


def _one(piece: Piece, revision: int = 1) -> Any:
    store = pipeline.PipelineStore()
    run = store.acquire(piece.tenant, piece.draft, revision, "generation")
    assert run is not None
    router = piece.producer._router
    inner = router.router if isinstance(router, pipeline.CheckpointRouter) else router
    piece.producer._router = pipeline.CheckpointRouter(inner, store, piece.files)
    try:
        with pipeline.preparing(run):
            return piece.make(revision)
    finally:
        store.release(run, completed=False)


def _passes(piece: Piece, revision: int = 1, between: Callable[[], None] = lambda: None) -> Any:
    for _ in range(30):
        try:
            return _one(piece, revision)
        except RenderWait:
            piece.now += timedelta(minutes=1)
            between()
    raise AssertionError("the piece never ended")


def _step(w: Business, piece: Piece, step: int) -> Any:
    with tenant_session(w.tenant) as session:
        return session.execute(
            text(
                "SELECT request, result, error FROM creative_pipeline_steps"
                " WHERE draft_id = :d AND step = :s"
            ),
            {"d": piece.draft, "s": step},
        ).one_or_none()


def test_the_piece_and_its_design_are_stored(world, monkeypatch) -> None:  # noqa: F811
    w, other = world["a"], world["b"]
    piece = _made(monkeypatch, w, _html(GOOD), YES)
    _queued(w, piece)
    outcome = _passes(piece)
    assert outcome.failure is None and len(piece.designer.asked) == 2
    # the answer and what it cost, in the same row
    saved = _step(w, piece, design_step(0, 0)).result
    assert GOOD in str(saved) and Decimal(saved["usd"]) > 0
    assert _step(other, piece, design_step(0, 0)) is None

    _finish(w, piece.draft, *outcome.media)
    [layer] = _layers(w, piece.draft)
    assert (layer.layout_id, layer.model_id) == (FREE_DESIGN, "claude-opus-5-6")
    assert layer.style_version_id is None and layer.recipe_variant_id is None
    assert "{{precio}}" in layer.spec["html"] and layer.spec["facts"]["precio"] == "$22.000"
    assert _layers(other, piece.draft) == []
    assert CONTEXT.shows_free_design(w.tenant, piece.draft)
    assert not CONTEXT.shows_free_design(other.tenant, piece.draft)

    # «Cambiar textos» is not offered, and the piece opens as any other
    service = _service(Composer(), piece.files)
    assert service.image_text_slides(tenant_id=w.tenant, draft_id=piece.draft) == ()
    detail = service.get_draft(tenant_id=w.tenant, draft_id=piece.draft)
    assert detail.long_design is False and detail.warnings == ()

    # and the notice of old prices reads it
    assert stale_piece(w.tenant, w.brand, piece.draft) is None
    with tenant_session(w.tenant) as session:
        session.get(BrandProduct, piece.product).price_amount = Decimal("25000")
    assert stale_piece(w.tenant, w.brand, piece.draft).kinds == {"price"}


def test_dying_before_the_save_leaves_the_hold_in_its_row(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    piece = _made(monkeypatch, w, _html(GOOD), YES)
    _queued(w, piece)

    class Killed(BaseException):
        pass

    def killed(*_a: Any, **_k: Any) -> None:
        raise Killed

    with monkeypatch.context() as patched:
        patched.setattr(pipeline.PipelineStore, "complete_step", killed)
        with pytest.raises(Killed):
            _one(piece)
    row = _step(w, piece, design_step(0, 0))
    assert row.result is None and row.error and Decimal(row.request["hold_usd"]) > 0
    missed = _fallback(_passes(piece))
    assert missed["detail"] == "call_unknown" and len(piece.designer.asked) == 1


def test_the_connection_is_not_held_during_a_call(world, monkeypatch) -> None:  # noqa: F811
    """No transaction is open while Claude or the render service answers."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    w = world["a"]
    piece = _made(monkeypatch, w, _html(GOOD), YES)
    _queued(w, piece)
    opened: set[int] = set()
    seen: list[int] = []

    def begin(_session: Session, transaction: Any, _conn: Any) -> None:
        opened.add(id(transaction))

    def end(_session: Session, transaction: Any) -> None:
        opened.discard(id(transaction))

    ask, draw = piece.designer.create, piece.drawer

    def asked(**kwargs: Any) -> Any:
        seen.append(len(opened))
        return ask(**kwargs)

    def drawn(request: Any) -> Any:
        seen.append(len(opened))
        return draw(request)

    piece.designer.messages.create = asked
    piece.producer._free_composer = drawn
    event.listen(Session, "after_begin", begin)
    event.listen(Session, "after_transaction_end", end)
    try:
        assert _passes(piece).failure is None
    finally:
        event.remove(Session, "after_begin", begin)
        event.remove(Session, "after_transaction_end", end)
    assert len(seen) == 4 and set(seen) == {0}


def test_another_version_that_fails_keeps_the_piece_they_see(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    piece = _made(monkeypatch, w, _html(GOOD), YES, *[_html(BAD)] * 4)
    _finish(w, piece.draft, *piece.make().media)
    before = _shown_file(w, piece.draft)
    _asked_again(w, piece.draft)
    outcome = piece.make(revision=2)
    assert outcome.media == () and outcome.cause == "free_design:no_design"
    service = _service(Composer(), piece.files)
    service._keep_previous_version(
        tenant_id=w.tenant,
        draft=service._repo.get_draft(tenant_id=w.tenant, draft_id=piece.draft),
        usage=[],
        spent=outcome.spent_usd,
        detail=outcome.detail,
        cause=outcome.cause,
    )
    assert _shown_file(w, piece.draft) == before
    with tenant_session(w.tenant) as session:
        draft = session.get(orm.ContentDraft, piece.draft)
        assert draft.status == "generated"
        assert "el diseño no quedó bien esta vez" in draft.failure_detail
        assert "free_design" not in draft.failure_detail


def test_a_piece_that_missed_the_design_says_it_in_plain_words(world, monkeypatch) -> None:  # noqa: F811
    w = world["a"]
    piece = _made(monkeypatch, w, *[_html(BAD)] * 4)
    _finish(w, piece.draft, *piece.make().media)
    assert not CONTEXT.shows_free_design(w.tenant, piece.draft)
    detail = _service(Composer(), piece.files).get_draft(tenant_id=w.tenant, draft_id=piece.draft)
    assert [warning.detail for warning in detail.warnings if "diseño" in warning.detail] == [
        "Esta vez la publicación salió con un diseño más sencillo. Puedes usarla así o pedir otra "
        "versión para intentarlo de nuevo."
    ]


def test_what_claude_left_to_confirm_is_read_only_by_its_business(world, monkeypatch) -> None:  # noqa: F811
    w, other = world["a"], world["b"]
    warns = "**Por confirmar con el cliente:** el pedido dice roble, pero la foto muestra nogal."
    piece = _made(monkeypatch, w, f"{_html(GOOD)}\n\n{warns}", YES)
    variant = _finish(w, piece.draft, *piece.make().media)
    said = (
        f"{FREE_NOTE_START} {FREE_NOTE_THEIRS} el pedido dice roble, pero la foto muestra nogal. "
        f"{FREE_NOTE_ON_THE_PAGE}"
    )
    service, reader = _service(Composer(), piece.files), DraftPostReader()
    detail = service.get_draft(tenant_id=w.tenant, draft_id=piece.draft)
    assert detail.notes.count(said) == 1 and detail.warnings == ()
    assert reader.get(tenant_id=w.tenant, post_id=piece.draft).style_notes.count(said) == 1

    assert service.get_draft(tenant_id=other.tenant, draft_id=piece.draft) is None
    assert reader.get(tenant_id=other.tenant, post_id=piece.draft) is None

    # it informs: the piece is approved as any other, and once it is decided says nothing more
    _approve(service, w, piece.draft, variant)
    after = service.get_draft(tenant_id=w.tenant, draft_id=piece.draft)
    assert after.status == "approved" and said not in after.notes
    assert said not in reader.get(tenant_id=w.tenant, post_id=piece.draft).style_notes
    assert replace(detail, published=True).notes == ()


def test_the_wait_is_announced_only_with_the_switch(world) -> None:  # noqa: F811
    a, b = world["a"], world["b"]
    for w, expected in ((a, True), (b, False)):
        draft = _draft(w)
        detail = _service(Composer(), None).get_draft(tenant_id=w.tenant, draft_id=draft)
        assert detail.long_design is expected


def test_the_style_the_example_comes_from_is_the_brand_s_own(world) -> None:  # noqa: F811
    a, b = world["a"], world["b"]
    assert CONTEXT.style_in_use(a.tenant, a.brand) is None
    version = _version(a)
    _use(a, version)
    assert CONTEXT.style_in_use(a.tenant, a.brand).version_id == version
    assert CONTEXT.style_in_use(b.tenant, b.brand) is None
    with tenant_session(a.tenant) as session:
        assert session.scalar(select(orm.PieceLayer.id)) is None


def test_a_version_that_is_only_looked_at_asks_nothing(world, monkeypatch) -> None:  # noqa: F811
    """And what the older one left out is not told of a piece that is already published, when the
    one in use has nothing more to say than Claude's note."""
    w = world["a"]
    warned = f"{_html(GOOD)}\n\n**Por confirmar con el cliente:** la foto muestra nogal."
    piece = _made(monkeypatch, w, warned, YES, warned, YES)
    [first] = piece.make().media
    left = [{"text": "Lavable a mano", "fits": True}]
    _finish(w, piece.draft, replace(first, params={**first.params, LEFT_OUT_PARAM: left}))
    service = _service(Composer(), piece.files)

    def read(version: Any = None) -> Any:
        which = {"tenant_id": w.tenant, "draft_id": piece.draft}
        if version is None:
            return service.get_draft(**which)
        return service.preview_version(**which, version_id=version)

    def asks(detail: Any) -> int:
        return sum(note.startswith(FREE_NOTE_START) for note in detail.notes)

    older = read().active_version_id
    assert asks(read()) == 1 and len(read().notes) == 2
    _asked_again(w, piece.draft)
    _finish(w, piece.draft, *piece.make(revision=2).media)
    latest = read().active_version_id
    assert latest != older and asks(read()) == asks(read(latest)) == len(read().notes) == 1
    looked = read(older)
    assert looked.is_version_preview and asks(looked) == 0 and len(looked.notes) == 1

    with tenant_session(w.tenant) as session:
        chosen = session.scalar(
            select(orm.CopyVariant.id).where(orm.CopyVariant.version_id == latest)
        )
    _approve(service, w, piece.draft, chosen)
    assert read().notes == () and len(read(older).notes) == 1
    _event(w, piece.draft, datetime.now(UTC), "published")
    assert read().notes == read(older).notes == ()
