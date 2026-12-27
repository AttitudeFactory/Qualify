"""m-25379650: Flows endpoint crypto and the E-0 probe, offline. The test plays Meta's
client as the docs describe it — no live fixture yet."""

from __future__ import annotations

import base64
import hmac
import json
import os
import threading
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from qualify_api.whatsapp import flow_probe
from qualify_api.whatsapp.flow_crypto import FlowDecryptError, decrypt_request

SECRET = "test-app-secret"
CURRENT = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PREVIOUS = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _encrypt(
    payload: dict[str, Any], key: rsa.RSAPrivateKey = CURRENT
) -> tuple[dict[str, str], bytes, bytes]:
    aes_key, iv = os.urandom(16), os.urandom(16)
    oaep = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
    body = {
        "encrypted_flow_data": _b64(
            AESGCM(aes_key).encrypt(iv, json.dumps(payload).encode(), None)
        ),
        "encrypted_aes_key": _b64(key.public_key().encrypt(aes_key, oaep)),
        "initial_vector": _b64(iv),
    }
    return body, aes_key, iv


def test_decrypts_with_current_or_previous_key() -> None:
    for index, key in enumerate((CURRENT, PREVIOUS)):
        body, aes_key, iv = _encrypt({"action": "ping"}, key)
        request = decrypt_request(body, [CURRENT, PREVIOUS])
        assert (request.payload, request.aes_key, request.iv) == ({"action": "ping"}, aes_key, iv)
        assert request.key_index == index


def test_cannot_decrypt_is_one_typed_error() -> None:
    body = _encrypt({"action": "ping"})[0]
    data = bytearray(base64.b64decode(body["encrypted_flow_data"]))
    data[0] ^= 1
    for bad, keys in (
        (body, [PREVIOUS]),
        (body, []),
        ({**body, "encrypted_flow_data": _b64(bytes(data))}, [CURRENT]),
        ({**body, "initial_vector": "%%%"}, [CURRENT]),
        ({"initial_vector": body["initial_vector"]}, [CURRENT]),
        ([], [CURRENT]),
    ):
        with pytest.raises(FlowDecryptError):
            decrypt_request(bad, keys)


