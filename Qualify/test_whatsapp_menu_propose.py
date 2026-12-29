"""m-25414545 — «Cuéntanos cómo vendes»: the steps, the one paid call, what the owner
reviews, and a save that is always a new version, never published. The proposal comes from the
real `propose_menu` over a fake Claude; no database."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.claude_tools import Attribution
from qualify_api.menu_proposals import LIMIT_TEXT, ProposalLimitReached
from qualify_api.whatsapp.menus import MenuVersionConflict
from qualify_api.whatsapp.menus.import_ai import (
    FetchedPage,
    ImportSource,
    ImportUnavailable,
    SourceUnsupported,
)
from qualify_api.whatsapp.menus.propose_ai import (
    MAX_DESCRIPTION_CHARS,
    TOOL_NAME,
    MenuProposal,
    ProposalWarning,
    propose_menu,
)
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import StarterFacts, build_starter_menu
from sqlalchemy.exc import OperationalError

from . import whatsapp_menu_propose_state as propose_module
from . import whatsapp_menu_propose_vm as vm
from . import whatsapp_menu_provider as provider
from . import whatsapp_menu_state as module
from .test_whatsapp_menu_import import _run, _Upload
from .test_whatsapp_menu_publish import V1, V2
from .test_whatsapp_menu_upgrade import _detail, _menu, _state
from .whatsapp_form_state import WhatsAppFormState
from .whatsapp_menu_provider import AddedProducts, NumberScope
from .whatsapp_menu_state import CONFLICT_ID
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_vm import (
    IMPORT_FAILED_PHASE,
    IMPORT_PAGE,
    IMPORT_PHOTO,
    TEMPLATE_TELL,
    fill_fact,
)

V3 = str(uuid4())
WORDS = "Vendo ropa de mujer. Atiendo de lunes a sábado de 9 a 6. Mando a todo Medellín."
PAGE = "<p>Cambios dentro de los 5 días.</p><p>Blusa lino 60000</p>"


def _made(*, page: bool = False, orders: bool = True) -> MenuProposal:
    def answer(role: str, quote: str, *missing: str, label: str = "") -> dict[str, Any]:
        return {"role": role, "label": label, "quotes": [quote], "missing": [*missing]}

    answers = [
        answer("hours", "Atiendo de lunes a sábado de 9 a 6."),
        answer("delivery", "Mando a todo Medellín.", "duration"),
    ]
    if orders:
        answers.append({"role": "order", "label": "", "quotes": [], "missing": []})
    products: list[dict[str, Any]] = []
    if page:
        answers.append(answer("info", "Cambios dentro de los 5 días.", label="Cambios"))
        products = [{"name": "Blusa lino", "price": 60000, "evidence": "Blusa lino 60000"}]
    form = [{"kind": "choice", "label": "Talla", "required": True, "options": ["S", "M"]}]
    plan = {"food": False, "answers": answers, "products": products, "form": form * orders}
    reply = SimpleNamespace(
        model="fake",
        stop_reason="tool_use",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
        content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=plan)],
    )
    claude = SimpleNamespace(
        create=lambda **_k: reply, count_tokens=lambda **_k: SimpleNamespace(input_tokens=1)
    )
    return propose_menu(
        WORDS,
        facts=StarterFacts("Trapos"),
        attribution=Attribution.no_business("test"),
        source=ImportSource(url="https://trapos.co") if page else None,
        client_factory=lambda _key: SimpleNamespace(messages=claude),
        fetch=lambda url: FetchedPage(url, "text/html", "utf-8", PAGE.encode()),
    )


class _Claude:
    """`propose_whole_menu`: the queued answers, in order."""

    def __init__(self, *answers: MenuProposal | Exception) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, ImportSource | None]] = []
        self.go = threading.Event()
        self.go.set()

    def __call__(self, words: str, source: ImportSource | None, **_kw: Any) -> MenuProposal:
        self.calls.append((words, source))
        assert self.go.wait(10)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> S:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(module, "business_currency", lambda _t: "COP")

    async def address(_self: object) -> str:
        return ""

    monkeypatch.setattr(S, "_profile_address", address)
    made = _state(monkeypatch)
    made.order_form_ready = False
    return made


def _claude(monkeypatch: pytest.MonkeyPatch, *answers: MenuProposal | Exception) -> _Claude:
    claude = _Claude(*answers)
    monkeypatch.setattr(propose_module, "propose_whole_menu", claude)
    return claude


def _store(
    monkeypatch: pytest.MonkeyPatch, *, newest: str = V1, fail: Exception | None = None
) -> list[dict[str, Any]]:
    saved: list[dict[str, Any]] = []

    def save(_tenant: Any, _scope: Any, _menu_id: Any, payload: dict[str, Any], **_: Any) -> Any:
        if fail:
            raise fail
        saved.append(copy.deepcopy(payload))
        return _detail(MenuDefinition.model_validate(payload), V2, V1)

    monkeypatch.setattr(module, "save_version", save)
    monkeypatch.setattr(propose_module, "menu_detail", lambda *_a: _detail(_menu(), newest))
    return saved


async def _started(claude: _Claude) -> None:
    async with asyncio.timeout(10):
        while not claude.calls:
            await asyncio.sleep(0.01)


async def _to_review(state: S, words: str = WORDS) -> None:
    state.open_proposal()
    state.set_propose_text(words)
    state.propose_next()
    assert state.propose_without_list() is S.build_proposal
    await _run(S.build_proposal, state)


async def _page_review(state: S) -> None:
    state.open_proposal()
    state.propose_next()
    state.choose_import_source(IMPORT_PAGE)
    state.set_import_url("trapos.co")
    await _run(S.submit_import_url, state)


# --- the steps ------------------------------------------------------------------------------


async def test_from_the_owners_words_to_a_saved_version_nobody_sees(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    claude, saved = _claude(monkeypatch, _made()), _store(monkeypatch)
    await _to_review(state)
    assert claude.calls == [(WORDS, None)] and state.import_phase == vm.REVIEW
    assert state.propose_number == 3 and saved == []
    by_name = {c.label: c for c in state.propose_cards}
    assert by_name["Horario"].text == "Atiendo de lunes a sábado de 9 a 6."
    assert not any(c.source for c in state.propose_cards)  # her own words
    assert "cuánto tarda" in " ".join(c.missing for c in state.propose_cards)

    await _run(S.save_proposal, state)
    assert len(saved) == 1 and state.menu.menu_id and not state.menu.is_published
    assert state.propose_saved == vm.SAVED.format(n="2") and not state.saving
    assert state.editing_version_id == V2 and not state.dirty and state.propose_text == ""
    assert state.import_phase == vm.FORM and state.propose_form_lines  # no products: skipped
    state.skip_proposal_form()
    assert state.import_phase == vm.DONE and state.gap_count > 0
    state.finish_proposal()
    assert state.import_phase == "" and state.guided_step == 2 and not state.proposing


def test_unsaved_changes_stop_it_before_the_first_step(state: S) -> None:
    state.set_answer_label("x")
    state._apply(state._form())
    assert state.dirty
    state.open_proposal()
    assert state.import_phase == vm.UNSAVED
    state.close_import()
    assert state.dirty and state.import_phase == ""


async def test_saving_them_goes_on_to_the_first_step(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    saved = _store(monkeypatch)
    state._apply(state._form())
    state.open_proposal()
    await _run(S.save_then_propose, state)
    assert len(saved) == 1 and state.import_phase == vm.TELL and not state.propose_new
    state._apply(state._form())
    state.open_proposal()
    _store(monkeypatch, fail=OperationalError("x", {}, Exception()))
    await _run(S.save_then_propose, state)
    assert state.import_phase == vm.UNSAVED and state.propose_error == vm.SAVE_FAILED


def test_nothing_to_go_on_returns_to_the_first_step(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    claude = _claude(monkeypatch)
    state.open_proposal()
    state.set_propose_text("   ")
    state.propose_next()
    state.propose_without_list()
    assert (state.import_phase, state.propose_error) == (vm.TELL, vm.TELL_EMPTY)
    assert claude.calls == []
    state.propose_next()  # «toca Siguiente»: the list alone is enough
    assert state.import_phase == vm.LIST and state.propose_error == ""


def test_a_tap_outside_closes_nothing_and_cancel_keeps_the_words(state: S) -> None:
    state.open_proposal()
    for phase in (vm.TELL, vm.LIST, IMPORT_PHOTO, vm.BUILDING, vm.REVIEW, vm.FORM, vm.DONE):
        state.import_phase = phase
        state.set_import_open(False)
        assert state.import_phase == phase
    state.set_propose_text("a" * 4_000)
    assert state.propose_letters == "3.000 de 3.000 letras"
    state.close_import()
    assert state.import_phase == "" and len(state.propose_text) == MAX_DESCRIPTION_CHARS
    state._reset_number_scoped()
    assert state.propose_text == ""


async def test_a_new_menu_is_the_starter_and_then_the_owners_words(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    born: list[str] = []

    def create(_t: Any, _s: Any, _name: str, template: str, **_kw: Any) -> Any:
        born.append(template)
        return _detail(build_starter_menu(StarterFacts("Trapos")), V3)

    monkeypatch.setattr(module, "create_menu", create)
    monkeypatch.setattr(module, "user_id_for", lambda *_a: None)
    monkeypatch.setattr(module, "starter_facts", lambda *_a, **_k: StarterFacts("Trapos"))
    state.set_new_open(True)
    assert state.new_template == module.TEMPLATE_FAST_FOOD  # nothing new is preselected
    state.set_new_name("Otro")
    state.set_new_template(TEMPLATE_TELL)
    await _run(S.create_new_menu, state)
    assert born == [module.TEMPLATE_FAST_FOOD]
    assert state.import_phase == vm.TELL and state.propose_new
    state.close_import()
    assert state.has_menu and state.editing_version_id == V3


# --- the paid call --------------------------------------------------------------------------


async def test_a_double_tap_pays_once_and_a_cancelled_answer_is_dropped(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    claude = _claude(monkeypatch, _made(), _made())
    claude.go.clear()
    state.open_proposal()
    state.set_propose_text(WORDS)
    state.propose_next()
    state.propose_without_list()
    first = asyncio.create_task(_run(S.build_proposal, state))
    await _started(claude)
    await _run(S.build_proposal, state)
    assert len(claude.calls) == 1 and state.import_phase == vm.BUILDING
    state.cancel_proposal_build()
    assert state.import_phase == vm.LIST and state.suggest_busy  # one call at a time
    await _run(S.build_proposal, state)
    assert len(claude.calls) == 1
    claude.go.set()
    await first
    assert state.import_phase == vm.LIST and not state.suggest_busy and not state.propose_cards


async def test_going_back_before_it_starts_pays_nothing(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    claude = _claude(monkeypatch)
    state.open_proposal()
    state.set_propose_text(WORDS)
    state.propose_next()
    state.choose_import_source(IMPORT_PHOTO)
    assert await state.handle_import_upload([_Upload(b"\xff\xd8\xff-photo")]) is not None
    staged = Path(state._import_staged)
    assert staged.exists()
    state.import_back()  # «Atrás», with `build_proposal` on its way
    assert not staged.exists() and not state._propose_source
    await _run(S.build_proposal, state)
    state.propose_without_list()
    state.propose_back()
    await _run(S.build_proposal, state)
    assert claude.calls == [] and state.import_phase == vm.TELL and not state.suggest_busy


@pytest.mark.parametrize("way", ["cancel", "back", "close", "abandoned"])
async def test_the_photo_is_deleted_when_no_retry_needs_it(
    monkeypatch: pytest.MonkeyPatch, state: S, way: str
) -> None:
    claude = _claude(monkeypatch, ImportUnavailable("x"))
    if way == "abandoned":
        monkeypatch.setattr(module, "STAGED_TTL_S", 0.2)
    state.open_proposal()
    state.propose_next()
    state.choose_import_source(IMPORT_PHOTO)
    await state.handle_import_upload([_Upload(b"\xff\xd8\xff-photo")])
    staged = Path(state._import_staged)
    if way == "cancel":
        claude.go.clear()
    task = asyncio.create_task(_run(S.build_proposal, state))
    if way == "cancel":
        await _started(claude)
        state.cancel_proposal_build()
        assert not staged.exists()
        claude.go.set()
    await task
    if way == "cancel":
        assert state.import_phase == vm.LIST
        return
    assert state.propose_failure == vm.FAILED_AI
    if way == "abandoned":
        await asyncio.sleep(0.4)
    else:
        assert staged.exists()  # «Intentar otra vez»
        state.propose_back() if way == "back" else state.close_import()
    assert not staged.exists()


async def test_a_page_that_cannot_be_read_can_be_a_photo(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, SourceUnsupported("No se lee."))
    await _page_review(state)
    assert state.import_phase == IMPORT_FAILED_PHASE
    assert state.choose_import_source(IMPORT_PHOTO) is not None  # the focus
    assert (state.import_phase, state.import_error) == (IMPORT_PHOTO, "")
    assert state.import_back() is not None and state.import_phase == vm.LIST


@pytest.mark.parametrize("move", ["menu", "number", "tenant"])
async def test_an_answer_that_arrives_somewhere_else_is_dropped(
    monkeypatch: pytest.MonkeyPatch, state: S, move: str
) -> None:
    claude = _claude(monkeypatch, _made())
    claude.go.clear()
    task = asyncio.create_task(_to_review(state))
    await _started(claude)
    if move == "menu":
        state._show_detail(_detail(_menu(), V3), load_form=True)
    elif move == "number":
        state._reset_number_scoped()
    else:

        async def other(_self: object) -> tuple[str, Any, str]:
            tenant = uuid4()
            return str(tenant), tenant, "otra@example.com"

        monkeypatch.setattr(S, "_session", other)
    claude.go.set()
    await task
    assert state.import_phase == "" and not state.propose_cards and not state._proposal


async def test_the_same_words_are_not_paid_twice(monkeypatch: pytest.MonkeyPatch, state: S) -> None:
    claude = _claude(monkeypatch, _made(), _made())
    await _to_review(state)
    state.propose_back()
    state.propose_without_list()
    await _run(S.build_proposal, state)
    assert state.import_phase == vm.REVIEW and len(claude.calls) == 1
    state.propose_back()
    state.propose_back()
    state.set_propose_text(WORDS + " Abrimos hoy.")
    state.propose_next()
    state.propose_without_list()
    await _run(S.build_proposal, state)
    assert len(claude.calls) == 2


async def test_each_failure_says_what_to_do_next(monkeypatch: pytest.MonkeyPatch, state: S) -> None:
    claude = _claude(
        monkeypatch,
        SourceUnsupported("No se lee."),
        ImportUnavailable("x"),
        _made(),
        ProposalLimitReached(),
    )
    await _page_review(state)
    assert (state.import_phase, state.propose_failure) == (IMPORT_FAILED_PHASE, "")
    assert state.import_error == "No se lee."
    state.import_back()
    assert state.import_phase == IMPORT_PAGE
    state.import_back()
    assert state.import_phase == vm.LIST

    state.propose_back()
    state.set_propose_text(WORDS)
    state.propose_next()
    state.choose_import_source(IMPORT_PHOTO)
    assert await state.handle_import_upload([_Upload(b"\xff\xd8\xff-photo")]) is not None
    await _run(S.build_proposal, state)
    assert (state.propose_failure, state.import_error) == (vm.FAILED_AI, vm.BUILD_FAILED)
    await _run(S.build_proposal, state)  # «Intentar otra vez»: the same photo
    assert state.import_phase == vm.REVIEW and state._import_staged == ""
    assert claude.calls[1] == claude.calls[2]
    assert claude.calls[2][1] == ImportSource(filename="menu.jpg", data=b"\xff\xd8\xff-photo")

    state.propose_back()
    state.propose_without_list()
    await _run(S.build_proposal, state)
    await _run(S.build_proposal, state)  # nothing to retry: not asked again
    assert (state.propose_failure, state.import_error) == (vm.FAILED_LIMIT, LIMIT_TEXT)


# --- the review and the save ----------------------------------------------------------------


async def test_what_came_from_the_page_is_marked_until_the_owner_checks_it(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made(page=True))
    _store(monkeypatch)
    await _page_review(state)
    by_name = {c.label: c for c in state.propose_cards}
    assert by_name["Cambios"].source == "De tu página" and by_name["Cambios"].warnings
    assert not state.propose_cards[0].source
    await _run(S.save_proposal, state)

    marked = [a for a in [*state.answers.buttons, *state.answers.rows] if a.review_note]
    assert [a.label for a in marked] == ["Cambios"]
    state.open_answer_panel(marked[0].index)
    state.close_answer_panel()  # looked, not confirmed
    assert state.review_answers
    state.open_answer_panel(marked[0].index)
    state.finish_answer()
    assert not state.review_answers and state.answer_open == -1
    assert not any(a.review_note for a in [*state.answers.buttons, *state.answers.rows])


async def test_products_come_unticked_and_are_added_only_when_ticked(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made(page=True))
    _store(monkeypatch)
    added: list[str] = []

    def add(_t: Any, _b: Any, products: list[Any], _u: Any, **_kw: Any) -> AddedProducts:
        added.extend(p.name for p in products)
        return AddedProducts(tuple(added), (), ())

    monkeypatch.setattr(module, "add_catalog_products", add)
    monkeypatch.setattr(module, "user_id_for", lambda *_a: None)
    monkeypatch.setattr(module, "preview_catalog", lambda *_a: [])
    monkeypatch.setattr(module, "_notice_show_for", lambda *_a: False)
    monkeypatch.setattr(module, "_payment_options", lambda *_a: None)
    state._scope = {**state._scope, "brand_id": str(uuid4())}
    await _page_review(state)
    await _run(S.save_proposal, state)
    assert state.import_phase == vm.PRODUCTS
    products = state.import_review.new_products
    assert [p.name for p in products] == ["Blusa lino"] and state.import_review.checked_count == 0
    await _run(S.add_import_products, state)
    assert added == []
    state.toggle_import_product(products[0].index, True)
    await _run(S.add_import_products, state)
    assert added == ["Blusa lino"] and state.import_review.added_lines
    state.leave_proposal_products()
    assert state.import_phase == vm.FORM


async def test_a_failed_save_keeps_the_proposal(monkeypatch: pytest.MonkeyPatch, state: S) -> None:
    _claude(monkeypatch, _made())
    _store(monkeypatch, fail=OperationalError("x", {}, Exception()))
    await _to_review(state)
    await _run(S.save_proposal, state)
    assert (state.import_phase, state.propose_error) == (vm.REVIEW, vm.SAVE_FAILED)
    assert state.propose_cards and not state.saving and state.banner == ""
    saved = _store(monkeypatch)
    await _run(S.save_proposal, state)
    assert len(saved) == 1 and state.import_phase == vm.FORM


async def test_a_menu_changed_elsewhere_opens_and_the_proposal_stays(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made(page=True))
    saved = _store(monkeypatch, newest=V3)
    await _page_review(state)
    cards = list(state.propose_cards)
    await _run(S.save_proposal, state)
    assert saved == [] and state.editing_version_id == V3
    assert (state.import_phase, state.propose_error) == (vm.REVIEW, vm.CHANGED_ELSEWHERE)
    assert state.propose_cards == cards
    await _run(S.save_proposal, state)
    assert len(saved) == 1 and state.import_phase == vm.PRODUCTS


async def test_a_save_between_the_read_and_the_write_keeps_the_proposal(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made(page=True))
    _store(monkeypatch, fail=MenuVersionConflict(3))
    reads = iter([_detail(_menu(), V1), _detail(_menu(), V3, V1)])
    monkeypatch.setattr(propose_module, "menu_detail", lambda *_a: next(reads))
    await _page_review(state)
    await _run(S.save_proposal, state)
    assert not state.saving and state.editing_version_id == V3 and state.conflict_latest == 0
    assert (state.import_phase, state.propose_error) == (vm.REVIEW, vm.CHANGED_ELSEWHERE)


async def test_a_save_that_landed_is_not_repeated(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made())
    saved = _store(monkeypatch)
    await _to_review(state)
    stored = MenuDefinition.model_validate(state._proposal["payload"])
    monkeypatch.setattr(propose_module, "menu_detail", lambda *_a: _detail(stored, V2, V1))
    await _run(S.save_proposal, state)
    assert saved == [] and state.editing_version_id == V2 and state.import_phase == vm.FORM
    assert state.seen_version == 2


async def test_a_version_that_lands_after_the_proposal_does_not_count_as_seen(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made())
    _store(monkeypatch)
    await _to_review(state)
    write = module.save_version

    def then_somebody_else(*args: Any, **kw: Any) -> Any:
        ours = write(*args, **kw)
        read = _detail(ours.latest, V3, V2, V1)
        return dataclasses.replace(read, saved_id=V2, saved_version=2)

    monkeypatch.setattr(module, "save_version", then_somebody_else)
    await _run(S.save_proposal, state)
    assert state.editing_version_id == V2 and state.seen_version == 2


def test_no_other_version_is_put_together_while_the_choice_is_pending(state: S) -> None:
    state.conflict_latest = 2
    assert CONFLICT_ID in str(state.open_proposal())
    assert state.import_phase == ""


async def test_the_questions_wait_for_the_forms_editor_of_this_number(
    monkeypatch: pytest.MonkeyPatch, state: S
) -> None:
    _claude(monkeypatch, _made())
    _store(monkeypatch)
    await _to_review(state)
    await _run(S.save_proposal, state)
    form = state._proposal["form"]
    assert await S.review_proposal_form.fn(state) is WhatsAppFormState.open_editor
    assert state.import_phase == "" and state.banner == vm.SAVED.format(n="2")
    tenant, _id, _email = await state._session()
    owner = (tenant, await state._connection_id())
    assert not state._has_form_proposal((tenant, "otro"))
    assert state._take_form_proposal(owner) == form
    assert state._take_form_proposal(owner) is None  # once


def test_what_is_about_the_form_is_said_with_the_form(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    made = _made()
    view = vm.review(
        made.definition,
        gaps=(),
        warnings=[ProposalWarning(None, "del menú"), ProposalWarning(None, "Talla", form=True)],
        source_steps=(),
        kind="",
    )
    assert (view.notes, view.form_notes) == (["del menú"], ["Talla"])


# --- around it ------------------------------------------------------------------------------


def test_the_provider_gives_the_brands_facts_and_the_daily_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(provider, "propose_menu_today", lambda *a, **k: seen.append((a, k)))
    scope = NumberScope(uuid4(), uuid4(), "Trapos", "Trapos SAS")
    facts = StarterFacts("Trapos", city="Medellín")
    monkeypatch.setattr(provider, "starter_facts", lambda *_a, **_k: facts)
    tenant = uuid4()
    provider.propose_whole_menu(WORDS, None, tenant_id=tenant, scope=scope)

    def broken(*_a: Any, **_k: Any) -> StarterFacts:
        raise OperationalError("x", {}, Exception())

    monkeypatch.setattr(provider, "starter_facts", broken)
    provider.propose_whole_menu(WORDS, None, tenant_id=tenant, scope=scope, address="Calle 1")
    assert [k["facts"] for _a, k in seen] == [facts, StarterFacts(scope.business_name, "Calle 1")]
    assert all(k["tenant_id"] == tenant and k["brand_id"] == scope.brand_id for _a, k in seen)


def test_how_long_a_delivery_takes_fills_the_proposals_gap() -> None:
    text = "Mando a todo Medellín. La entrega tarda [cuánto tarda]."
    assert fill_fact(text, "delivery_time", "40") == (
        "Mando a todo Medellín. La entrega tarda unos 40 minutos."
    )
    assert fill_fact("[cuánto tardas en responder]", "delivery_time", "40") is None
