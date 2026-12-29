"""«Cambiar de negocio» without logging out (S4 m-24849191, ADR 43 §2.2).

Switching business does NOT reset the Reflex state in place: it **abandons** it. A
background event of business A still running when the owner moves to B would write its
result, on `async with self`, into whatever state that token serves — so B must be served
by a NEW state. The sequence:

1. `AuthState.switch_business` verifies the membership fresh (`open_business`) and mints
   a **single-use pass** here: 256 random bits; Redis keeps only its SHA-256 as the key;
   60 s of life; bound to `(auth_user_id, destination tenant)`; redeemed once (`GETDEL`).
2. The browser deletes Reflex's token from `sessionStorage` and loads `/cambiar#pase=…`
   (a full navigation). Without a token the Reflex client mints a new one: a new, empty
   state. The pass travels in the URL **fragment**, which never reaches a server log.
3. `/cambiar` reads the fragment in the browser, hands it to `redeem_switch_pass`, which
   redeems it here, checks the membership fresh again and opens B in that new state.

The pass also carries the session's Supabase access token, so the new state's logout can
still revoke it. It is the first time that token touches Redis, so it is stored
**encrypted with a key derived from the pass itself**: whoever reads Redis sees a hash
and a ciphertext, never the token, and cannot redeem anything without the pass.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass
from functools import cache
from typing import Any, Protocol
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

from .close_guard import disarm_all_script

logger = logging.getLogger(__name__)

SWITCH_ROUTE = "/cambiar"
#: The fragment parameter `/cambiar` reads (`#pase=…`).
PASS_PARAM = "pase"
PASS_TTL_SECONDS = 60
_KEY_PREFIX = "business_switch"
#: Where Reflex's client keeps the state token in `sessionStorage`
#: (`reflex_base/.templates/web/utils/state.js`): under `reflex:<backend url>:token`, and it
#: still reads this older key. Deleting both before a full navigation is what makes the next
#: page open a NEW state.
REFLEX_TOKEN_KEY = "token"
REFLEX_TOKEN_KEY_PATTERN = "/^reflex:.*:token$/"


class _Redis(Protocol):
    def set(self, name: str, value: str, ex: int | None = None) -> Any: ...

    def getdel(self, name: str) -> Any: ...


@dataclass(frozen=True)
class SwitchPass:
    """What a redeemed pass opens. `access_token` is backend-only, like `_access_token`."""

    auth_user_id: UUID
    tenant_id: UUID
    access_token: str


def _key(pass_value: str) -> str:
    digest = hashlib.sha256(pass_value.encode("ascii")).hexdigest()
    return f"{_KEY_PREFIX}:{digest}"


def _cipher(pass_value: str) -> Fernet:
    """A Fernet key derived from the pass, on a different input than the Redis key, so the
    stored key (a hash of the pass) says nothing about the encryption key."""
    raw = hashlib.sha256(b"qualify.business_switch.v1:" + pass_value.encode("ascii")).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


class SwitchPassStore:
    """Mints and redeems business-switch passes. One instance wraps one Redis."""

    def __init__(self, redis: _Redis, *, ttl_seconds: int = PASS_TTL_SECONDS) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    def issue(self, *, auth_user_id: UUID, tenant_id: UUID, access_token: str) -> str:
        pass_value = secrets.token_urlsafe(32)
        sealed = _cipher(pass_value).encrypt(access_token.encode("utf-8")).decode("ascii")
        payload = json.dumps(
            {"auth_user_id": str(auth_user_id), "tenant_id": str(tenant_id), "token": sealed}
        )
        self._redis.set(_key(pass_value), payload, ex=self._ttl)
        return pass_value

    def redeem(self, pass_value: str) -> SwitchPass | None:
        """The pass's target, ONCE: the entry is deleted in the same Redis command that
        reads it. None for an unknown, expired, used or malformed pass."""
        if not pass_value or len(pass_value) > 128:
            return None
        try:
            raw = self._redis.getdel(_key(pass_value))
            if raw is None:
                return None
            data = json.loads(raw)
            token = _cipher(pass_value).decrypt(str(data["token"]).encode("ascii"))
            return SwitchPass(
                auth_user_id=UUID(str(data["auth_user_id"])),
                tenant_id=UUID(str(data["tenant_id"])),
                access_token=token.decode("utf-8"),
            )
        except (ValueError, KeyError, TypeError, UnicodeError, InvalidToken):
            return None


@cache
def _store() -> SwitchPassStore:
    import redis  # noqa: PLC0415
    from qualify_api.config import redis_url  # noqa: PLC0415

    # Short timeouts: a hung Redis must end in «No pudimos cambiar de negocio…», not
    # leave the chip on «Abriendo…» for good.
    client = redis.Redis.from_url(
        redis_url(), decode_responses=True, socket_timeout=2, socket_connect_timeout=2
    )
    return SwitchPassStore(client)


def issue_switch_pass(auth_user_id: UUID, tenant_id: UUID, access_token: str) -> str:
    """Blocking (Redis): call through `asyncio.to_thread`."""
    return _store().issue(auth_user_id=auth_user_id, tenant_id=tenant_id, access_token=access_token)


def redeem_switch_pass(pass_value: str) -> SwitchPass | None:
    """Blocking (Redis): call through `asyncio.to_thread`."""
    return _store().redeem(pass_value)


def _forget_token(storage: str) -> str:
    """JavaScript that deletes the Reflex token kept in `storage`."""
    return (
        f"{storage}.removeItem({json.dumps(REFLEX_TOKEN_KEY)});"
        f"Object.keys({storage}).filter(key => {REFLEX_TOKEN_KEY_PATTERN}.test(key))"
        f".forEach(key => {storage}.removeItem(key));"
    )


def switch_script(pass_value: str) -> str:
    """The browser half of step 2: forget this tab's Reflex token, then a full
    navigation (`replace`: «atrás» does not return to the abandoned state's page) to
    `/cambiar` with the pass in the fragment. Values are JSON-encoded, never pasted.
    The close guards go first: «quedarse» would leave this tab without its token.
    On a phone the choice is made in the open «Más» menu, which has its own history entry:
    the whole of it waits until that entry is gone (`ui/drawer_history.py`), so `replace`
    takes the place of the screen. Until then the tab keeps its token and its guards."""
    target = json.dumps(f"{SWITCH_ROUTE}#{PASS_PARAM}={pass_value}")
    return (
        f"(() => {{ const go = () => {{ {disarm_all_script()} "
        f"{_forget_token('window.sessionStorage')} window.location.replace({target}); }};"
        " if (window.__qAfterMenu) window.__qAfterMenu(go); else go(); })();"
    )


def reload_old_page_script(client_token: str) -> str:
    """Load the page again, once, if it was compiled before Reflex 0.12. Such a page never
    asks for the session cookie: a login made on it cannot upload files and ends at the next
    reconnect. It is the only one that keeps the token in use, `client_token`, under the older
    key. A page of 0.12 leaves there what it found (a tab already refreshed), whatever other
    keys exist: that is only deleted. Blocked storage: nothing."""
    key = json.dumps(REFLEX_TOKEN_KEY)
    return (
        "try { (() => { const store = window.sessionStorage;"
        f" const old = store.getItem({key}); if (old === null) return;"
        f" store.removeItem({key});"
        f" if (old === {json.dumps(client_token)}) window.location.reload();"
        " })(); } catch (_) {}"
    )


def pass_from_fragment(fragment: str) -> str:
    """The pass of `#pase=…`, or "" when the fragment carries none."""
    from urllib.parse import parse_qs  # noqa: PLC0415

    values = parse_qs(str(fragment or "").lstrip("#")).get(PASS_PARAM) or [""]
    return values[0]


def open_connections_tab_script() -> str:
    """Open during the click; clear only the child's copied Reflex token."""
    return (
        "(() => { const tabs = window.__qualifyConnectionsTabs ||= {};"
        "if (Object.values(tabs).some(tab => !tab.closed)) return '';"
        "const tab = window.open('about:blank', '_blank');"
        "if (!tab) return '';"
        f"{_forget_token('tab.sessionStorage')}"
        "tab.opener = null; const id = crypto.randomUUID(); tabs[id] = tab; return id; })()"
    )


def connections_tab_script(request_id: str, pass_value: str = "") -> str:
    """Hand off the existing single-use pass; never alter the original tab."""
    destination = json.dumps(f"{SWITCH_ROUTE}#{PASS_PARAM}={pass_value}&destino=redes")
    action = f"tab.location.replace({destination});" if pass_value else "tab.close();"
    return (
        f"(() => {{ const id = {json.dumps(request_id)};"
        "const tabs = window.__qualifyConnectionsTabs || {}; const tab = tabs[id];"
        "delete tabs[id];"
        "if (tab && !tab.closed) { try {"
        "if (tab.location.href === 'about:blank') {" + action + "} } catch (_) {} } })()"
    )


def switch_destination(fragment: str) -> str:
    """Only this first-party destination is accepted; no arbitrary redirect."""
    from urllib.parse import parse_qs  # noqa: PLC0415

    values = parse_qs(str(fragment or "").lstrip("#")).get("destino") or [""]
    return "/connections#pinterest" if values == ["redes"] else "/"


__all__ = [
    "PASS_PARAM",
    "PASS_TTL_SECONDS",
    "REFLEX_TOKEN_KEY",
    "SWITCH_ROUTE",
    "SwitchPass",
    "SwitchPassStore",
    "issue_switch_pass",
    "pass_from_fragment",
    "redeem_switch_pass",
    "reload_old_page_script",
    "switch_script",
]
