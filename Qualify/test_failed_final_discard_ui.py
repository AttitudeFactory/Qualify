"""m-25406906: «Descartar» on an approved card whose video final failed."""

from __future__ import annotations

import re
from types import SimpleNamespace
from uuid import UUID

import pytest

from . import content_generator, creative_pages, creative_vm, gallery_state, planner_provider
from .discard_dialog import DISCARD_PARTS_SECONDS_TEXT, rejected_text, seconds_notice
from .gallery_state import GalleryState
from .test_campaigns_ui import _PostVar
from .test_gallery import _post

POST_ID = "d0000000-0000-4000-8000-000000000003"
TENANT_ID = UUID("a0000000-0000-4000-8000-000000000001")


def test_the_card_offers_discard_on_the_server_verdict() -> None:
    assert "can_discard_failed" in str(creative_pages._gallery_card(_PostVar))
    assert not _post("a").can_discard_failed
    assert _post("a", can_discard_failed=True).can_discard_failed


def test_only_approved_posts_are_asked_about_and_a_failed_read_offers_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    posts = [
        SimpleNamespace(post_id=UUID(int=n), lifecycle_status=status)
        for n, status in enumerate(("approved", "generated", "published"), 1)
    ]
    asked: list[list[UUID]] = []

    def read(*, tenant_id: UUID, draft_ids: list[UUID]) -> frozenset[UUID]:
        asked.append(list(draft_ids))
        return frozenset(draft_ids)

    monkeypatch.setattr(planner_provider, "failed_final_discardable", read)
    assert planner_provider._failed_discardable(TENANT_ID, posts) == {UUID(int=1)}
    assert asked == [[UUID(int=1)]]

    def broken(**_kw: object) -> frozenset[UUID]:
        raise RuntimeError("down")

    monkeypatch.setattr(planner_provider, "failed_final_discardable", broken)
    assert planner_provider._failed_discardable(TENANT_ID, posts) == frozenset()


def test_only_the_failed_final_discard_has_its_own_dialog() -> None:
    dialog = re.sub(  # the render writes accents and «» as \uXXXX
        r"\\u([0-9a-f]{4})",
        lambda m: chr(int(m[1], 16)),
        str(creative_pages._gallery_reject_dialog()),
    )
    failed = (
        "se descarta y no se podrá publicar. Si en el video aún ves «Intentar de nuevo», puedes "
        "usarlo gratis en vez de descartarla."
    )
    assert creative_pages.DISCARD_FAILED_FINAL_TEXT == failed
    # the condition picks the new text first; the other two dialogs are its «else», unchanged
    condition = dialog.index("reject_post_failed_final")
    own = dialog.index("reject_post_own")
    assert condition < dialog.index(failed) < own
    assert own < dialog.index(creative_pages.DISCARD_OWN_TEXT)
    assert own < dialog.index("se descarta y no se genera nada nuevo. No se podrá aprobar")


def test_another_version_says_the_one_you_have_is_kept_unless_its_files_are_gone() -> None:
    dialog = re.sub(
        r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), str(creative_pages._reject_dialog())
    )
    short = "Haremos otra versión con lo mismo que pediste."
    kept = f"{short} La actual queda guardada para que puedas volver a ella."
    assert dialog.index("media_purged") < dialog.index(f'"{short}"') < dialog.index(kept)


def test_the_wait_of_a_free_design_says_and_moves_like_three_minutes() -> None:
    wait = re.sub(
        r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), str(content_generator._waiting())
    )
    assert creative_vm.LONG_DESIGN_TITLE == "Estamos diseñando tu publicación…"
    assert creative_vm.LONG_DESIGN_TEXT == (
        "Tarda unos 3 minutos. Puedes salir de esta pantalla: cuando esté lista, la verás en "
        "«Por aprobar»."
    )
    assert creative_vm.LONG_DESIGN_TEXT in wait
    assert re.search(r"gen_long_design\w* *\? *180 *: *60", wait)