@pytest.fixture
def server(tmp_path: Path) -> Iterator[flow_probe.ProbeServer]:
    server = flow_probe.ProbeServer(
        ("127.0.0.1", 0), keys=[("current", CURRENT)], app_secret=SECRET, out=tmp_path
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _post(server: flow_probe.ProbeServer, raw: bytes, secret: str = SECRET) -> httpx.Response:
    signature = "sha256=" + hmac.new(secret.encode(), raw, sha256).hexdigest()
    return httpx.post(
        f"http://127.0.0.1:{server.server_port}/n1",
        content=raw,
        headers={"X-Hub-Signature-256": signature},
        trust_env=False,
    )


def _exchange(server: flow_probe.ProbeServer, payload: dict[str, Any]) -> dict[str, Any]:
    body, aes_key, iv = _encrypt(payload)
    response = _post(server, json.dumps(body).encode())
    assert response.status_code == 200
    flipped = bytes(b ^ 0xFF for b in iv)
    return json.loads(AESGCM(aes_key).decrypt(flipped, base64.b64decode(response.text), None))


def test_probe_answers_the_whole_flow_and_redacts(server: flow_probe.ProbeServer) -> None:
    base = {"version": "3.0", "flow_token": "secret-token"}
    assert _exchange(server, {"version": "3.0", "action": "ping"}) == {"data": {"status": "active"}}
    assert _exchange(server, {**base, "action": "INIT"})["screen"] == "PRODUCTS"
    step = {**base, "action": "data_exchange", "screen": "PRODUCTS"}
    confirm = _exchange(server, {**step, "data": {"product": "jugo_prueba", "name": "Ana Paz"}})
    assert confirm["screen"] == "CONFIRM"
    done = _exchange(server, {**step, "screen": "CONFIRM", "data": confirm["data"]})
    assert done["screen"] == "SUCCESS"
    assert done["data"]["extension_message_response"]["params"]["flow_token"] == "secret-token"
    assert _exchange(server, {**base, "action": "data_exchange", "data": {"error": "x"}}) == {
        "data": {"acknowledged": True}
    }

    captures = [p.read_text(encoding="utf-8") for p in sorted(server.out.glob("*.json"))]
    assert len(captures) == 5
    # With a space: captures keep the encrypted base64, which can contain "Ana" by chance.
    assert all("secret-token" not in text and "Ana Paz" not in text for text in captures)
    assert json.loads(captures[2])["request"]["data"]["product"] == "jugo_prueba"
    assert json.loads(captures[2])["key"] == "current"


def test_probe_rejects_bad_signature_and_undecryptable(server: flow_probe.ProbeServer) -> None:
    raw = json.dumps(_encrypt({"action": "ping"}, PREVIOUS)[0]).encode()
    assert _post(server, raw, secret="other").status_code == 432
    assert _post(server, raw).status_code == 421
    assert _post(server, b"not json").status_code == 421
    captures = [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted(server.out.glob("*.json"))
    ]
    assert [c.get("stage") for c in captures] == [None, "rsa", "body"]
    assert captures[1]["lengths"] == {"encrypted_aes_key": 256, "iv": 16}
    assert captures[1]["envelope"] == json.loads(raw)


def test_redaction_bounds_the_values_it_keeps() -> None:
    kept = flow_probe.redact_request(
        {"data": {"product": "Ana Perez", "status": "x" * 65, "error_message": "y" * 201}}
    )
    assert kept["data"] == dict.fromkeys(("product", "status", "error_message"), "<redacted:str>")


def test_keygen_never_overwrites(tmp_path: Path) -> None:
    assert flow_probe.main(["keygen", "--out", str(tmp_path)]) == 0
    flow_probe.load_key(tmp_path / "private.pem")
    assert flow_probe.main(["keygen", "--out", str(tmp_path)]) == 2


def test_meta_commands_only_touch_test_numbers_and_never_print_the_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    calls: list[tuple[str, dict[str, str] | None]] = []

    async def fake(path: str, token: str, data: dict[str, str] | None = None) -> httpx.Response:
        calls.append((path, data))
        if path.startswith(f"{flow_probe.TEST_WABA_ID}/phone_numbers"):
            if "?after=c1" in path:
                return httpx.Response(200, json={"data": [{"id": "42"}]})
            paging = {"next": "https://unused", "cursors": {"after": "c1"}}
            first = {"data": [{"id": "1393787420477981"}], "paging": paging}
            return httpx.Response(200, json=first)
        return httpx.Response(
            200,
            json={
                "business_public_key_signature_status": "VALID",
                "success": True,
            },
        )

    monkeypatch.setattr(flow_probe, "_graph_call", fake)
    monkeypatch.setenv("QUALIFY_WA_SYSTEM_USER_TOKEN", "tok-123")
    test_id = "1393787420477981"
    public_key = tmp_path / "public.pem"
    public_key.write_text("-----BEGIN PUBLIC KEY-----\n", encoding="ascii")
    refused = (
        ["key-status", "--phone-number-id", test_id],  # no --confirm
        ["key-status", "--phone-number-id", "42", "--confirm"],
        ["upload-key", "--phone-number-id", "42", "--confirm", "--public-key", str(public_key)],
        ["key-status", "--phone-number-id", "42", "--confirm",
         "--second-test-phone-number-id", "43"],
    )  # fmt: skip
    for argv in refused:
        assert flow_probe.main(argv) == 2
    assert calls == []

    second = ["key-status", "--phone-number-id", "42", "--confirm"]
    assert flow_probe.main([*second, "--second-test-phone-number-id", "42"]) == 0
    calls.clear()
    argv = ["upload-key", "--phone-number-id", test_id, "--confirm", "--public-key"]
    assert flow_probe.main([*argv, str(public_key)]) == 0
    assert [(path.split("?")[0], data is None) for path, data in calls] == [
        (f"{flow_probe.TEST_WABA_ID}/phone_numbers", True),
        (f"{test_id}/whatsapp_business_encryption", False),
    ]
    printed = capsys.readouterr()
    assert "signature_status=VALID" in printed.out
    assert "uploaded: success=True" in printed.out
    assert "tok-123" not in printed.out + printed.err


@pytest.mark.parametrize("status", [200, 500])
def test_no_upload_unless_the_test_waba_lists_the_number(
    status: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, dict[str, str] | None]] = []

    async def fake(path: str, token: str, data: dict[str, str] | None = None) -> httpx.Response:
        calls.append((path, data))
        return httpx.Response(status, json={"data": [{"id": "1393787420477981"}]})

    monkeypatch.setattr(flow_probe, "_graph_call", fake)
    monkeypatch.setenv("QUALIFY_WA_SYSTEM_USER_TOKEN", "tok-123")
    public_key = tmp_path / "public.pem"
    public_key.write_text("-----BEGIN PUBLIC KEY-----\n", encoding="ascii")
    argv = ["upload-key", "--phone-number-id", "42", "--second-test-phone-number-id", "42"]
    assert flow_probe.main([*argv, "--confirm", "--public-key", str(public_key)]) == 2
    assert calls == [(f"{flow_probe.TEST_WABA_ID}/phone_numbers", None)]


def test_probe_flow_json_matches_the_probe_answers() -> None:
    path = Path(flow_probe.__file__).with_name("flow_probe_flow.json")
    flow = json.loads(path.read_text(encoding="utf-8"))
    screens = {screen["id"]: screen for screen in flow["screens"]}
    assert set(screens) == set(flow["routing_model"]) == {"PRODUCTS", "CONFIRM"}
    confirm = flow_probe.answer(
        {"action": "data_exchange", "screen": "PRODUCTS", "data": {"product": "arepa_prueba"}}
    )
    assert set(confirm["data"]) == set(screens["CONFIRM"]["data"])


async def test_probe_calls_the_version_the_app_uses(monkeypatch: pytest.MonkeyPatch) -> None:
    urls: list[str] = []

    async def get(self: object, url: str) -> httpx.Response:
        urls.append(url)
        return httpx.Response(200)

    monkeypatch.setattr(flow_probe._InjectedAuthClient, "get", get)
    monkeypatch.delenv("QUALIFY_GRAPH_BASE_URL", raising=False)
    monkeypatch.delenv("QUALIFY_META_API_VERSION", raising=False)
    await flow_probe._graph_call("1", "t")
    monkeypatch.setenv("QUALIFY_META_API_VERSION", "v99.0")
    await flow_probe._graph_call("1", "t")
    assert urls == ["https://graph.facebook.com/v26.0/1", "https://graph.facebook.com/v99.0/1"]
