"""m-25379655: Meta's endpoint alerts against Postgres — once per incident, retried when Lark
fails, one business at a time, and the menu editor's notice."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.webhooks.repository import STATUS_PROCESSED, ClaimedEvent
from qualify_api.whatsapp.flow_alerts import OWNER_NOTICE, FlowAlerts, live_form_notice
from qualify_api.whatsapp.flow_status import flow_status_handler
from qualify_api.whatsapp.flows import FlowRecord

from .test_whatsapp_flow_live_db import LiveWorld, world  # noqa: F401
from .test_whatsapp_order_form_db import OTHER_TENANT, _secret  # noqa: F401

pytestmark = pytest.mark.db


class Lark:
    def __init__(self) -> None:
        self.up = True
        self.sent: list[str] = []

    def send(self, message: str) -> bool:
        if self.up:
            self.sent.append(message)
        return self.up


async def _no_keys(**_: Any) -> int:
    return 0


def _handler(lark: Lark | None) -> Any:
    return flow_status_handler(
        resolve=lambda _: pytest.fail("alerts resolve by Flow"),
        repo=None,  # type: ignore[arg-type]
        waba_tenants=lambda _: [uuid4()],
        reupload_keys=_no_keys,
        alerts=FlowAlerts(channel=lambda: lark),
        read_status=None,  # type: ignore[arg-type]
    )


def _alert(flow: FlowRecord, rate: float, *, ago: int = 0, **value: Any) -> ClaimedEvent:
    return ClaimedEvent(
        id=uuid4(),
        delivery_id=None,
        object="whatsapp_business_account",
        entry_id=flow.waba_id,
        field="flows",
        value={
            "event": "ENDPOINT_ERROR_RATE",
            "flow_id": flow.meta_flow_id,
            "error_rate": rate,
            "threshold": rate,
            "alert_state": "ACTIVATED",
            **value,
        },
        attempts=1,
        entry_time=int(time.time()) - ago,
    )


def _stored(tenant: UUID, flow: FlowRecord) -> int:
    with tenant_session(tenant) as session:
        return session.execute(
            text("SELECT count(*) FROM whatsapp_flow_alerts WHERE flow_id = :f"), {"f": flow.id}
        ).scalar_one()


async def test_five_percent_is_stored_and_ten_tells_the_team_and_the_owner_once(
    world: LiveWorld,  # noqa: F811
) -> None:
    live = await _live(world)
    lark = Lark()
    handler = _handler(lark)

    assert (await handler(_alert(live, 5, ago=50))).status == STATUS_PROCESSED
    assert (_stored(world.tenant, live), lark.sent) == (1, [])
    assert live_form_notice(world.tenant, world.phone) == ""

    ten = _alert(live, 10, ago=40)
    await handler(ten)
    await handler(ten)  # the queue replays it
    await handler(_alert(live, 10, ago=30))  # Meta repeats it
    assert len(lark.sent) == 1 and str(world.tenant) in lark.sent[0]
    assert "El dueño ve un aviso en su menú." in lark.sent[0]
    assert _stored(world.tenant, live) == 3
    assert live_form_notice(world.tenant, world.phone) == OWNER_NOTICE

    await handler(_alert(live, 50, ago=20))  # worse: said again
    assert len(lark.sent) == 2
    await handler(_alert(live, 50, ago=10, alert_state="DEACTIVATED"))
    assert live_form_notice(world.tenant, world.phone) == OWNER_NOTICE  # still over 10 %
    await handler(_alert(live, 10, alert_state="DEACTIVATED"))
    assert live_form_notice(world.tenant, world.phone) == ""
    assert len(lark.sent) == 2


async def test_slowness_is_for_the_team_and_a_key_alert_is_told_at_any_rate(
    world: LiveWorld,  # noqa: F811
) -> None:
    live = await _live(world)
    lark = Lark()
    handler = _handler(lark)
    slow = {"event": "ENDPOINT_LATENCY", "error_rate": None, "p90_latency": 5200}
    await handler(_alert(live, 5000, **slow))
    key = {"event": "CLIENT_ERROR_RATE", "errors": [{"error_type": "PUBLIC_KEY_MISSING"}]}
    await handler(_alert(live, 5, **key))
    await handler(_alert(live, 5, **key))
    assert ["5.200 ms" in m for m in lark.sent] == [True, False]
    assert "No encontramos ninguna clave" in lark.sent[1]
    assert not any("El dueño ve" in m for m in lark.sent)
    assert live_form_notice(world.tenant, world.phone) == ""


async def test_a_lark_failure_keeps_the_alert_and_the_retry_sends_it(
    world: LiveWorld,  # noqa: F811
) -> None:
    live = await _live(world)
    lark = Lark()
    lark.up = False
    event = _alert(live, 10)
    with pytest.raises(RuntimeError):
        await _handler(lark)(event)
    assert _stored(world.tenant, live) == 1
    assert live_form_notice(world.tenant, world.phone) == OWNER_NOTICE
    lark.up = True
    assert (await _handler(lark)(event)).status == STATUS_PROCESSED
    assert len(lark.sent) == 1 and _stored(world.tenant, live) == 1
    # Without a channel nothing is retried.
    assert (await _handler(None)(_alert(live, 50))).status == STATUS_PROCESSED


async def test_going_back_under_fifty_does_not_end_an_outage_over_ten(
    world: LiveWorld,  # noqa: F811
) -> None:
    live = await _live(world)
    lark = Lark()
    handler = _handler(lark)
    # Meta reports each threshold crossed with the same rate.
    for threshold in (5, 10, 50):
        await handler(_alert(live, 66, ago=60, threshold=threshold))
    assert len(lark.sent) == 1
    for threshold, notice in ((50, OWNER_NOTICE), (10, "")):
        await handler(
            _alert(live, 0, ago=threshold, threshold=threshold, alert_state="DEACTIVATED")
        )
        assert live_form_notice(world.tenant, world.phone) == notice, threshold


async def test_a_new_outage_after_a_recovery_is_told_and_a_recovered_one_is_not(
    world: LiveWorld,  # noqa: F811
) -> None:
    live = await _live(world)
    lark = Lark()
    await _handler(lark)(_alert(live, 10, ago=50))
    await _handler(lark)(_alert(live, 10, ago=40, alert_state="DEACTIVATED"))
    lark.up = False
    second = _alert(live, 10, ago=30)
    with pytest.raises(RuntimeError):
        await _handler(lark)(second)  # a new incident, well within the quiet hours
    lark.up = True
    await _handler(lark)(second)
    assert len(lark.sent) == 2

    lark.up = False
    third = _alert(live, 50, ago=20)
    with pytest.raises(RuntimeError):
        await _handler(lark)(third)
    everything = _alert(live, 0, ago=10, threshold=None, alert_state="DEACTIVATED")
    await _handler(lark)(everything)
    lark.up = True
    assert (await _handler(lark)(third)).status == STATUS_PROCESSED
    assert len(lark.sent) == 2  # it was over before it could be told
    assert live_form_notice(world.tenant, world.phone) == ""


async def test_a_key_problem_that_is_over_is_not_told_late_and_a_second_one_is(
    world: LiveWorld,  # noqa: F811
) -> None:
    live = await _live(world)
    lark = Lark()
    lark.up = False
    kind = {"event": "CLIENT_ERROR_RATE"}
    key = {**kind, "errors": [{"error_type": "PUBLIC_KEY_MISSING"}]}
    first = _alert(live, 5, ago=50, **key)
    with pytest.raises(RuntimeError):
        await _handler(lark)(first)
    over = _alert(live, 5, ago=40, alert_state="DEACTIVATED", **kind)
    await _handler(lark)(over)
    lark.up = True
    await _handler(lark)(first)
    assert lark.sent == []
    for ago, value in ((30, key), (20, {**kind, "alert_state": "DEACTIVATED"}), (10, key)):
        await _handler(lark)(_alert(live, 5, ago=ago, **value))
    assert len(lark.sent) == 2
    await _handler(lark)(_alert(live, 50, **kind))  # not about the key: still only a log line
    assert len(lark.sent) == 2 and _stored(world.tenant, live) == 5


async def test_an_alert_stays_in_its_business(world: LiveWorld) -> None:  # noqa: F811
    live = await _live(world)
    lark = Lark()
    handler = _handler(lark)
    await handler(_alert(live, 10))
    assert _stored(OTHER_TENANT, live) == 0
    assert live_form_notice(OTHER_TENANT, world.phone) is None
    # A Flow id under another WABA, or an unknown one, matches no business.
    elsewhere = _alert(live, 50)
    await handler(ClaimedEvent(**{**elsewhere.__dict__, "entry_id": "another-waba"}))
    await handler(_alert(live, 50, flow_id="unknown"))
    assert _stored(world.tenant, live) == 1 and len(lark.sent) == 1


async def test_a_blocked_fixed_form_says_nothing_while_live_works(
    world: LiveWorld,  # noqa: F811
) -> None:
    fixed = world.fixed()
    assert live_form_notice(world.tenant, world.phone) is None  # the fixed one's notice applies
    live = await _live(world)
    world.status_of(fixed, "BLOCKED")
    assert live_form_notice(world.tenant, world.phone) == ""
    world.status_of(live, "THROTTLED")
    limited = live_form_notice(world.tenant, world.phone)
    assert limited is not None and limited.startswith("WhatsApp limitó tu formulario de pedido:")
    await _handler(Lark())(_alert(live, 10))
    assert live_form_notice(world.tenant, world.phone) == OWNER_NOTICE  # the more useful one
    world.status_of(live, "BLOCKED")
    assert live_form_notice(world.tenant, world.phone) is None


async def _live(world: LiveWorld) -> FlowRecord:  # noqa: F811
    import asyncio

    return await asyncio.to_thread(world.go_live)  # it runs its own event loop