async def _confirm(
    monkeypatch: pytest.MonkeyPatch, *, failed_final: bool, error: str = ""
) -> tuple[list[str], list[str]]:
    calls: list[str] = []

    async def tenant(_self: object) -> UUID:
        return TENANT_ID

    def new_path(**_kw: object) -> tuple[int, int]:
        calls.append("failed_final")
        if error == "changed":
            raise gallery_state.FailedFinalNotDiscardable(POST_ID)
        if error:
            raise RuntimeError(error)
        return 15, 0

    def reject(*_a: object, **_kw: object) -> None:
        calls.append("reject")
        if error:
            raise RuntimeError(error)

    monkeypatch.setattr(GalleryState, "_tenant", tenant)
    monkeypatch.setattr(gallery_state, "acting_user_id", lambda tenant_id: tenant_id)
    monkeypatch.setattr(gallery_state, "discard_failed_final", new_path)
    monkeypatch.setattr(gallery_state, "reject_draft", reject)

    class _State(SimpleNamespace):
        async def __aenter__(self) -> _State:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            return None

    state = _State(
        posts=[_post(POST_ID, can_discard_failed=failed_final)],
        busy_post_id="",
        reject_post_id="",
        reject_post_title="",
        reject_post_own=False,
        reject_post_failed_final=False,
    )
    state._tenant = lambda: tenant(state)
    GalleryState.ask_reject_post.fn(state, POST_ID, "Promo")
    events = [str(e) async for e in GalleryState.confirm_reject_post.fn(state)]
    return calls, events


@pytest.mark.parametrize(("failed_final", "path"), [(True, "failed_final"), (False, "reject")])
async def test_confirming_takes_the_path_of_the_card(
    monkeypatch: pytest.MonkeyPatch, failed_final: bool, path: str
) -> None:
    calls, events = await _confirm(monkeypatch, failed_final=failed_final)
    assert calls == [path]
    said = "Publicación descartada."
    if failed_final:  # the seconds the discard answered with
        said += " Te devolvimos 15 segundos."
    assert any(said in e for e in events)


async def test_a_refusal_says_it_changed_and_reads_the_gallery_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls, events = await _confirm(monkeypatch, failed_final=True, error="changed")
    assert calls == ["failed_final"]
    assert len(events) == 2 and "reload" in events[1]
    assert "Esta publicación cambió y no se descartó. Mira cómo está ahora." in events[0]
    assert not any("descartada" in e for e in events)


@pytest.mark.parametrize("failed_final", [True, False])
async def test_any_other_error_keeps_the_usual_message(
    monkeypatch: pytest.MonkeyPatch, failed_final: bool
) -> None:
    _calls, events = await _confirm(monkeypatch, failed_final=failed_final, error="down")
    assert len(events) == 1
    assert "No se pudo completar. Abre la publicación y vuelve a intentarlo." in events[0]


def test_the_gallery_dialog_buttons_are_a_thumb_high() -> None:
    dialog = str(creative_pages._gallery_reject_dialog())
    assert dialog.count('["minHeight"] : "var(--q-tap)"') == 2


def test_both_dialogs_add_the_seconds_only_for_a_video_made_of_parts() -> None:
    from .creative_pages import _gallery_reject_dialog
    from .final_review_panel import final_review_panel

    for component, flag in (
        (_gallery_reject_dialog(), "reject_post_gives_back"),
        (final_review_panel(), "discard_gives_back"),
    ):
        drawn = str(component.render())
        assert DISCARD_PARTS_SECONDS_TEXT[:35] in drawn  # before the first accent
        assert flag in drawn


@pytest.mark.parametrize(
    ("seconds", "said", "stays"),
    [
        (0, "Publicación rechazada: no saldrá.", {}),
        (1, "Publicación rechazada: no saldrá. Te devolvimos 1 segundo.", {"duration": 8000}),
        (12, "Publicación rechazada: no saldrá. Te devolvimos 12 segundos.", {"duration": 8000}),
    ],
)
def test_rejecting_from_the_week_says_the_seconds_that_came_back(
    seconds: int, said: str, stays: dict[str, int]
) -> None:
    assert (rejected_text(seconds), seconds_notice(seconds)) == (said, stays)
