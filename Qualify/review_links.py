"""Allowlisted return links for review and piece-retention emails."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID

# Plain internal pages (m-25362514): lowercase path, no `//`, scheme, `..`, `%` or `\\`.
_PLAIN_PATH = re.compile(r"^/[a-z0-9][a-z0-9/_-]*$")
# Auth/onboarding/callback routes are never a return destination.
_NOT_A_RETURN = (
    "/login",
    "/registro",
    "/signup",
    "/forgot",
    "/reset",
    "/logout",
    "/brand/start",
    "/cambiar",
    "/elegir-negocio",
)


def _plain_destination(path: str) -> str:
    path = path.removesuffix("/")
    if not _PLAIN_PATH.match(path) or "//" in path:
        return ""
    if path in _NOT_A_RETURN or path.startswith("/canva/"):
        return ""
    return path


def review_destination(raw: str) -> str:
    """Only internal review/piece routes; no arbitrary redirects or actions."""
    try:
        url = urlsplit(raw)
        values = parse_qs(url.query)
        if url.scheme or url.netloc or url.fragment:
            return ""
        if url.path.startswith("/drafts/"):
            # An email opens a single piece after login. UUID parsing rejects other
            # paths/actions; query parameters are never forwarded to the detail page.
            piece_id = UUID(url.path.removeprefix("/drafts/").removesuffix("/"))
            return f"/drafts/{piece_id}"
        if url.path not in {"/planner", "/planner/"} or values.get("revisar") != ["videos"]:
            return _plain_destination(url.path)
        query = {"revisar": "videos"}
        for key in ("pieza", "evento"):
            value = values.get(key, [])
            if value:
                if len(value) != 1:
                    return ""
                query[key] = str(UUID(value[0]))
        if values.get("fallos") == ["1"]:
            query["fallos"] = "1"
        return "/planner?" + urlencode(query)
    except (ValueError, TypeError):
        return ""


def review_href(piece_id: str = "") -> str:
    return "/planner?" + urlencode(
        {"revisar": "videos", **({"pieza": piece_id} if piece_id else {})}
    )
