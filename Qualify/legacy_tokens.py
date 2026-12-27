"""Tabs opened before Reflex 0.12 stay logged in (m-25419925). TEMPORARY: delete this file,
its test and its line in `Qualify.py` two weeks after the deploy that ships 0.12.

Up to 0.10 a tab's token was a random UUID that opened the tab's state by itself. Reflex 0.12
binds each token to a browser session (an HttpOnly cookie) and gives any other token a new,
empty state: everyone logged in at the deploy would be signed out. Their state files are
intact and 0.12 reads them, so a UUID token still opens a state that is saved on disk, as it
did until now. Nothing creates UUID tokens any more, so this only covers the tabs that were
already open; a UUID without a saved state gets a new token, as Reflex does.

The page those tabs still show was compiled with 0.10 and sends its token in the address of
the socket, which 0.12 does not read: it is copied to where 0.12 looks. It never asks for the
cookie either, so its uploads arrive without a session: they get one that only opens the
saved UUID they name.

All three are private parts of Reflex: `install()` refuses (and warns) when they do not have the
expected shape, and `test_legacy_tokens.py` fails on such an upgrade.
"""

from __future__ import annotations

import functools
import inspect
import logging
import re
import secrets
import time
from typing import Any
from urllib.parse import parse_qs

from reflex.app import EventNamespace
from reflex_base.session import SessionToken
from reflex_components_core.core import _upload
from starlette.requests import Request

from .state_keepalive import root_state_file

logger = logging.getLogger(__name__)

_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
_INSTALLED_FLAG = "_qualify_legacy_tokens"


def is_saved_legacy_token(token: str) -> bool:
    """Whether `token` is a UUID whose tab has its state on disk."""
    return bool(_UUID.fullmatch(token)) and root_state_file(token).is_file()


def token_of_old_page(environ: dict[str, Any], auth: Any) -> str:
    """The token a page compiled with 0.10 sends in the address, or ""."""
    if not isinstance(auth, dict) or "token" in auth:
        return ""
    token = (parse_qs(str(environ.get("QUERY_STRING", ""))).get("token") or [""])[0]
    return token if is_saved_legacy_token(token) else ""


def session_of_old_page(token: str) -> SessionToken | None:
    """A session for one upload of a page compiled with 0.10, or None. It is never sent to the
    browser and owns no token but `token`."""
    if not is_saved_legacy_token(token):
        return None
    now = int(time.time())
    session = SessionToken(now, now, now, secrets.token_hex(16))
    session._authorized.add(token)
    return session


def _parameters(function: Any) -> list[str]:
    return list(inspect.signature(function).parameters)


def install() -> bool:
    """Wrap `SessionToken.authorizes`, `EventNamespace.on_connect` and the function that reads
    the headers of an upload. Idempotent; False (and a warning) when this Reflex does not have
    the expected shape."""
    authorizes = getattr(SessionToken, "authorizes", None)
    on_connect = getattr(EventNamespace, "on_connect", None)
    upload_headers = getattr(_upload, "_require_upload_headers", None)
    if getattr(authorizes, _INSTALLED_FLAG, False):
        return True
    if (
        authorizes is None
        or on_connect is None
        or upload_headers is None
        or _parameters(authorizes) != ["self", "client_token"]
        or _parameters(on_connect) != ["self", "sid", "environ", "auth"]
        or _parameters(upload_headers) != ["request"]
        or "_authorized" not in SessionToken.__dataclass_fields__
    ):
        logger.warning("legacy tokens: not installed, unexpected shape of Reflex's sessions")
        return False

    @functools.wraps(authorizes)
    def _authorizes(self: SessionToken, client_token: str) -> bool:
        if authorizes(self, client_token):
            return True
        if not is_saved_legacy_token(client_token):
            return False
        # As Reflex remembers its own: a logout deletes the files of a tab that is still open.
        self._authorized.add(client_token)
        return True

    @functools.wraps(on_connect)
    async def _on_connect(
        self: EventNamespace, sid: str, environ: dict[str, Any], auth: Any = None
    ) -> None:
        if token := token_of_old_page(environ, auth):
            auth = {**auth, "token": token}
        await on_connect(self, sid, environ, auth)

    @functools.wraps(upload_headers)
    def _upload_headers(request: Request) -> tuple[str, str]:
        # The route reads the session from the scope right after this, and again for the event.
        token, handler = upload_headers(request)
        if request.scope.get("reflex.session") is None:
            request.scope["reflex.session"] = session_of_old_page(token)
        return token, handler

    setattr(_authorizes, _INSTALLED_FLAG, True)
    SessionToken.authorizes = _authorizes  # type: ignore[method-assign]
    EventNamespace.on_connect = _on_connect  # type: ignore[method-assign]
    _upload._require_upload_headers = _upload_headers
    return True
