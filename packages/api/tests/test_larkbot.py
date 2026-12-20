"""The Lark ticket bot (m-25369456), offline: `POST /api/lark/events` with encrypted,
signed bodies built here; Lark, Claude and Meegle are fakes."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi.testclient import TestClient

from qualify_api.http import lark_routes
from qualify_api.http.app import create_app
from qualify_api.larkbot.bot import (
    CARD_TTL_SECONDS,
    CREATING_TTL_SECONDS,
    HELP_TEXT,
    LarkTicketBot,
)
from qualify_api.larkbot.draft import (
    ClaudeTicketDrafter,
    DraftError,
    TicketDraft,
    issue_fields,
    parse_draft,
)
from qualify_api.larkbot.lark import LarkClient, decrypt, signature
from qualify_api.larkbot.settings import LarkBotNotConfigured, LarkBotSettings
from qualify_api.meegle.client import MeegleClient
from qualify_api.meegle.settings import MeegleSettings

KEY = "encrypt-key-test"
TOKEN = "verification-token"
TENANT = "tenant-af"
HERWIN = "7697105028321938981"
SETTINGS = LarkBotSettings(
    app_id="cli_test",
    app_secret="app-s3cret",
    verification_token=TOKEN,
    encrypt_key=KEY,
    reporter_user_key=HERWIN,
    base_url="https://lark.test",
)
DESCRIPTION = (
    "**Qué pasa**\nEl calendario no carga.\n\n**Criterios de aceptación**\n- [ ] Carga en móvil."
)
DRAFT = TicketDraft(
    title="Planificador: el calendario no carga",
    kind="Bug",
    areas=("UI",),
    priority="P1",
    description=DESCRIPTION,
)


def encrypt(clear: dict[str, Any]) -> bytes:
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    data = padder.update(json.dumps(clear).encode()) + padder.finalize()
    key = hashlib.sha256(KEY.encode()).digest()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(data) + encryptor.finalize()
    return json.dumps({"encrypt": base64.b64encode(iv + ciphertext).decode()}).encode()


class MemoryClaims:
    def __init__(self) -> None:
        self.keys: set[str] = set()
        self.ttls: dict[str, int] = {}

    def claim(self, key: str, ttl_seconds: int) -> bool:
        if key in self.keys:
            return False
        self.keys.add(key)
        self.ttls[key] = ttl_seconds
        return True

    def keep(self, key: str, ttl_seconds: int) -> None:
        self.ttls[key] = ttl_seconds

    def release(self, key: str) -> None:
        self.keys.discard(key)


class FakeLark:
    def __init__(self) -> None:
        self.replies: list[tuple[str, str, dict[str, Any]]] = []
        self.updates: list[tuple[str, dict[str, Any]]] = []

    def reply(self, message_id: str, msg_type: str, content: dict[str, Any]) -> str:
        self.replies.append((message_id, msg_type, content))
        return "om_card"

    def update_card(self, message_id: str, card: dict[str, Any]) -> None:
        self.updates.append((message_id, card))


class Harness:
    def __init__(self, *, create_fails: bool = False) -> None:
        self.lark = FakeLark()
        self.claims = MemoryClaims()
        self.drafted: list[str] = []
        self.created: list[TicketDraft] = []
        self.create_fails = create_fails

        class Drafter:
            def draft(inner, message: str) -> TicketDraft:  # noqa: N805
                self.drafted.append(message)
                return DRAFT

        def create_issue(draft: TicketDraft) -> int:
            if self.create_fails:
                raise RuntimeError("meegle down")
            self.created.append(draft)
            return 25400001

        bot = LarkTicketBot(
            SETTINGS,
            lark=self.lark,
            drafter=Drafter(),
            create_issue=create_issue,
            claims=self.claims,
        )
        app = create_app(configure_production=False)
        app.dependency_overrides[lark_routes.get_bot] = lambda: bot
        self.http = TestClient(app)

    def post(self, clear: dict[str, Any], *, signed: bool = True, body: bytes | None = None):  # noqa: ANN201
        raw = body if body is not None else encrypt(clear)
        headers = {"Content-Type": "application/json"}
        if signed:
            ts, nonce = "1766200000", "n0nce"
            headers |= {
                "X-Lark-Request-Timestamp": ts,
                "X-Lark-Request-Nonce": nonce,
                "X-Lark-Signature": signature(KEY, ts, nonce, raw),
            }
        return self.http.post("/api/lark/events", content=raw, headers=headers)


def message_event(
    event_id: str = "ev-1",
    *,
    text: str = "@_user_1 el calendario no carga en el celular",
    sender_type: str = "user",
    sender_tenant: str = TENANT,
) -> dict[str, Any]:
    return {
        "schema": "2.0",
        "header": {
            "event_id": event_id,
            "event_type": "im.message.receive_v1",
            "token": TOKEN,
            "tenant_key": TENANT,
        },
        "event": {
            "sender": {"sender_type": sender_type, "tenant_key": sender_tenant},
            "message": {
                "message_id": "om_user",
                "chat_type": "group",
                "message_type": "text",
                "content": json.dumps({"text": text}),
                "mentions": [{"key": "@_user_1", "name": "Tickets"}],
            },
        },
    }


def card_event(event_id: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": "2.0",
        "header": {
            "event_id": event_id,
            "event_type": "card.action.trigger",
            "token": TOKEN,
            "tenant_key": TENANT,
        },
        "event": {
            "operator": {"tenant_key": TENANT, "open_id": "ou_raul"},
            "action": {"value": value},
            "context": {"open_message_id": "om_card"},
        },
    }


CREATE = {"action": "create", "draft": DRAFT.as_value()}


def test_url_verification_answers_the_challenge() -> None:
    harness = Harness()
    clear = {"type": "url_verification", "challenge": "abc123", "token": TOKEN}
    response = harness.post(clear, signed=False)
    assert response.status_code == 200
    assert response.json() == {"challenge": "abc123"}
    bad = harness.post({**clear, "token": "nope"}, signed=False)
    assert bad.status_code == 401


def test_bad_signature_token_or_plain_body_is_401_and_does_nothing() -> None:
    harness = Harness()
    event = message_event()
    assert harness.post(event, signed=False).status_code == 401
    raw = encrypt(event)
    tampered = {
        "Content-Type": "application/json",
        "X-Lark-Request-Timestamp": "1",
        "X-Lark-Request-Nonce": "n",
        "X-Lark-Signature": "0" * 64,
    }
    resp = harness.http.post("/api/lark/events", content=raw, headers=tampered)
    assert resp.status_code == 401
    bad_token = message_event()
    bad_token["header"]["token"] = "nope"
    assert harness.post(bad_token).status_code == 401
    assert harness.post({}, body=json.dumps(event).encode()).status_code == 401
    assert harness.post({}, body=b"not json").status_code == 401
    assert harness.lark.replies == [] and harness.drafted == []


def test_a_message_gets_a_draft_card_and_a_redelivery_is_ignored() -> None:
    harness = Harness()
    assert harness.post(message_event()).status_code == 200
    assert harness.post(message_event()).status_code == 200  # same event_id
    assert harness.drafted == ["el calendario no carga en el celular"]
    [(message_id, msg_type, card)] = harness.lark.replies
    assert (message_id, msg_type) == ("om_user", "interactive")
    buttons = card["elements"][-1]["actions"]
    assert [b["value"]["action"] for b in buttons] == ["create", "discard"]
    assert parse_draft(buttons[0]["value"]["draft"]) == DRAFT
    assert card["config"]["update_multi"] is True


def test_bots_and_other_tenants_are_not_heard() -> None:
    harness = Harness()
    harness.post(message_event("ev-a", sender_type="app"))
    harness.post(message_event("ev-b", sender_tenant="tenant-other"))
    assert harness.drafted == [] and harness.lark.replies == []


def test_an_empty_message_gets_the_help_text() -> None:
    harness = Harness()
    harness.post(message_event(text="@_user_1 "))
    assert harness.drafted == []
    assert harness.lark.replies == [("om_user", "text", {"text": HELP_TEXT})]


def test_create_makes_exactly_one_issue_even_on_double_click() -> None:
    harness = Harness()
    first = harness.post(card_event("ev-c1", CREATE))
    second = harness.post(card_event("ev-c2", CREATE))
    assert first.status_code == second.status_code == 200
    assert first.json()["card"]["data"]["header"]["title"]["content"] == "Creando el ticket…"
    assert second.json()["toast"]["content"] == "Este borrador ya se creó o se descartó."
    assert harness.claims.ttls["larkbot:card:om_card"] == CARD_TTL_SECONDS
    assert harness.created == [DRAFT]
    [(message_id, card)] = harness.lark.updates
    assert message_id == "om_card"
    assert card["header"]["title"]["content"] == "Ticket creado: m-25400001"
    assert "https://project.larksuite.com/5h2wsx/issue/detail/25400001" in json.dumps(card)


def test_discard_creates_nothing_and_blocks_a_later_create() -> None:
    harness = Harness()
    response = harness.post(card_event("ev-d", {"action": "discard"}))
    assert response.json()["card"]["data"]["header"]["title"]["content"] == "Borrador descartado"
    harness.post(card_event("ev-d2", CREATE))
    assert harness.created == [] and harness.lark.updates == []


def test_a_failed_create_puts_the_buttons_back_for_a_retry() -> None:
    harness = Harness(create_fails=True)
    harness.post(card_event("ev-f1", CREATE))
    [(_, card)] = harness.lark.updates
    assert card["elements"][-1]["tag"] == "action"
    harness.create_fails = False
    harness.post(card_event("ev-f2", CREATE))
    assert harness.created == [DRAFT]


def test_a_card_click_from_another_tenant_is_refused() -> None:
    harness = Harness()
    event = card_event("ev-x", CREATE)
    event["event"]["operator"]["tenant_key"] = "tenant-other"
    assert harness.post(event).json()["toast"]["type"] == "error"
    assert harness.created == []


def test_parse_draft_enforces_the_format() -> None:
    ok = DRAFT.as_value()
    assert parse_draft({**ok, "priority": "P9", "areas": ["UI", "UI", "x"]}).priority == "P2"
    assert parse_draft({**ok, "areas": ["UI", "UI", "x"]}).areas == ("UI",)
    for broken in (
        {**ok, "title": "sin área"},
        {**ok, "kind": "Epic"},
        {**ok, "description": "**Qué pasa**\nalgo"},
    ):
        with pytest.raises(DraftError):
            parse_draft(broken)


def test_issue_fields_carry_reporter_priority_and_tags() -> None:
    pairs = {p["field_key"]: p["field_value"] for p in issue_fields(DRAFT, HERWIN)}
    assert pairs["priority"] == {"value": "1", "label": "P1"}
    assert pairs["tags"] == [
        {"value": "pcbvjwpb0", "label": "Bug"},
        {"value": "vhm8_ftor", "label": "UI"},
    ]
    assert pairs["role_owners"] == [{"role": "reporter", "owners": [HERWIN]}]
    assert pairs["description"] == DESCRIPTION
    assert "operator" not in json.dumps(pairs)  # no Assignee: Backlog


def test_meegle_create_workitem_posts_template_and_name() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("plugin_token"):
            return httpx.Response(200, json={"data": {"token": "t", "expire_time": 7200}})
        return httpx.Response(200, json={"err_code": 0, "data": 25400001})

    meegle = MeegleClient(
        MeegleSettings("https://m.test", "p", "s", "cb", "proj", "alta", "u-bot"),
        transport=httpx.MockTransport(handler),
    )
    work_item_id = meegle.create_workitem(
        work_item_type="issue",
        template_id=617474,
        name=DRAFT.title,
        field_value_pairs=issue_fields(DRAFT, HERWIN),
    )
    assert work_item_id == 25400001
    body = json.loads(seen[-1].content)
    assert seen[-1].url.path == "/open_api/proj/work_item/create"
    assert body["work_item_type_key"] == "issue" and body["template_id"] == 617474
    assert body["name"] == DRAFT.title


def test_claude_drafter_parses_the_tool_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = SimpleNamespace(type="tool_use", name="proponer_ticket", input=DRAFT.as_value())
    usage = SimpleNamespace(
        input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    response = SimpleNamespace(
        id="msg_1", usage=usage, model="claude-sonnet-5-5", stop_reason="end_turn", content=[answer]
    )
    calls: list[dict[str, Any]] = []

    class Messages:
        def create(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            return response

    client = SimpleNamespace(messages=Messages())
    monkeypatch.setenv("QUALIFY_ANTHROPIC_API_KEY", "test-key")
    drafter = ClaudeTicketDrafter(client_factory=lambda _key: client)
    assert drafter.draft("el calendario no carga") == DRAFT
    assert "Criterios de aceptación" in calls[0]["system"][0]["text"]


def test_lark_client_replies_with_a_tenant_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "t-1", "expire": 7200}
            )
        return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_new"}})

    lark = LarkClient(SETTINGS, transport=httpx.MockTransport(handler))
    assert lark.reply("om_user", "text", {"text": "hola"}) == "om_new"
    lark.update_card("om_new", {"elements": []})
    assert [r.url.path for r in seen] == [
        "/open-apis/auth/v3/tenant_access_token/internal",
        "/open-apis/im/v1/messages/om_user/reply",
        "/open-apis/im/v1/messages/om_new",
    ]
    assert seen[1].headers["Authorization"] == "Bearer t-1"
    assert json.loads(json.loads(seen[1].content)["content"]) == {"text": "hola"}


def test_decrypt_round_trips_and_settings_stay_off_until_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear = {"a": "ñ"}
    assert json.loads(decrypt(KEY, json.loads(encrypt(clear))["encrypt"])) == clear
    monkeypatch.delenv("QUALIFY_LARK_BOT_APP_ID", raising=False)
    with pytest.raises(LarkBotNotConfigured):
        LarkBotSettings.from_env()
    assert "app-s3cret" not in repr(SETTINGS)


def test_the_default_dependency_refuses_until_wired() -> None:
    http = TestClient(create_app(configure_production=False), raise_server_exceptions=False)
    assert http.post("/api/lark/events", content=b"{}").status_code == 500


def test_a_lost_create_job_only_holds_the_card_for_a_few_minutes() -> None:
    claims = MemoryClaims()
    bot = LarkTicketBot(
        SETTINGS, lark=FakeLark(), drafter=None, create_issue=lambda d: 1, claims=claims
    )  # type: ignore[arg-type]
    raw = encrypt(card_event("ev-l", CREATE))
    headers = {
        "x-lark-request-timestamp": "1",
        "x-lark-request-nonce": "n",
        "x-lark-signature": signature(KEY, "1", "n", raw),
    }
    outcome = bot.handle(raw, headers)
    assert outcome.job is not None  # the job is never run: the process "restarted"
    assert claims.ttls["larkbot:card:om_card"] == CREATING_TTL_SECONDS
