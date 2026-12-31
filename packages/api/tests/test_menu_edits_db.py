"""`edit_menu_today` against Postgres: whose menu goes to Claude, and how many times a day.
Claude is always a fake client."""

from __future__ import annotations

import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import delete, select

from qualify_api import claude_tools
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.consumption.models import ConsumptionLedger
from qualify_api.menu_proposals import (
    MAX_EDITS_PER_DAY,
    MAX_PROPOSALS_PER_DAY,
    MENU_MAP_AI_SWITCH,
    EditLimitReached,
    edit_menu_today,
    edits,
    propose_menu_today,
)
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.menus import edit_ai, propose_ai
from qualify_api.whatsapp.menus.edit_ai import MAX_REQUEST_CHARS, MenuEdit, Why
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.repository import (
    MemoryMenuRepository,
    MenuNotFound,
    PostgresMenuRepository,
)
from qualify_api.whatsapp.menus.starter import StarterFacts
from qualify_api.whatsapp.models import WhatsAppPhoneNumber

pytestmark = pytest.mark.db

PHONE = UUID("c0000000-0000-4000-8000-000025434965")
_FEATURES = (edit_ai.FEATURE, propose_ai.FEATURE)


class _Claude:
    """Changes the welcome, or answers what it is given."""

    def __init__(self, tool: str = edit_ai.TOOL_NAME, answer: dict[str, Any] | None = None) -> None:
        change = dict.fromkeys(("step", "exit", "to", "kind", "name"), "")
        self.answer = answer or {
            "outcome": "done",
            "actions": [{**change, "do": "set_welcome", "text": "Hola."}],
            "summary": "Cambié la bienvenida.",
        }
        self.tool, self.sent = tool, []
        self.messages = self

    def __call__(self, _key: str) -> _Claude:
        return self

    def create(self, **kw: Any) -> Any:
        self.sent.append(json.dumps([kw["system"], kw["messages"]], ensure_ascii=False))
        return SimpleNamespace(
            id=f"msg_edit_{id(self)}_{len(self.sent)}",
            model="claude-sonnet-5-6",
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=2_000, output_tokens=200),
            content=[SimpleNamespace(type="tool_use", name=self.tool, input=self.answer)],
        )


def _forget() -> None:
    with admin_session() as session:
        session.execute(delete(ConsumptionLedger).where(ConsumptionLedger.operation.in_(_FEATURES)))


@pytest.fixture
def tenants(
    seeded_ab: tuple[UUID, UUID], monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[UUID, UUID]]:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv(MENU_MAP_AI_SWITCH, "on")
    monkeypatch.setattr(claude_tools, "_consumption_sink", claude_tools.ledger_sink)
    _forget()
    yield seeded_ab
    _forget()


@pytest.fixture
def menus(tenants: tuple[UUID, UUID]) -> tuple[MemoryMenuRepository, UUID, UUID]:
    repo = MemoryMenuRepository()
    mine, other = (
        repo.create_menu(tenant_id=t, phone_number_row_id=PHONE, name="Menú").id for t in tenants
    )
    return repo, mine, other


def _draft(welcome: str) -> dict[str, Any]:
    draft = json.loads(BIANKI_DEMO_MENU.model_dump_json())
    draft["entry"]["welcome"] = welcome
    return draft


def _ask(
    repo: Any, tenant_id: UUID, menu_id: UUID, client: _Claude, request: str = "Saluda"
) -> MenuEdit:
    return edit_menu_today(
        request,
        draft=_draft("Somos Trapos Bonitos"),
        tenant_id=tenant_id,
        menu_id=menu_id,
        client_factory=client,
        repo=repo,
    )


def _rows(tenant_id: UUID) -> list[ConsumptionLedger]:
    with tenant_session(tenant_id) as session:
        return list(
            session.scalars(
                select(ConsumptionLedger).where(ConsumptionLedger.operation == edit_ai.FEATURE)
            )
        )


def test_only_a_menu_of_the_business_goes_to_claude(
    tenants: tuple[UUID, UUID], menus: tuple[MemoryMenuRepository, UUID, UUID]
) -> None:
    (mine, other), (repo, my_menu, other_menu) = tenants, menus
    claude = _Claude()
    with pytest.raises(MenuNotFound):  # another business's menu, by its id
        _ask(repo, mine, other_menu, claude)
    assert claude.sent == [] and _rows(mine) == [] and _rows(other) == []
    result = _ask(repo, mine, my_menu, claude)
    assert result.ok and result.welcome_changed
    (sent,) = claude.sent
    assert "Somos Trapos Bonitos" in sent
    assert not [secret for secret in (mine, other, my_menu, other_menu) if str(secret) in sent]
    (row,) = _rows(mine)
    assert row.cost_usd > 0 and _rows(other) == []


