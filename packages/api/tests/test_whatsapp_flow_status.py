"""The `flows` webhook (m-25362557): status transitions, the owner's notice, usability."""

from __future__ import annotations

import json
import time
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from qualify_api.connections.credential_reader import CredentialNotFound
from qualify_api.webhooks.processor import Outcome
from qualify_api.webhooks.repository import (
    MAX_ATTEMPTS,
    STATUS_AMBIGUOUS,
    STATUS_DEAD,
    STATUS_ORPHAN,
    STATUS_PROCESSED,
    STATUS_UNSUPPORTED,
    ClaimedEvent,
)
from qualify_api.whatsapp import flow_status
from qualify_api.whatsapp.client import WhatsAppApiError
from qualify_api.whatsapp.flow_status import (
    WEBHOOK_TARGET_STATUSES,
    flow_status_handler,
    flow_status_notice,
    read_flow_status,
)
from qualify_api.whatsapp.resolve import PhoneResolution, PhoneResolutionOutcome

FIXTURES = Path(__file__).resolve().parents[2] / "shared" / "tests" / "fixtures"
TENANT = UUID("a0000000-0000-4000-8000-000025362557")
WABA = "102290129340398"
FLOW_ID = "1197715005513495"


class _Repo:
    """In-memory twin of `PostgresFlowStatusRepository.transition`'s guards."""

    def __init__(self, rows: dict[tuple[UUID, str, str], str]) -> None:
        self.rows = rows
        self.calls = 0
        self.changes = 1  # `updated_at`

    def last_change(self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str) -> Any:
        status = self.rows.get((tenant_id, waba_id, meta_flow_id))
        return None if status in (None, "DEPRECATED") else self.changes

    def transition(
        self, *, tenant_id: UUID, waba_id: str, meta_flow_id: str, new_status: str, seen: Any
    ) -> bool:
        self.calls += 1
        key = (tenant_id, waba_id, meta_flow_id)
        if (
            self.rows.get(key) in (None, new_status, "DEPRECATED")
            or new_status not in WEBHOOK_TARGET_STATUSES
            or seen != self.changes
        ):
            return False
        self.rows[key] = new_status
        self.changes += 1
        return True


