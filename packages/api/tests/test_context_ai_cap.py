"""«Mejorar mi texto» behind its cap (m-25367365) over a fake Claude client and the in-memory
ledger: the 30 a day of a business, the double tap, the brand's dollar cap, the reservation
(worst case from the versioned price table) and what is settled, voided or kept, and the
owner's words. No real call: the only client is the fake one."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import BrandKit, ToneAxes

from qualify_api.claude_tools import Attribution
from qualify_api.creative import context_ai as ca
from qualify_api.creative.context_ai import (
    APPROACHES,
    BUSINESS_DAILY_ENHANCEMENTS,
    MAX_TOKENS,
    TOOL_NAME,
    ContextInput,
    ContextRefused,
    ContextUnavailable,
    enhance_context_capped,
    reservation_usd,
)
from qualify_api.creative.suggestion_ledger import MemorySuggestionLedger

TENANT = UUID("c0000000-0000-4000-8000-000025367365")
BRAND = uuid4()
USER = uuid4()
NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)
ATTRIBUTION = Attribution.no_business("test")
THREE = [
    "Quiero la smash doble con papas, promo de fin de semana. Pide por WhatsApp.",
    "Quiero que se vea la smash doble jugosa, papas doradas: promo de fin de semana.",
    "Quiero contarte que este fin de semana la smash doble con papas está en promo.",
]


class FakeMessages:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.messages = FakeMessages(responses)


def answer(stop: str = "tool_use") -> Any:
    keys = [key for key, _ in APPROACHES]
    return SimpleNamespace(
        model="claude-sonnet-5-5-20261001",
        stop_reason=stop,
        usage=SimpleNamespace(input_tokens=500, output_tokens=120, cache_read_input_tokens=0),
        content=[
            SimpleNamespace(
                type="tool_use",
                name=TOOL_NAME,
                input={**dict(zip(keys, THREE, strict=True)), "added_facts": []},
            )
        ],
    )


def kit() -> BrandKit:
    return BrandKit(
        brand_id=uuid4(),
        positioning="Smash burgers en Caracas",
        audience="Jóvenes que piden a domicilio",
        tone_axes=ToneAxes(
            formal_casual=80, sober_enthusiastic=70, technical_plain=90, brief_elaborate=30
        ),
    )


def data() -> ContextInput:
    return ContextInput(
        text="quiero la smash doble con papas, promo de fin de semana",
        piece="Clip",
        product="Smash doble",
        highlights=(("precio", "20 $"),),
    )


def ledger(remaining: str | None = None) -> MemorySuggestionLedger:
    return MemorySuggestionLedger(
        subject_cap=1_000_000_000,
        business_cap=BUSINESS_DAILY_ENHANCEMENTS,
        remaining_usd=None if remaining is None else Decimal(remaining),
    )


def press(client: FakeClient, book: Any, key: str, tenant: UUID = TENANT) -> ca.ContextProposal:
    return enhance_context_capped(
        data(),
        kit(),
        attribution=ATTRIBUTION,
        tenant_id=tenant,
        brand_id=BRAND,
        user_id=USER,
        request_key=key,
        ledger=book,
        client_factory=lambda api_key: client,
        clock=lambda: NOW,
    )


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")


def test_the_31st_press_of_the_day_is_refused_and_the_model_is_not_called() -> None:
    book = ledger()
    client = FakeClient([answer() for _ in range(BUSINESS_DAILY_ENHANCEMENTS)])
    for n in range(BUSINESS_DAILY_ENHANCEMENTS):
        assert len(press(client, book, f"tap-{n}").versions) == 3
    assert len(client.messages.calls) == 30
    with pytest.raises(ContextRefused) as refused:
        press(client, book, "tap-31")
    assert refused.value.code == ca.DAILY_CAP
    assert refused.value.owner_message == (
        "Hoy ya pediste 30 mejoras para tus textos, que es lo máximo por día. "
        "Puedes crear con tu texto o pedir más mañana."
    )
    assert len(client.messages.calls) == 30  # nothing was sent


def test_another_business_has_its_own_30() -> None:
    book = ledger()
    client = FakeClient([answer() for _ in range(31)])
    for n in range(30):
        press(client, book, f"tap-{n}")
    assert press(client, book, "tap-0", tenant=uuid4()).versions


def test_a_repeated_tap_never_reaches_the_model_and_shows_nothing_new() -> None:
    book = ledger()
    client = FakeClient([answer(), answer()])
    press(client, book, "tap-1")
    with pytest.raises(ContextRefused) as refused:
        press(client, book, "tap-1")
    assert (refused.value.code, refused.value.owner_message) == (ca.REPEATED, "")
    assert len(client.messages.calls) == 1
    assert len(book.rows) == 1  # one tap, one row


def test_the_brands_monthly_dollar_cap_refuses_before_the_call() -> None:
    book = ledger(remaining="0.01")  # less than one press's worst case
    client = FakeClient([answer()])
    with pytest.raises(ContextRefused) as refused:
        press(client, book, "tap-1")
    assert refused.value.code == ca.BUDGET_CAP
    assert refused.value.owner_message == (
        "Este mes ya no podemos mejorar tus textos. Puedes crear con tu texto tal como está."
    )
    assert client.messages.calls == [] and book.rows == {}


def test_the_reservation_is_the_worst_case_of_the_price_table_then_the_real_cost() -> None:
    bound = reservation_usd(data(), kit())
    # all of MAX_TOKENS out at Sonnet 5.5's US$10 per million, plus the input as cache writes
    assert bound > Decimal(MAX_TOKENS) * Decimal(10) / Decimal(1_000_000)
    assert bound < Decimal("0.10")
    book = ledger()
    seen: dict[str, Decimal] = {}
    real = book.reserve

    def spy(**kwargs: Any) -> Any:
        seen["bound"] = kwargs["bound_usd"]
        return real(**kwargs)

    book.reserve = spy  # type: ignore[method-assign]
    press(FakeClient([answer()]), book, "tap-1")
    assert seen["bound"] == bound
    (row,) = book.rows.values()
    # settled to the 500 in + 120 out the answer billed: well under the reservation
    assert row.cost_usd == Decimal("0.002200") and (row.input_tokens, row.output_tokens) == (
        500,
        120,
    )
    assert book.spent_usd == row.cost_usd


def test_a_call_that_billed_nothing_gives_the_reservation_back() -> None:
    book = ledger()
    with pytest.raises(RuntimeError):
        press(FakeClient([RuntimeError("boom")]), book, "tap-1")
    assert book.rows == {} and book.spent_usd == 0
    # the same tap may ask again, and the day's count did not move
    assert press(FakeClient([answer()]), book, "tap-1").versions


def test_a_dropped_connection_keeps_the_reservation() -> None:
    class APIConnectionError(Exception):
        pass

    book = ledger()
    with pytest.raises(APIConnectionError):
        press(FakeClient([APIConnectionError("down")]), book, "tap-1")
    (row,) = book.rows.values()
    assert row.cost_usd == reservation_usd(data(), kit())
    with pytest.raises(ContextRefused) as again:  # the same tap does not pay twice
        press(FakeClient([answer()]), book, "tap-1")
    assert again.value.code == ca.REPEATED


def test_an_answered_call_the_validation_drops_is_billed_not_given_back() -> None:
    book = ledger()
    with pytest.raises(ContextUnavailable):
        press(FakeClient([answer(stop="refusal")]), book, "tap-1")
    (row,) = book.rows.values()
    assert row.cost_usd == Decimal("0.002200")


def test_a_missing_key_is_given_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_ANTHROPIC_API_KEY", raising=False)
    book = ledger()
    with pytest.raises(ContextUnavailable):
        press(FakeClient([]), book, "tap-1")
    assert book.rows == {} and book.spent_usd == 0


def test_the_client_never_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    built: dict[str, Any] = {}

    class Spy:
        def __init__(self, **kwargs: Any) -> None:
            built.update(kwargs)
            self.messages = FakeMessages([answer()])

    monkeypatch.setattr(anthropic, "Anthropic", Spy)
    enhance_context_capped(
        data(),
        kit(),
        attribution=ATTRIBUTION,
        tenant_id=TENANT,
        brand_id=BRAND,
        user_id=USER,
        request_key="tap-1",
        ledger=ledger(),
        clock=lambda: NOW,
    )
    assert built["max_retries"] == 0


@pytest.mark.parametrize("key", ["", "   ", "x" * 101])
def test_a_press_needs_a_request_key(key: str) -> None:
    book = ledger()
    with pytest.raises(ValueError, match="request_key"):
        press(FakeClient([]), book, key)
    assert book.rows == {}