def test_the_cost_goes_to_the_brand_of_the_menu(
    tenants: tuple[UUID, UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No caller says the brand: it is the one the menu was stored with."""
    repo, brand, seen = MemoryMenuRepository(), uuid4(), []
    menu = repo.create_menu(
        tenant_id=tenants[0], phone_number_row_id=PHONE, name="Menú", brand_id=brand
    )
    monkeypatch.setattr(edits, "edit_menu", lambda *_a, **kw: seen.append(kw["attribution"]))
    _ask(repo, tenants[0], menu.id, _Claude())
    assert [(a.tenant_id, a.brand_id) for a in seen] == [(tenants[0], brand)]


@pytest.fixture
def stored() -> tuple[UUID, UUID]:
    """A third business, only of this file, and its menu in the database. They stay there: menus
    are archived, no role deletes them."""
    other = UUID("a0000000-0000-4000-8000-000025434965")
    with admin_session() as session:
        if session.get(Tenant, other) is None:
            session.add(
                Tenant(
                    id=other, name="t-m965", country="CO", timezone="America/Bogota", currency="COP"
                )
            )
            session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=other, email=f"u-{uuid4()}@ejemplo.co", display_name="U")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(other) as session:
        conn = SocialConnection(
            tenant_id=other,
            platform_app_id=app_id,
            platform="whatsapp",
            account_type="waba_phone_number",
            external_account_id=f"wa-{uuid4()}",
            granted_scopes=["whatsapp_business_messaging"],
            status="pending",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(conn)
        session.flush()
        phone = WhatsAppPhoneNumber(
            tenant_id=other,
            connection_id=conn.id,
            waba_id="waba-1",
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        session.add(phone)
        session.flush()
        phone_id = phone.id
    repo = PostgresMenuRepository()
    menu_id = repo.create_menu(tenant_id=other, phone_number_row_id=phone_id, name="Ajeno").id
    return other, menu_id


def test_a_stored_menu_of_another_business_is_not_found(
    tenants: tuple[UUID, UUID], stored: tuple[UUID, UUID]
) -> None:
    other, menu_id = stored
    claude = _Claude()
    with pytest.raises(MenuNotFound):  # the default repository, under RLS
        _ask(None, tenants[0], menu_id, claude)
    assert claude.sent == []
    assert _ask(None, other, menu_id, claude).ok


def test_the_limit_of_the_day_is_its_own(
    tenants: tuple[UUID, UUID], menus: tuple[MemoryMenuRepository, UUID, UUID]
) -> None:
    (mine, other), (repo, my_menu, other_menu) = tenants, menus
    plan = {"food": False, "answers": [], "form": [], "products": []}
    for _ in range(MAX_PROPOSALS_PER_DAY):  # proposals take none of its places
        propose_menu_today(
            "Vendo ropa.",
            facts=StarterFacts("Trapos"),
            tenant_id=mine,
            brand_id=None,
            client_factory=_Claude(propose_ai.TOOL_NAME, plan),
        )
    refused = {"outcome": "not_supported", "actions": [], "summary": ""}
    assert _ask(repo, mine, my_menu, _Claude(answer=refused)).why is Why.NOT_SUPPORTED
    for _ in range(MAX_EDITS_PER_DAY - 1):
        assert _ask(repo, mine, my_menu, _Claude()).ok
    last = _Claude()
    with pytest.raises(EditLimitReached, match=f"{MAX_EDITS_PER_DAY} cambios"):
        _ask(repo, mine, my_menu, last)
    assert last.sent == [] and len(_rows(mine)) == MAX_EDITS_PER_DAY
    assert _ask(repo, other, other_menu, _Claude()).ok  # another business has its own


def test_what_is_refused_before_asking_takes_no_place(
    tenants: tuple[UUID, UUID], menus: tuple[MemoryMenuRepository, UUID, UUID]
) -> None:
    repo, my_menu, _ = menus
    claude = _Claude()
    for request, why in ((" ", Why.EMPTY), ("a" * (MAX_REQUEST_CHARS + 1), Why.TOO_LONG)):
        assert _ask(repo, tenants[0], my_menu, claude, request).why is why
    assert claude.sent == [] and _rows(tenants[0]) == []