class _Meta:
    """What `GET /{FLOW_ID}` answers now: a status, None (not visible) or an error."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer

    async def __call__(self, **_: Any) -> str | None:
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class _Keys:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, str, UUID]] = []

    async def __call__(self, *, tenant_id: UUID, waba_id: str, event_id: UUID) -> int:
        self.calls.append((tenant_id, waba_id, event_id))
        return 1


class _Alerts:
    """`FlowAlerts` with nothing to tell; the real one is covered in test_whatsapp_flow_alerts*."""

    def __init__(self, delivered: bool | None = None) -> None:
        self.delivered = delivered
        self.told: list[str | None] = []

    def record(self, event: ClaimedEvent, update: Any) -> Any:
        return None if self.delivered is None else SimpleNamespace(tenant_id=TENANT)

    def tell_team(self, alert: Any, *, key: str | None) -> bool:
        self.told.append(key)
        return bool(self.delivered)


def _event(fixture: str, *, value: dict[str, Any] | None = None) -> ClaimedEvent:
    body = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    (entry,) = body["entry"]
    (change,) = entry["changes"]
    return ClaimedEvent(
        id=uuid4(),
        delivery_id=uuid4(),
        object=body["object"],
        entry_id=entry["id"],
        field=change["field"],
        value=change["value"] if value is None else value,
        attempts=1,
    )


def _resolved(waba_id: str) -> PhoneResolution:
    assert waba_id == WABA
    return PhoneResolution(
        outcome=PhoneResolutionOutcome.RESOLVED,
        tenant_id=TENANT,
        connection_id=uuid4(),
        phone_row_id=uuid4(),
    )


def _status_handler(repo: _Repo, meta: Any) -> Any:
    return flow_status_handler(
        resolve=_resolved,
        repo=repo,
        waba_tenants=lambda _: [TENANT],
        reupload_keys=_Keys(),
        alerts=_Alerts(),
        read_status=meta,
    )


ROW = (TENANT, WABA, FLOW_ID)
BLOCKED = "whatsapp_flows_status_blocked_doc.json"


def _retry(event: ClaimedEvent, attempts: int = 2) -> ClaimedEvent:
    return replace(event, attempts=attempts)


async def test_throttled_then_blocked_and_a_replay_changes_nothing() -> None:
    repo, meta = _Repo({ROW: "PUBLISHED"}), _Meta("THROTTLED")
    handler = _status_handler(repo, meta)
    throttled = _event("whatsapp_flows_status_throttled_doc.json")
    assert (await handler(throttled)).status == STATUS_PROCESSED  # Meta agrees
    assert repo.rows[ROW] == "THROTTLED"
    assert (await handler(throttled)).status == STATUS_PROCESSED  # same event again
    assert repo.rows[ROW] == "THROTTLED"

    meta.answer = "BLOCKED"
    await handler(_event(BLOCKED))
    assert repo.rows[ROW] == "BLOCKED"


@pytest.mark.parametrize("second_read", ["BLOCKED", "PUBLISHED"])
async def test_a_block_shows_at_once_and_the_retry_settles_a_disagreement(second_read: str) -> None:
    """BLOCKED: the first read lagged. PUBLISHED: the event was an old one sent again."""
    repo, meta = _Repo({ROW: "PUBLISHED"}), _Meta("PUBLISHED")
    handler, event = _status_handler(repo, meta), _event(BLOCKED)
    with pytest.raises(RuntimeError, match="another status"):
        await handler(event)
    assert repo.rows[ROW] == "BLOCKED"
    meta.answer = second_read
    assert (await handler(_retry(event))).status == STATUS_PROCESSED
    assert repo.rows[ROW] == second_read


async def test_while_meta_is_unreadable_only_the_first_attempt_writes() -> None:
    repo = _Repo({ROW: "PUBLISHED"})
    handler = _status_handler(repo, _Meta(WhatsAppApiError("down", status=500)))
    event = _event(BLOCKED)
    for attempt in range(1, MAX_ATTEMPTS):
        with pytest.raises(WhatsAppApiError):
            await handler(_retry(event, attempt))
        assert repo.rows[ROW] == "BLOCKED"
    last = _retry(event, MAX_ATTEMPTS)
    assert await handler(last) == Outcome(STATUS_PROCESSED, "flow_status_unreadable")
    assert repo.rows[ROW] == "BLOCKED"
    repo.rows[ROW] = "PUBLISHED"  # a newer event arrived in between
    await handler(last)
    assert repo.rows[ROW] == "PUBLISHED"


async def test_without_a_connection_that_can_read_the_first_status_stays() -> None:
    repo = _Repo({ROW: "PUBLISHED"})
    handler = _status_handler(repo, _Meta(None))
    assert (await handler(_event(BLOCKED))).status == STATUS_PROCESSED
    assert repo.rows[ROW] == "BLOCKED"
    repo.rows[ROW] = "PUBLISHED"
    assert (await handler(_retry(_event(BLOCKED)))).status == STATUS_PROCESSED
    assert repo.rows[ROW] == "PUBLISHED"


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ([CredentialNotFound("disconnected"), "BLOCKED"], "BLOCKED"),
        ([WhatsAppApiError("down", status=500), "BLOCKED"], "BLOCKED"),
        ([None, "BLOCKED"], "BLOCKED"),  # Graph 100/33: this token cannot see it
        ([CredentialNotFound("x"), WhatsAppApiError("expired", code=190), None], None),
        ([], None),
        ([WhatsAppApiError("down", status=500), None], WhatsAppApiError),
    ],
)
async def test_the_wabas_other_connections_are_tried(answers: list[Any], expected: Any) -> None:
    by_connection = {uuid4(): answer for answer in answers}

    async def clients(*, tenant_id: UUID, connection_id: UUID) -> Any:
        assert tenant_id == TENANT
        answer = by_connection[connection_id]
        if isinstance(answer, CredentialNotFound):
            raise answer
        return SimpleNamespace(get_flow_status=lambda _: _Meta(answer)())

    read = read_flow_status(
        clients, tenant_id=TENANT, connection_ids=list(by_connection), meta_flow_id=FLOW_ID
    )
    with pytest.raises(expected) if isinstance(expected, type) else nullcontext():
        assert await read == expected


async def test_our_own_write_during_the_read_wins_and_the_event_is_retried() -> None:
    repo = _Repo({ROW: "PUBLISHED"})

    async def meanwhile(**_: Any) -> str:
        repo.changes += 1  # Qualify publishes or saves
        return "BLOCKED"

    with pytest.raises(RuntimeError, match="changed meanwhile"):
        await _status_handler(repo, meanwhile)(_retry(_event(BLOCKED)))
    assert repo.rows[ROW] == "PUBLISHED"

    async def deprecated(**_: Any) -> str:
        repo.rows[ROW] = "DEPRECATED"
        return "PUBLISHED"

    outcome = await _status_handler(repo, deprecated)(_retry(_event(BLOCKED)))
    assert (outcome.status, repo.rows[ROW]) == (STATUS_PROCESSED, "DEPRECATED")


async def test_a_late_creation_event_never_rolls_back_to_draft() -> None:
    repo = _Repo({(TENANT, WABA, FLOW_ID): "PUBLISHED"})
    handler = flow_status_handler(
        resolve=_resolved,
        repo=repo,
        waba_tenants=lambda _: [TENANT],
        reupload_keys=_Keys(),
        alerts=_Alerts(),
        read_status=_Meta(None),
    )
    created = {"event": "FLOW_STATUS_CHANGE", "flow_id": FLOW_ID, "new_status": "DRAFT"}
    event = _event("whatsapp_flows_status_throttled_doc.json", value=created)
    assert (await handler(event)).status == STATUS_PROCESSED
    assert repo.rows[(TENANT, WABA, FLOW_ID)] == "PUBLISHED"


KEY_ALERT = "whatsapp_flows_client_error_rate_doc.json"  # carries PUBLIC_KEY_MISSING


def _alert(*error_types: str, **overrides: Any) -> ClaimedEvent:
    value = {
        "event": "CLIENT_ERROR_RATE",
        "flow_id": FLOW_ID,
        "alert_state": "ACTIVATED",
        "errors": [{"error_type": name, "error_count": 1} for name in error_types],
    }
    return _event(KEY_ALERT, value={**value, **overrides})


@pytest.mark.parametrize(
    "event",
    [
        _alert("INVALID_SCREEN_TRANSITION"),
        _alert("PUBLIC_KEY_MISSING", alert_state="DEACTIVATED"),
        _alert(event="ENDPOINT_AVAILABILITY", errors=None),
        _alert(errors="unexpected"),
    ],
)
async def test_other_alerts_are_processed_and_change_nothing(event: ClaimedEvent) -> None:
    repo, keys = _Repo({(TENANT, WABA, FLOW_ID): "PUBLISHED"}), _Keys()
    handler = flow_status_handler(
        resolve=_resolved,
        repo=repo,
        waba_tenants=lambda _: [TENANT],
        reupload_keys=keys,
        alerts=_Alerts(),
        read_status=_Meta(None),
    )
    assert (await handler(event)).status == STATUS_PROCESSED
    assert (repo.calls, keys.calls) == (0, [])


@pytest.mark.parametrize(
    "event",
    [
        _event(KEY_ALERT),
        _alert("public-key-missing"),
        _alert("public-key-signature-verification"),
        _alert("public-key-signiture-verification"),  # sic, Meta's error table
        _alert("PUBLIC_KEY_MISSING", "PUBLIC_KEY_SIGNATURE_VERIFICATION"),
    ],
)
async def test_a_public_key_alert_uploads_the_key_again_once(event: ClaimedEvent) -> None:
    repo, keys = _Repo({(TENANT, WABA, FLOW_ID): "PUBLISHED"}), _Keys()
    handler = flow_status_handler(
        resolve=_resolved,
        repo=repo,
        waba_tenants=lambda _: [TENANT],
        reupload_keys=keys,
        alerts=_Alerts(),
        read_status=_Meta(None),
    )
    assert (await handler(event)).status == STATUS_PROCESSED
    assert keys.calls == [(TENANT, WABA, event.id)]
    assert repo.calls == 0


async def test_a_failed_reupload_is_left_for_the_queue_to_retry() -> None:
    async def down(**_: Any) -> int:
        raise RuntimeError("meta down")

    handler = flow_status_handler(
        resolve=_resolved,
        repo=_Repo({}),
        waba_tenants=lambda _: [TENANT],
        reupload_keys=down,
        alerts=_Alerts(),
        read_status=_Meta(None),
    )
    with pytest.raises(RuntimeError, match="meta down"):
        await handler(_event(KEY_ALERT))


@pytest.mark.parametrize("delivered", [True, False])
async def test_the_team_hears_whether_the_key_went_up_and_a_lost_notice_is_retried(
    delivered: bool,
) -> None:
    alerts, keys = _Alerts(delivered), _Keys()
    handler = flow_status_handler(
        resolve=_resolved,
        repo=_Repo({}),
        waba_tenants=lambda _: [TENANT],
        reupload_keys=keys,
        alerts=alerts,
        read_status=_Meta(None),
    )
    if delivered:
        assert (await handler(_event(KEY_ALERT))).status == STATUS_PROCESSED
    else:
        with pytest.raises(RuntimeError, match="did not take the alert"):
            await handler(_event(KEY_ALERT))
    assert (alerts.told, len(keys.calls)) == (["uploaded"], 1)


OTHER = UUID("a0000000-0000-4000-8000-000025362558")


@pytest.mark.parametrize(
    ("numbers", "failing", "expected"),
    [
        ({OTHER: 1, TENANT: 1}, OTHER, "uploaded"),  # another business's failure is not ours
        ({OTHER: 1, TENANT: 1}, TENANT, "failed"),
        ({OTHER: 1, TENANT: 0}, None, "missing"),  # nor is its upload
        ({}, None, "missing"),  # no connected number
    ],
)
async def test_the_key_result_is_the_alerts_own_business(
    numbers: dict[UUID, int], failing: UUID | None, expected: str
) -> None:
    async def reupload(*, tenant_id: UUID, **_: Any) -> int:
        if tenant_id == failing:
            raise RuntimeError("meta down")
        return numbers[tenant_id]

    alerts = _Alerts(True)
    handler = flow_status_handler(
        resolve=_resolved,
        repo=_Repo({}),
        waba_tenants=lambda _: list(numbers),
        reupload_keys=reupload,
        alerts=alerts,
        read_status=_Meta(None),
    )
    with pytest.raises(RuntimeError, match="meta down") if failing else nullcontext():
        await handler(_event(KEY_ALERT))
    assert alerts.told == [expected]


async def test_a_slow_channel_is_cut_and_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow(_Alerts):
        def tell_team(self, alert: Any, *, key: str | None) -> bool:
            time.sleep(0.3)
            return True

    monkeypatch.setattr(flow_status, "TELL_TEAM_SECONDS", 0.05)
    handler = flow_status_handler(
        resolve=_resolved,
        repo=_Repo({}),
        waba_tenants=lambda _: [],
        reupload_keys=_Keys(),
        alerts=Slow(True),
        read_status=_Meta(None),
    )
    with pytest.raises(RuntimeError, match="did not take the alert"):
        await handler(_alert(event="ENDPOINT_AVAILABILITY", errors=None))


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (PhoneResolutionOutcome.ORPHAN, STATUS_ORPHAN),
        (PhoneResolutionOutcome.AMBIGUOUS, STATUS_AMBIGUOUS),
    ],
)
async def test_unresolved_waba_writes_nothing(outcome, expected) -> None:
    repo = _Repo({(TENANT, WABA, FLOW_ID): "PUBLISHED"})
    keys = _Keys()
    handler = flow_status_handler(
        resolve=lambda _: PhoneResolution(outcome=outcome),
        repo=repo,
        waba_tenants=lambda _: [],
        reupload_keys=keys,
        alerts=_Alerts(),
        read_status=_Meta(None),
    )
    assert (await handler(_event("whatsapp_flows_status_blocked_doc.json"))).status == expected
    assert (await handler(_event(KEY_ALERT))).status == STATUS_ORPHAN
    assert (repo.calls, keys.calls) == (0, [])


async def test_off_contract_is_dead_and_other_fields_unsupported() -> None:
    handler = flow_status_handler(
        resolve=_resolved,
        repo=_Repo({}),
        waba_tenants=lambda _: [TENANT],
        reupload_keys=_Keys(),
        alerts=_Alerts(),
        read_status=_Meta(None),
    )
    dead = await handler(_event("whatsapp_flows_status_blocked_doc.json", value={"x": 1}))
    assert (dead.status, dead.error) == (STATUS_DEAD, "contract_violation")
    no_ids = await handler(
        _event("whatsapp_flows_status_blocked_doc.json", value={"event": "FLOW_STATUS_CHANGE"})
    )
    assert no_ids.status == STATUS_DEAD
    other = _event("whatsapp_flows_status_blocked_doc.json")
    other = ClaimedEvent(**{**other.__dict__, "field": "account_update"})
    assert (await handler(other)).status == STATUS_UNSUPPORTED


def test_notice_only_while_slowed_or_blocked() -> None:
    throttled = flow_status_notice("THROTTLED", "Pedido")
    blocked = flow_status_notice("BLOCKED", "Pedido")
    assert throttled is not None and throttled.startswith("WhatsApp limitó tu formulario «Pedido»")
    assert blocked is not None and blocked.startswith("WhatsApp bloqueó tu formulario «Pedido»")
    # m-25362556 UX: the way to write to us is the screen's own button, not «por WhatsApp».
    assert blocked.endswith("Escríbenos y lo revisamos contigo.")
    for status in ("PUBLISHED", "DRAFT", "DEPRECATED"):
        assert flow_status_notice(status, "Pedido") is None
