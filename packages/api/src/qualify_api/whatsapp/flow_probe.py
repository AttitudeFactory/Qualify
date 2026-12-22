"""E-0 (m-25379650): live probe of the Flows data endpoint, TEST WABA only.

    just wa-flow-probe keygen
    just wa-flow-probe serve [--key PEM ...] [--delay 12 --delay-on data_exchange]
    just wa-flow-probe upload-key --phone-number-id <id> --confirm
    just wa-flow-probe key-status --phone-number-id <id> --confirm
    (a second test number also needs --second-test-phone-number-id <the same id>)

DEV ONLY. `serve` answers the two-screen Flow of `flow_probe_flow.json` with invented
products and writes each decrypted request, redacted, to the output folder. It needs
`QUALIFY_META_APP_SECRET` (the test app's). `upload-key` and `key-status` call real Meta:
they read `QUALIFY_WA_SYSTEM_USER_TOKEN`, never print it, and need `--confirm`.
Run guide: `docs/guia-prueba-viva-flows-endpoint.md`.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import os
import re
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Final

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from qualify_api.config import MetaOAuthSettings
from qualify_api.connections.resolver import _InjectedAuthClient
from qualify_api.mentions.signature import verify_signature
from qualify_api.whatsapp.flow_crypto import FlowDecryptError, decrypt_request, encrypt_response

#: Gitignored: throwaway keys and captures.
DEFAULT_DIR: Final = Path(".flow-probe")
#: The test WABA and its test number (`docs/plan-modulo-whatsapp-cloud-api.md` §10).
TEST_WABA_ID: Final = "2338576026889338"
TEST_PHONE_NUMBER_ID: Final = "1393787420477981"
#: For the probe's Meta calls only; the app's own client keeps `QUALIFY_META_API_VERSION`.
GRAPH_VERSION: Final = "v26.0"
PRODUCTS: Final = [
    {"id": "arepa_prueba", "title": "Arepa de prueba"},
    {"id": "jugo_prueba", "title": "Jugo de prueba"},
]
MAX_BODY_BYTES: Final = 1_000_000
_TOKEN_ENV: Final = "QUALIFY_WA_SYSTEM_USER_TOKEN"
_SECRET_ENV: Final = "QUALIFY_META_APP_SECRET"
#: Request values kept in captures; every other value is redacted (allowlist, not denylist).
_SAFE_KEYS: Final = frozenset({"version", "action", "screen", "status", "error", "error_message"})


def redact_request(value: Any, key: str = "") -> Any:
    """Keep the shape and the names; a value survives only as a short string under a
    `_SAFE_KEYS` name, or as one of our own product ids."""
    if isinstance(value, dict):
        return {k: redact_request(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_request(v, key) for v in value]
    if isinstance(value, str):
        limit = 200 if key == "error_message" else 64
        if key in _SAFE_KEYS and len(value) <= limit:
            return value
        if key == "product" and any(p["id"] == value for p in PRODUCTS):
            return value
    return f"<redacted:{type(value).__name__}>"


def _redact_token(value: Any) -> Any:
    """For our own answers: invented data, except the `flow_token` they echo."""
    if isinstance(value, dict):
        return {
            k: "<redacted:str>" if k == "flow_token" else _redact_token(v) for k, v in value.items()
        }
    return value


def answer(payload: dict[str, Any]) -> dict[str, Any]:
    """The fixed two-screen Flow. ValueError for an action it does not know."""
    action = payload.get("action")
    if action == "ping":
        return {"data": {"status": "active"}}
    data = payload.get("data")
    data = data if isinstance(data, dict) else {}
    if "error" in data:  # Meta's error notification about an earlier answer.
        return {"data": {"acknowledged": True}}
    if action in ("INIT", "BACK"):
        return {"screen": "PRODUCTS", "data": {"products": PRODUCTS}}
    if action != "data_exchange":
        raise ValueError("unknown action")
    product = next((p for p in PRODUCTS if p["id"] == data.get("product")), PRODUCTS[0])
    if payload.get("screen") == "PRODUCTS":
        return {
            "screen": "CONFIRM",
            "data": {"product": product["id"], "summary": product["title"]},
        }
    params = {"flow_token": payload.get("flow_token", ""), "product": product["id"]}
    return {"screen": "SUCCESS", "data": {"extension_message_response": {"params": params}}}


class ProbeServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        *,
        keys: Sequence[tuple[str, rsa.RSAPrivateKey]],
        app_secret: str,
        out: Path,
        delay: float = 0.0,
        delay_on: str = "data_exchange",
    ) -> None:
        super().__init__(address, _Handler)
        self.key_names = [name for name, _ in keys]
        self.keys = [key for _, key in keys]
        self.app_secret = app_secret
        self.out = out
        self.delay = delay
        self.delay_on = delay_on
        self.sequence = itertools.count(1)

    def record(self, label: str, entry: dict[str, Any]) -> None:
        arrived = datetime.now(UTC)
        label = re.sub(r"[^A-Za-z_]", "", label)[:30] or "unknown"
        name = f"{arrived:%Y%m%dT%H%M%S%f}-{next(self.sequence):04d}-{label}.json"
        self.out.mkdir(parents=True, exist_ok=True)
        entry = {"arrived_at": arrived.isoformat(), **entry}
        (self.out / name).write_text(
            json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"{arrived.isoformat()} {label} status={entry['status']} path={entry['path']}")


class _Handler(BaseHTTPRequestHandler):
    server: ProbeServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 — stdlib signature
        pass  # `record` prints one line per request.

    def _send(self, status: int, text: str = "") -> None:
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 — stdlib name
        server = self.server
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY_BYTES:
            self._send(413)
            return
        raw = self.rfile.read(length)
        path = self.path
        if not verify_signature(
            body=raw,
            signature_header=self.headers.get("X-Hub-Signature-256"),
            app_secret=server.app_secret,
        ):
            server.record("bad_signature", {"path": path, "status": 432})
            self._send(432)
            return
        envelope: Any = None
        try:
            envelope = json.loads(raw)
            request = decrypt_request(envelope, server.keys)
        except (ValueError, FlowDecryptError) as exc:
            failure = {
                "path": path,
                "status": 421,
                "stage": getattr(exc, "stage", "body"),
                "lengths": getattr(exc, "lengths", {}),
                "envelope": envelope,
            }
            server.record("undecryptable", failure)
            self._send(421)
            return
        action = str(request.payload.get("action"))
        entry: dict[str, Any] = {
            "path": path,
            "key": server.key_names[request.key_index],
            "request": redact_request(request.payload),
            # Unredacted but encrypted to the throwaway key: raw material for E-3 fixtures.
            "envelope": envelope,
        }
        try:
            response = answer(request.payload)
        except ValueError:
            server.record(action, {**entry, "status": 400})
            self._send(400)
            return
        delay = server.delay if action == server.delay_on else 0.0
        # Recorded before the delay: the time is the arrival, whatever the phone does next.
        server.record(
            action,
            {**entry, "status": 200, "delay_s": delay, "response": _redact_token(response)},
        )
        time.sleep(delay)
        self._send(200, encrypt_response(response, request.aes_key, request.iv))


def load_key(path: Path) -> rsa.RSAPrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError(f"{path} is not an RSA private key")
    return key


def keygen(out: Path) -> Path:
    """Write a throwaway RSA 2048 pair; never overwrites. Returns the public key path."""
    out.mkdir(parents=True, exist_ok=True)
    private_path, public_path = out / "private.pem", out / "public.pem"
    if private_path.exists() or public_path.exists():
        raise FileExistsError(f"{out} already holds a key pair")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    private_path.chmod(0o600)
    public_path.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return public_path


async def _graph_call(path: str, token: str, data: dict[str, str] | None = None) -> httpx.Response:
    """GET `path`, or POST `data` to it, on `GRAPH_VERSION`."""
    graph = _InjectedAuthClient(token, scheme="Bearer")
    base = MetaOAuthSettings.from_env().graph_base_url.rstrip("/")
    url = f"{base}/{GRAPH_VERSION}/{path}"
    try:
        if data is None:
            return await graph.get(url)
        return await graph.post(url, data=data)
    finally:
        await graph.aclose()


def _meta_request(
    path: str, token: str, data: dict[str, str] | None = None
) -> dict[str, Any] | None:
    """The JSON of a 200, else None after printing codes only (never the body or token)."""
    try:
        response = asyncio.run(_graph_call(path, token, data))
    except httpx.TransportError:
        print("transport failure calling Meta", file=sys.stderr)
        return None
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200:
        error = body.get("error") or {}
        print(
            f"meta error: status={response.status_code} code={error.get('code')} "
            f"subcode={error.get('error_subcode')}",
            file=sys.stderr,
        )
        return None
    return body


def _in_test_waba(phone_number_id: str, token: str) -> bool:
    """True only if Meta lists the id under `TEST_WABA_ID`; a failed GET is a no."""
    path = f"{TEST_WABA_ID}/phone_numbers"
    after = ""
    while True:
        page = _meta_request(path + after, token)
        if page is None:
            return False
        if any(number.get("id") == phone_number_id for number in page.get("data", [])):
            return True
        paging = page.get("paging") or {}
        if not paging.get("next"):
            return False
        # The cursor, not `next`: that URL can carry the token.
        after = f"?after={paging['cursors']['after']}"


def _meta_command(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("this calls real Meta: repeat with --confirm", file=sys.stderr)
        return 2
    if args.phone_number_id not in (TEST_PHONE_NUMBER_ID, args.second_test_phone_number_id):
        print(
            f"{args.phone_number_id} is not the test number: refused. A second TEST number needs "
            "--second-test-phone-number-id with the same id",
            file=sys.stderr,
        )
        return 2
    token = os.environ.get(_TOKEN_ENV)
    if not token:
        print(f"set {_TOKEN_ENV} in the environment", file=sys.stderr)
        return 2
    public_key = None
    if args.command == "upload-key":
        public_key = args.public_key.read_text(encoding="ascii")
        if "BEGIN PUBLIC KEY" not in public_key:
            print(f"{args.public_key} is not a PEM public key", file=sys.stderr)
            return 2
    if not _in_test_waba(args.phone_number_id, token):
        print(
            f"{args.phone_number_id} is not listed in the test WABA {TEST_WABA_ID}: refused",
            file=sys.stderr,
        )
        return 2
    path = f"{args.phone_number_id}/whatsapp_business_encryption"
    if public_key is not None:
        number = _meta_request(
            f"{args.phone_number_id}?fields=display_phone_number,verified_name", token
        )
        if number is None:
            return 1
        print(
            f"number: {number.get('display_phone_number')} "
            f"verified_name={number.get('verified_name')!r}"
        )
        body = _meta_request(path, token, {"business_public_key": public_key})
        if body is None:
            return 1
        print(f"uploaded: success={body.get('success')}")
        return 0
    body = _meta_request(path, token)
    if body is None:
        return 1
    # The docs show the fields at the top level; a `data` list is accepted too.
    row = (body.get("data") or [body])[0]
    print(f"business_public_key_signature_status={row.get('business_public_key_signature_status')}")
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="qualify_api.whatsapp.flow_probe", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("keygen", help="write a throwaway key pair")
    gen.add_argument("--out", type=Path, default=DEFAULT_DIR / "key")
    serve = commands.add_parser("serve", help="local endpoint")
    serve.add_argument(
        "--key",
        type=Path,
        action="append",
        help="private key PEM; repeat for several candidates (default: the keygen one)",
    )
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument("--out", type=Path, default=DEFAULT_DIR / "captures")
    serve.add_argument("--delay", type=float, default=0.0, help="seconds before answering")
    serve.add_argument("--delay-on", choices=("INIT", "data_exchange"), default="data_exchange")
    for name in ("upload-key", "key-status"):
        meta = commands.add_parser(name, help="calls real Meta")
        meta.add_argument("--phone-number-id", required=True)
        meta.add_argument("--confirm", action="store_true")
        meta.add_argument("--second-test-phone-number-id")
        if name == "upload-key":
            meta.add_argument("--public-key", type=Path, default=DEFAULT_DIR / "key/public.pem")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "keygen":
        try:
            print(f"public key: {keygen(args.out)}")
        except FileExistsError as exc:
            print(exc, file=sys.stderr)
            return 2
        return 0
    if args.command != "serve":
        return _meta_command(args)
    app_secret = os.environ.get(_SECRET_ENV)
    if not app_secret:
        print(f"set {_SECRET_ENV} (the test app's) in the environment", file=sys.stderr)
        return 2
    paths = args.key or [DEFAULT_DIR / "key/private.pem"]
    server = ProbeServer(
        ("127.0.0.1", args.port),
        keys=[(str(p), load_key(p)) for p in paths],
        app_secret=app_secret,
        out=args.out,
        delay=args.delay,
        delay_on=args.delay_on,
    )
    print(f"listening on http://127.0.0.1:{args.port} — captures in {args.out}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
