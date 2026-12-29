"""m-25434928: no block nested inside a paragraph on «Por responder», its two chats and
«Tus redes». React only logs it with a development build (`reflex run`, what the harness
boots), and only once per page load, so every screen is opened with a page load of its own."""

from __future__ import annotations

import os
import re

import pytest

from .conftest import expect

pytestmark = pytest.mark.skipif(
    bool(os.environ.get("QUALIFY_E2E_BASE_URL")),
    reason="a production build logs no nesting errors: only the harness's own app proves this",
)

_NESTING = re.compile(r"cannot be a descendant of|cannot contain a nested")
_WIDTHS = pytest.mark.parametrize("width", [360, 1280])


def _origin(page) -> str:  # noqa: ANN001
    return re.match(r"https?://[^/]+", page.url)[0]


def _nesting_errors(page, width: int, screens: list[tuple[str, str]]) -> list[str]:  # noqa: ANN001
    """Load each `(address, css selector that means it is drawn)`; the errors logged."""
    current: list[str] = [""]
    errors: list[str] = []

    def collect(message) -> None:  # noqa: ANN001
        if _NESTING.search(message.text):
            errors.append(f"{current[0]}: {' '.join(message.text.split())[:120]}")

    origin = _origin(page)
    page.set_viewport_size({"width": width, "height": 800})
    page.on("console", collect)
    for address, ready in screens:
        current[0] = address
        page.goto(origin + address)
        expect(page.locator(ready).first).to_be_visible(timeout=60_000)
        page.wait_for_timeout(1_500)  # what loads after the first draw
    page.remove_listener("console", collect)
    return errors


def _set_status(page, connection_id: str, status: str) -> None:  # noqa: ANN001
    import uuid

    from qualify_api.connections.models import SocialConnection
    from qualify_shared.db.session import tenant_session

    with tenant_session(page._qualify_e2e_tenant_id) as session:
        session.get(SocialConnection, uuid.UUID(connection_id)).status = status


@_WIDTHS
def test_inbox_chats_and_networks_with_data(chats_page, width: int) -> None:  # noqa: ANN001
    ids = chats_page._qualify_e2e_chats
    inbox = "/responder?tab=mensajes"
    screens = [("/responder", "main h1"), (inbox + "&filtro=todos", ".q-conv-row")]
    screens += [
        (
            f"{inbox}&cuenta={ids[channel + '_connection']}&chat={ids[channel + '_open']}",
            ".q-chat-thread .q-chat-msg",
        )
        for channel in ("whatsapp", "instagram")
    ]
    screens += [("/connections", "h2, h3"), ("/connections?connect=active", "h2")]
    errors = _nesting_errors(chats_page, width, screens)

    _set_status(chats_page, ids["instagram_connection"], "revoked")
    _set_status(chats_page, ids["whatsapp_connection"], "revoked")
    errors += _nesting_errors(chats_page, width, [("/connections", "h2, h3")])
    assert not errors, "\n".join(errors)


@_WIDTHS
def test_empty_inbox_and_networks(signed_up_page, width: int) -> None:  # noqa: ANN001
    screens = [
        ("/responder?tab=mensajes", "main h1"),
        ("/connections", "#guia-conexion"),
        ("/connections?connect=link_required", "h2"),
    ]
    errors = _nesting_errors(signed_up_page, width, screens)
    assert not errors, "\n".join(errors)


@_WIDTHS
def test_networks_with_missing_permissions(pre_fase_c_page, width: int) -> None:  # noqa: ANN001
    errors = _nesting_errors(pre_fase_c_page, width, [("/connections", "h2, h3")])
    assert not errors, "\n".join(errors)
