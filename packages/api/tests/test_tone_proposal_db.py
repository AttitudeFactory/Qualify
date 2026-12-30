"""`db`-marked tests of the tone proposal (m-25446178) against Postgres: whose texts are read
(RLS and the brand), the free live read only when the stored ones do not reach, and the
reservation in `creative_usage_events`. No model and no Meta; every test makes its own
business (`uuid4()`): no deletes, no shared state."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api import claude_tools
from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.creative import tone_proposal as tp
from qualify_api.creative.models import SocialAccountClaim
from qualify_api.creative.tone_texts import SNAPSHOT_MAX_AGE, PostgresToneTexts
from qualify_api.inbox.models import MonitoredMedia
from qualify_api.inbox.repository import PostgresInboxRepository
from qualify_api.planner import permalinks
from qualify_api.publishing.models import PublishAttempt
from qualify_api.referentes.models import CreatorProfileCache
from qualify_api.tenancy.models import Brand, Tenant, User

from .test_inbox_media_client import TOKEN, _client
from .test_tone_proposal import _Claude, _Texts

pytestmark = pytest.mark.db

OWN = [f"Publicación propia del negocio, la {n} de todas" for n in ("primera", "segunda", "otra")]


def _business() -> tuple[UUID, UUID, UUID]:
    tenant, user = uuid4(), uuid4()
    name = f"m25446178-{tenant.hex[:6]}"
    with admin_session() as session:
        session.add(
            Tenant(id=tenant, name=name, country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()
        session.add(User(id=user, tenant_id=tenant, display_name=name, email=f"{name}@example.com"))
        brand = Brand(tenant_id=tenant, name=name)
        session.add(brand)
        session.flush()
        return tenant, brand.id, user


def _connection(
    tenant: UUID, brand: UUID, user: UUID, *, status: str = "active", handle: str = "negocio"
) -> UUID:
    platform, connection = uuid4(), uuid4()
    with admin_session() as session:
        session.add(
            PlatformApp(
                id=platform, app_id=f"t-{platform}", secret_ref="env:T", api_version="v23.0"
            )
        )
    with tenant_session(tenant) as session:
        session.add(
            SocialConnection(
                id=connection,
                tenant_id=tenant,
                brand_id=brand,
                platform_app_id=platform,
                platform="instagram",
                account_type="business",
                external_account_id=f"ig-{connection}",
                external_username=handle,
                linked_page_id="page",
                granted_scopes=[],
                status=status,
                access_posture="development",
                current_credential_version=1,
                connected_by_user_id=user,
            )
        )
    return connection


def _follow(tenant: UUID, connection: UUID, *captions: str) -> None:
    now = datetime.now(UTC)
    with tenant_session(tenant) as session:
        session.add_all(
            MonitoredMedia(
                tenant_id=tenant,
                connection_id=connection,
                external_media_id=uuid4().hex,
                is_monitored=True,
                caption=caption,
                media_posted_at=now - timedelta(days=n),
            )
            for n, caption in enumerate(captions)
        )


def _publish(tenant: UUID, connection: UUID, *captions: str) -> None:
    now = datetime.now(UTC)
    with tenant_session(tenant) as session:
        session.add_all(
            PublishAttempt(
                tenant_id=tenant,
                connection_id=connection,
                idempotency_key=uuid4().hex,
                caption=caption,
                media_product_type="FEED",
                adapter_version="t",
                status="published",
                settled_at=now - timedelta(days=n),
            )
            for n, caption in enumerate(captions)
        )


def _snapshot(
    tenant: UUID, brand: UUID, *captions: str, fetched_at: datetime, handle: str = ""
) -> None:
    handle = handle or f"t{uuid4().hex[:12]}"
    media = [{"caption": c, "isOwner": True, "takenAt": n} for n, c in enumerate(captions)]
    media.append({"caption": "De otra cuenta con la que hicimos equipo", "isOwner": False})
    with tenant_session(tenant) as session:
        session.add(
            SocialAccountClaim(
                tenant_id=tenant,
                brand_id=brand,
                network="instagram",
                handle_key=handle,
                handle=handle,
            )
        )
        session.add(
            CreatorProfileCache(
                tenant_id=tenant,
                network="instagram",
                handle=handle,
                kind="snapshot",
                document={"profile": {"recentMedia": media}},
                missing=False,
                fetched_at=fetched_at,
                expires_at=fetched_at + timedelta(days=7),
            )
        )


class _Live:
    def __init__(self, *captions: str, fails: bool = False) -> None:
        self.captions, self.fails, self.asked = captions, fails, 0

    def __call__(self, *_args: Any) -> list[str]:
        self.asked += 1
        if self.fails:
            raise RuntimeError("Meta is down")
        return list(self.captions)


def _read(tenant: UUID, brand: UUID, live: _Live) -> list[str]:
    return list(PostgresToneTexts(live=live).captions(tenant, brand, now=datetime.now(UTC)))


def test_the_stored_texts_of_this_brand_only_and_no_live_read() -> None:
    tenant, brand, user = _business()
    _publish(tenant, _connection(tenant, brand, user, status="degraded"), *OWN)
    other, other_brand, other_user = _business()
    _publish(
        other,
        _connection(other, other_brand, other_user, status="degraded"),
        "Texto privado de otro negocio",
    )
    live = _Live("nunca")
    assert _read(tenant, brand, live) == OWN and live.asked == 0
    # another business asking for this brand sees nothing (RLS), and neither does a sibling
    assert _read(other, brand, live) == []
    assert _read(tenant, uuid4(), live) == []


def test_an_expired_snapshot_still_says_how_the_owner_writes_until_it_is_too_old() -> None:
    now = datetime.now(UTC)
    tenant, brand, _user = _business()
    _snapshot(tenant, brand, *OWN, fetched_at=now - timedelta(days=30))
    assert sorted(_read(tenant, brand, _Live())) == sorted(OWN)
    tenant, brand, _user = _business()
    _snapshot(tenant, brand, *OWN, fetched_at=now - SNAPSHOT_MAX_AGE - timedelta(days=1))
    assert _read(tenant, brand, _Live()) == []


def test_few_stored_texts_are_completed_live_only_from_an_active_connection() -> None:
    tenant, brand, user = _business()
    _publish(tenant, _connection(tenant, brand, user), OWN[0])
    live = _Live(*OWN)
    assert len(tp.usable_texts(_read(tenant, brand, live))) == 3 and live.asked == 1
    with pytest.raises(tp.ToneRefused) as refused:  # a source down is not "too few posts"
        _read(tenant, brand, _Live(fails=True))
    assert refused.value.code == tp.READ_FAILED
    _snapshot(tenant, brand, *OWN, fetched_at=datetime.now(UTC))  # the rest is enough
    assert len(tp.usable_texts(_read(tenant, brand, _Live(fails=True)))) == 3

    for status in ("degraded", "revoked"):
        tenant, brand, user = _business()
        _connection(tenant, brand, user, status=status)
        live = _Live(*OWN)
        assert _read(tenant, brand, live) == [] and live.asked == 0


def _entries(*captions: str) -> dict[str, Any]:
    at = "2026-12-01T12:00:00+0000"
    return {"data": [{"id": str(n), "timestamp": at, "caption": c} for n, c in enumerate(captions)]}


REFUSED = {"error": {"message": f"leaking {TOKEN}", "code": 100}}


@pytest.mark.parametrize(
    ("answer", "used", "code", "asked", "logged"),
    [
        ((400, REFUSED), 0, tp.READ_FAILED, 1, "MediaReadError http_status=400 platform_code=100"),
        ((200, _entries(*OWN)), 100, tp.READ_FAILED, 0, "LiveBudgetExhausted"),
        ((200, _entries(OWN[0])), 0, tp.NOT_ENOUGH_TEXTS, 1, ""),
    ],
    ids=["meta refuses the field", "no calls left this hour", "too few posts"],
)
def test_a_failed_read_is_not_too_few_posts(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    answer: tuple[int, dict[str, Any]],
    used: int,
    code: str,
    asked: int,
    logged: str,
) -> None:
    calls: list[str] = []

    def meta(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["fields"])
        return httpx.Response(answer[0], json=answer[1])

    async def reader(*_ids: UUID) -> Any:
        return _client(meta)

    monkeypatch.setattr(permalinks, "production_reader", reader)
    tenant, brand, user = _business()
    connection = _connection(tenant, brand, user)
    for _ in range(used):
        PostgresInboxRepository().record_call(
            tenant_id=tenant, connection_id=connection, called_at=datetime.now(UTC)
        )
    claude = _Claude()
    service = _service(claude, PostgresToneTexts())
    assert _code(service, tenant, brand) == code
    # one try, always with the field, and nothing paid
    assert len(calls) == asked and all("collaborators" in fields for fields in calls)
    assert claude.calls == []
    assert TOKEN not in caplog.text and (logged in caplog.text if logged else not caplog.text)


def test_what_cannot_tell_a_collaboration_is_not_read() -> None:
    tenant, brand, user = _business()
    _follow(tenant, _connection(tenant, brand, user), *OWN)
    assert _read(tenant, brand, _Live()) == []


@pytest.mark.parametrize("gone", ["revoked", "purging"])
def test_a_disconnected_account_leaves_its_claim_but_not_its_texts(gone: str) -> None:
    now = datetime.now(UTC)
    tenant, brand, user = _business()
    old, new = f"vieja{uuid4().hex[:8]}", f"nueva{uuid4().hex[:8]}"
    left = _connection(
        tenant,
        brand,
        user,
        status="revoked" if gone == "revoked" else "degraded",
        handle=f"@{old.upper()}",
    )
    _publish(tenant, left, "Publicado desde Qualify en la cuenta que ya no está")
    if gone == "purging":
        with tenant_session(tenant) as session:
            session.execute(
                text("UPDATE social_connections SET purge_started_at = now() WHERE id = :id"),
                {"id": left},
            )
    words = "uno dos tres cuatro cinco seis siete ocho nueve diez once doce".split()
    stale = [f"Texto de la cuenta que ya no está, el {word}" for word in words]
    _snapshot(tenant, brand, *stale, fetched_at=now, handle=old)
    assert _read(tenant, brand, _Live()) == []
    assert PostgresToneTexts().accounts(tenant, brand) == ()

    _connection(tenant, brand, user, handle=new)
    _snapshot(tenant, brand, *OWN, fetched_at=now, handle=new)
    assert sorted(_read(tenant, brand, _Live())) == sorted(OWN)


def test_reconnecting_the_same_account_reads_it_again() -> None:
    tenant, brand, user = _business()
    handle = f"misma{uuid4().hex[:8]}"
    _connection(tenant, brand, user, status="revoked", handle=handle)
    _connection(tenant, brand, user, handle=handle)
    _snapshot(tenant, brand, *OWN, fetched_at=datetime.now(UTC), handle=handle)
    assert sorted(_read(tenant, brand, _Live())) == sorted(OWN)


def test_the_active_connection_goes_before_the_other_accounts_of_the_brand() -> None:
    tenant, brand, user = _business()
    others = [f"Texto de otra cuenta registrada, el {n}" for n in ("uno", "dos", "tres")]
    _snapshot(tenant, brand, *others, fetched_at=datetime.now(UTC), handle=f"a{uuid4().hex[:8]}")
    connection = _connection(tenant, brand, user, handle=f"z{uuid4().hex[:8]}")
    _publish(tenant, connection, "Publicado desde Qualify, va de último")
    live = _Live(*OWN)
    read = _read(tenant, brand, live)
    assert live.asked == 1 and read[:3] == OWN
    assert sorted(read[3:6]) == sorted(others) and read[6].startswith("Publicado desde")


def test_a_new_connection_changes_the_accounts() -> None:
    tenant, brand, user = _business()
    before = PostgresToneTexts().accounts(tenant, brand)
    _connection(tenant, brand, user)
    assert PostgresToneTexts().accounts(tenant, brand) != before == ()


def _service(claude: _Claude, texts: tp.ToneTexts | None = None) -> tp.ToneProposalService:
    return tp.ToneProposalService(
        texts=texts or _Texts(),
        runs=tp.PostgresToneRuns(),
        ledger=tp.postgres_ledger(),
        client_factory=lambda _key: claude,
        api_key=lambda: "k",
    )


def _code(service: tp.ToneProposalService, tenant: UUID, brand: UUID) -> str:
    with pytest.raises(tp.ToneRefused) as refused:
        service.propose(tenant_id=tenant, brand_id=brand)
    return refused.value.code


def test_one_payment_for_two_presses_the_daily_limit_and_the_next_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda _record: None)
    tenant, brand, _user = _business()
    claude = _Claude()
    service = _service(claude)
    second: list[str] = []
    claude.during = lambda: second.append(_code(_service(claude), tenant, brand))
    service.propose(tenant_id=tenant, brand_id=brand)
    assert second == [tp.BUSY] and len(claude.calls) == 1
    claude.during = None

    for _ in range(tp.DAILY_PROPOSALS - 1):
        service.propose(tenant_id=tenant, brand_id=brand)
    assert _code(service, tenant, brand) == tp.DAILY_CAP
    assert len(claude.calls) == tp.DAILY_PROPOSALS

    other, other_brand, _ = _business()  # its limit is its own
    assert service.propose(tenant_id=other, brand_id=other_brand).left_today == 2

    with tenant_session(tenant) as session:
        rows = session.execute(
            text("SELECT unit, model_id, output_tokens, cost_usd FROM creative_usage_events")
        ).all()
        session.execute(
            text("UPDATE creative_usage_events SET created_at = created_at - interval '2 days'")
        )
    assert {(r.unit, r.model_id, r.output_tokens) for r in rows} == {
        ("tone_proposal", "claude-sonnet-5-6", 500)
    }
    assert service.propose(tenant_id=tenant, brand_id=brand).left_today == 2


def test_a_reservation_whose_process_died_does_not_block_the_brand_for_good(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda _record: None)
    tenant, brand, _user = _business()
    assert _code(_service(_Claude(TimeoutError("lost"))), tenant, brand) == tp.NO_ANSWER
    service = _service(_Claude())
    assert _code(service, tenant, brand) == tp.BUSY  # it may still be running
    with tenant_session(tenant) as session:
        session.execute(
            text("UPDATE creative_usage_events SET created_at = created_at - :age"),
            {"age": tp.RUNNING_FOR + timedelta(seconds=5)},
        )
    service.propose(tenant_id=tenant, brand_id=brand)


def test_a_call_that_never_left_can_be_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda _record: None)
    tenant, brand, _user = _business()
    assert _code(_service(_Claude(ValueError("bad"))), tenant, brand) == tp.UNAVAILABLE
    assert _service(_Claude()).propose(tenant_id=tenant, brand_id=brand).left_today == 2
