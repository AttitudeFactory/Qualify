"""The draft of a WhatsApp menu (`docs/whatsapp-menu-autoguardado.md`, migration 0221): one
behaviour, run against the in-memory repository and the Postgres one. What only a database
has (RLS, grants, races, the migration) is in `test_whatsapp_menu_drafts_db.py`.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest

from qualify_api.whatsapp.menus import (
    MAX_MENU_DRAFT_BYTES,
    MAX_MENU_DRAFT_DEPTH,
    InvalidMenuDraft,
    MemoryMenuRepository,
    MenuDraftConflict,
    MenuDraftRecord,
    MenuNotFound,
    MenuVersionConflict,
    MenuVersionNotFound,
)
from qualify_api.whatsapp.menus.edit import AiSource

from .menu_draft_editor import HALF, SECRET, Editor, menu_body, postgres_editor

AI = AiSource("modelo-de-prueba", "menu-edit-v0")


def _memory_editor() -> Editor:
    repo = MemoryMenuRepository()
    menu = repo.create_menu(tenant_id=uuid4(), phone_number_row_id=uuid4(), name="Principal")
    return Editor(repo, menu, uuid4())


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.db)])
def ed(request: pytest.FixtureRequest) -> Editor:
    return _memory_editor() if request.param == "memory" else postgres_editor()


def test_half_a_menu_is_stored_as_typed(ed: Editor) -> None:
    assert ed.draft() == MenuDraftRecord(ed.menu.id)  # revision 0, nothing pending
    v1 = ed.version("Hola", 0)
    saved = ed.save(HALF, 0, form_version=3, base_version=1, from_version_id=v1.id, ai=AI)
    assert saved == ed.draft()
    assert (saved.form, saved.revision, saved.form_version) == (HALF, 1, 3)
    assert (saved.base_version, saved.from_version_id, saved.ai) == (1, v1.id, AI)
    assert saved.updated_by_user_id == ed.user_id and saved.updated_at is not None
    assert ed.save({"start": "hi"}, 1, base_version=1).revision == 2
    assert ed.draft().form == {"start": "hi"} and ed.draft().ai is None
    assert ed.versions() == 1


def test_the_second_save_over_one_revision_conflicts_and_writes_nothing(ed: Editor) -> None:
    ed.save({"a": 1}, 0)
    for stale in (0, 2):
        with pytest.raises(MenuDraftConflict) as exc_info:
            ed.save({"a": 2}, stale)
        assert exc_info.value.current == ed.draft()
        assert exc_info.value.latest_version == 0
    assert (ed.draft().form, ed.draft().revision) == ({"a": 1}, 1)


def test_saving_again_what_is_stored_writes_nothing(ed: Editor) -> None:
    first = ed.save(HALF, 0, ai=AI)
    assert ed.save(HALF, 0, ai=AI) == first  # the answer was lost: same revision sent
    assert ed.save(HALF, 1, ai=AI, user_id=None) == first
    # Same form, another origin: that is a change.
    assert ed.save(HALF, 1).revision == 2
    with pytest.raises(MenuDraftConflict):
        ed.save(HALF, 0, ai=AI)


@pytest.mark.parametrize(
    ("before", "after"), [(1, True), (0, False), (1, 1.0), (True, 1.0)], ids=str
)
def test_values_python_calls_equal_are_still_a_change(ed: Editor, before: Any, after: Any) -> None:
    ed.save({"a": [before]}, 0)
    saved = ed.save({"a": [after]}, 1)
    assert saved.revision == 2 and saved.form is not None
    assert type(saved.form["a"][0]) is type(after)


def test_a_retry_is_recognised_however_the_database_writes_it(ed: Editor) -> None:
    form = {
        "bb": 1,
        "a": [1.0, 1.50, -0.0, 1e22, 1.5e300, 1e-7, 10**30, "ñ"],
        "á": {"z": 1, "b": 2},
    }
    first = ed.save(form, 0)
    assert ed.save(form, 0) == first == ed.draft()
    assert ed.save(dict(reversed(form.items())), 1) == first
    # What was read, sent back as it is.
    assert first.form is not None and ed.save(first.form, 1) == first


def test_a_draft_behind_the_newest_version_conflicts_until_the_editor_catches_up(
    ed: Editor,
) -> None:
    ed.save(HALF, 0)
    ed.version("Hola", 0)  # without `draft_revision`: the draft stays as it is
    assert ed.draft().form == HALF
    with pytest.raises(MenuDraftConflict) as exc_info:
        ed.save({"a": 1}, 1)
    assert exc_info.value.latest_version == 1
    # «Quedarme con lo mío»: the very same form, now over the version that was seen.
    kept = ed.save(HALF, 1, base_version=1)
    assert (kept.revision, kept.base_version) == (2, 1)


def test_an_emptied_draft_never_starts_its_count_over(ed: Editor) -> None:
    assert ed.clear(0) == MenuDraftRecord(ed.menu.id)  # there was none
    ed.save(HALF, 0, ai=AI)
    with pytest.raises(MenuDraftConflict):
        ed.clear(0)
    empty = ed.clear(1)
    assert (empty.form, empty.revision, empty.ai, empty.from_version_id) == (None, 2, None, None)
    assert empty == ed.draft()
    assert ed.clear(1) == empty  # retried after a lost answer
    with pytest.raises(MenuDraftConflict):  # an old tab never revives it
        ed.save(HALF, 1)
    assert ed.save(HALF, 2).revision == 3


def test_a_version_empties_the_draft_it_came_from(ed: Editor) -> None:
    ed.save(HALF, 0)
    v1 = ed.version("Hola", 0, draft_revision=1, ai=AI)
    assert (v1.version, v1.ai) == (1, AI)
    assert (ed.draft().form, ed.draft().revision) == (None, 2)
    # The answer was lost: the retry is recognised before looking at the draft.
    assert ed.version("Hola", 0, draft_revision=1).id == v1.id
    # A draft written since stays, even on that retry.
    ed.save({"a": 1}, 2, base_version=1)
    assert ed.version("Hola", 0, draft_revision=1).id == v1.id
    assert ed.draft().form == {"a": 1}


def test_a_retry_empties_the_draft_if_it_is_still_there(ed: Editor) -> None:
    ed.save(HALF, 0)
    v1 = ed.version("Hola", 0)  # the same menu, saved by another tab
    assert ed.version("Hola", 0, draft_revision=1).id == v1.id
    assert ed.draft().form is None and ed.versions() == 1


def test_a_version_over_a_newer_draft_writes_nothing(ed: Editor) -> None:
    ed.save({"a": 1}, 0)
    ed.save({"a": 2}, 1)
    with pytest.raises(MenuDraftConflict) as exc_info:
        ed.version("Hola", 0, draft_revision=1)
    assert exc_info.value.current.form == {"a": 2}
    assert ed.versions() == 0 and ed.draft().revision == 2
    # An unseen version is said first, as before.
    ed.version("Hola", 0)
    with pytest.raises(MenuVersionConflict):
        ed.version("Chao", 0, draft_revision=1)
    assert ed.draft().form == {"a": 2}


def test_a_version_saved_before_the_first_draft(ed: Editor) -> None:
    assert ed.version("Hola", 0, draft_revision=0).version == 1
    assert ed.draft().revision == 0
    with pytest.raises(MenuDraftConflict):  # the automatic save that was on its way
        ed.save(HALF, 0)


def test_an_archived_menu_keeps_no_draft(ed: Editor) -> None:
    ed.save(HALF, 0)
    ed.repo.archive_menu(**ed.here)
    calls: list[Callable[[], object]] = [
        ed.draft,
        lambda: ed.save(HALF, 1),
        lambda: ed.clear(1),
    ]
    for call in calls:
        with pytest.raises(MenuNotFound):
            call()


def test_another_business_finds_no_menu(ed: Editor) -> None:
    ed.save(HALF, 0)
    other = {"tenant_id": uuid4(), "menu_id": ed.menu.id}
    with pytest.raises(MenuNotFound):
        ed.repo.get_draft(**other)
    with pytest.raises(MenuNotFound):
        ed.repo.clear_draft(**other, expected_revision=1)
    with pytest.raises(MenuNotFound):
        ed.repo.save_draft(
            **other,
            form={},
            form_version=1,
            base_version=0,
            from_version_id=None,
            expected_revision=1,
        )
    assert ed.draft().form == HALF


def test_it_only_starts_from_a_version_of_its_own_menu(ed: Editor) -> None:
    other = ed.repo.create_menu(
        tenant_id=ed.menu.tenant_id,
        phone_number_row_id=ed.menu.phone_number_row_id,
        name="Navidad",
    )
    foreign = ed.repo.save_version(
        tenant_id=ed.menu.tenant_id,
        menu_id=other.id,
        definition=menu_body("Hola"),
        expected_latest=0,
    )
    for version_id in (foreign.id, uuid4()):
        with pytest.raises(MenuVersionNotFound):
            ed.save(HALF, 0, from_version_id=version_id)
    assert ed.draft().revision == 0


def _nested(levels: int) -> dict[str, Any]:
    form: dict[str, Any] = {}
    for _ in range(levels):
        form = {"a": form}
    return form


@pytest.mark.parametrize(
    "bad",
    [
        [SECRET],
        {SECRET: "\x00"},
        {SECRET: "\ud800"},
        {SECRET: float("nan")},
        {SECRET: "x" * MAX_MENU_DRAFT_BYTES},
        {SECRET: _nested(MAX_MENU_DRAFT_DEPTH)},
        _nested(50_000),
        {SECRET: {1, 2}},
    ],
    ids=["list", "nul", "surrogate", "nan", "size", "deep", "very-deep", "not-json"],
)
def test_what_cannot_be_stored_is_refused_without_quoting_it(ed: Editor, bad: Any) -> None:
    with pytest.raises(InvalidMenuDraft) as exc_info:
        ed.save(bad, 0)
    assert SECRET not in "".join(traceback.format_exception(exc_info.value))
    assert ed.draft().revision == 0


@pytest.mark.parametrize("wrong", [{"form_version": 0}, {"base_version": -1}])
def test_numbers_out_of_range_are_refused(ed: Editor, wrong: dict[str, int]) -> None:
    with pytest.raises(InvalidMenuDraft):
        ed.save(HALF, 0, **wrong)


def test_a_version_that_does_not_exist_yet_was_not_seen(ed: Editor) -> None:
    for latest in (0, 1):
        with pytest.raises(InvalidMenuDraft):
            ed.save(HALF, 0, base_version=latest + 1)
        assert ed.draft().revision == 0
        ed.version(f"Hola {latest}", latest)
    assert ed.save(HALF, 0, base_version=2).revision == 1


@pytest.mark.parametrize("ai", [("", "v1"), ("m", ""), (" ", "v1"), ("m", "\n"), ("", "")])
def test_half_an_ai_origin_is_refused(ed: Editor, ai: tuple[str, str]) -> None:
    with pytest.raises(InvalidMenuDraft):
        ed.save(HALF, 0, ai=AiSource(*ai))
    assert ed.draft().revision == 0


def test_the_limits_themselves_fit(ed: Editor) -> None:
    wrapper = len('{"a": ""}')
    biggest = {"a": "ñ" * ((MAX_MENU_DRAFT_BYTES - wrapper) // 2)}
    assert ed.save(biggest, 0).form == biggest
    deepest = _nested(MAX_MENU_DRAFT_DEPTH - 1)
    assert ed.save(deepest, 1).form == deepest


def test_neither_the_record_nor_the_conflict_shows_the_form(ed: Editor) -> None:
    saved = ed.save({"body": SECRET}, 0)
    with pytest.raises(MenuDraftConflict) as exc_info:
        ed.save({"body": "otro"}, 0)
    assert SECRET not in repr(saved)
    assert SECRET not in f"{exc_info.value!r} {exc_info.value} {exc_info.value.current}"


def test_what_is_returned_is_a_copy(ed: Editor) -> None:
    form = {"nodes": [{"id": "hi"}]}
    saved = ed.save(form, 0)
    form["nodes"].clear()
    assert saved.form is not None
    saved.form.clear()
    assert ed.draft().form == {"nodes": [{"id": "hi"}]}
