"""The daily limit of «Arma mi menú» on the consumption ledger, against Postgres. Claude is
always a fake client."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import delete, select, text

from qualify_api import claude_tools
from qualify_api.consumption.models import ConsumptionLedger
from qualify_api.whatsapp.menus.import_ai import ImportSource, ImportUnavailable, SourceUnsupported
from qualify_api.whatsapp.menus.propose_ai import FEATURE, TOOL_NAME
from qualify_api.whatsapp.menus.propose_limit import (
    MAX_PROPOSALS_PER_DAY,
    ProposalLimitReached,
    propose_menu_today,
)
from qualify_api.whatsapp.menus.starter import StarterFacts

pytestmark = pytest.mark.db


class _Claude:
    """Answers with an empty plan, or raises; `empty_first` makes it ask twice."""

    def __init__(self, error: Exception | None = None, *, empty_first: bool = False) -> None:
        self.error, self.empty_first, self.calls = error, empty_first, 0
        self.messages = self

    def __call__(self, _key: str) -> _Claude:
        return self

    def count_tokens(self, **_kw: Any) -> Any:
        return SimpleNamespace(input_tokens=1_000)

    def create(self, **_kw: Any) -> Any:
        self.calls += 1
        if self.error:
            raise self.error
        plan = {"food": False, "answers": [], "form": [], "products": []}
        use = SimpleNamespace(type="tool_use", name=TOOL_NAME, input=plan)
        words = SimpleNamespace(type="text", text="no sé")
        return SimpleNamespace(
            id=f"msg_limit_{id(self)}_{self.calls}",
            model="claude-sonnet-5-6",
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=2_000, output_tokens=500),
            content=[words if self.empty_first and self.calls == 1 else use],
        )


def _forget() -> None:
    with admin_session() as session:
        session.execute(delete(ConsumptionLedger).where(ConsumptionLedger.operation == FEATURE))


@pytest.fixture
def tenants(
    seeded_ab: tuple[UUID, UUID], monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[UUID, UUID]]:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(claude_tools, "_consumption_sink", claude_tools.ledger_sink)
    _forget()
    yield seeded_ab
    _forget()


def _ask(tenant_id: UUID, client: _Claude, **kw: Any) -> None:
    propose_menu_today(
        "Vendo ropa.",
        facts=StarterFacts("Trapos"),
        tenant_id=tenant_id,
        brand_id=None,
        client_factory=client,
        **kw,
    )


def _rows(tenant_id: UUID) -> list[ConsumptionLedger]:
    with tenant_session(tenant_id) as session:
        return list(
            session.scalars(select(ConsumptionLedger).where(ConsumptionLedger.operation == FEATURE))
        )


def test_a_business_gets_its_limit_a_day_and_not_one_paid_call_more(
    tenants: tuple[UUID, UUID],
) -> None:
    mine, other = tenants
    for _ in range(MAX_PROPOSALS_PER_DAY):
        _ask(mine, _Claude())
    rows = _rows(mine)
    assert len(rows) == MAX_PROPOSALS_PER_DAY  # the answer completes its own reserved row
    assert all(row.cost_usd > 0 for row in rows)
    last = _Claude()
    with pytest.raises(ProposalLimitReached, match="el máximo por día"):
        _ask(mine, last)
    assert last.calls == 0 and len(_rows(mine)) == MAX_PROPOSALS_PER_DAY
    _ask(other, _Claude())  # another business has its own


def test_what_counts(tenants: tuple[UUID, UUID]) -> None:
    mine, _ = tenants
    with pytest.raises(SourceUnsupported):  # nothing was sent
        _ask(mine, _Claude(), source=ImportSource(filename="menu.txt", data=b"x"))
    assert _rows(mine) == []
    with pytest.raises(ImportUnavailable):  # sent, and it may have been billed
        _ask(mine, _Claude(ConnectionError("down")))
    assert len(_rows(mine)) == 1
    _ask(mine, _Claude(empty_first=True))  # two turns: two rows, one proposal
    assert len(_rows(mine)) == 3
    for _ in range(MAX_PROPOSALS_PER_DAY - 2):
        _ask(mine, _Claude())
    with pytest.raises(ProposalLimitReached):
        _ask(mine, _Claude())


def test_the_day_is_the_business_own(tenants: tuple[UUID, UUID]) -> None:
    mine, _ = tenants  # America/Bogota
    for _ in range(MAX_PROPOSALS_PER_DAY):
        _ask(mine, _Claude())
    move = text(
        "UPDATE consumption_ledger SET created_at = (date_trunc('day', now() AT TIME ZONE "
        "'America/Bogota') AT TIME ZONE 'America/Bogota') + make_interval(secs => :s) "
        "WHERE operation = :f"
    )
    with admin_session() as session:
        session.execute(move, {"s": 0, "f": FEATURE})
    with pytest.raises(ProposalLimitReached):
        _ask(mine, _Claude())
    with admin_session() as session:
        session.execute(move, {"s": -1, "f": FEATURE})
    _ask(mine, _Claude())


def test_two_taps_at_once_do_not_share_the_last_place(tenants: tuple[UUID, UUID]) -> None:
    mine, _ = tenants
    for _ in range(MAX_PROPOSALS_PER_DAY - 1):
        _ask(mine, _Claude())

    def tap(_n: int) -> bool:
        try:
            _ask(mine, _Claude())
        except ProposalLimitReached:
            return False
        return True

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(tap, range(4))) == [False, False, False, True]
