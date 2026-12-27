"""`db`-marked (m-25379649): through the editor's provider, an owner cannot load, save, try or
publish the order form of another business's number. Meta is a fake."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from qualify_api.whatsapp.flow_token import SECRET_ENV

from packages.api.tests.test_whatsapp_order_form_db import OTHER_TENANT, World

from . import whatsapp_form_provider as provider
from .whatsapp_menu_provider import UnknownWhatsAppNumber

pytestmark = pytest.mark.db


def _calls(tenant: UUID, connection: UUID, revision: int) -> list[Callable[[], Any]]:
    who = {"revision": revision, "email": "duena@example.com"}
    return [
        lambda: provider.load_form(tenant, connection),
        lambda: provider.save_form(tenant, connection, {"screens": []}, **who),
        lambda: provider.try_form(tenant, connection, again=False, live=False, **who),
        lambda: provider.try_form(tenant, connection, again=True, live=True, **who),
        lambda: provider.tried_state(tenant, connection),
        lambda: provider.publish_form(tenant, connection, **who),
    ]


def test_another_business_form_is_out_of_reach(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, "x" * 48)
    world = World()
    monkeypatch.setattr(provider, "_service", lambda: world.service)
    connection = world.business["connection"]
    for call in _calls(OTHER_TENANT, connection, 0):
        with pytest.raises(UnknownWhatsAppNumber):
            call()
    assert world.load().revision == 0 and world.meta.calls == []

    # The owner of that number can do all of it.
    draft = provider.load_form(world.tenant, connection).draft
    who = {"revision": 1, "email": "duena@example.com"}
    saved = provider.save_form(world.tenant, connection, draft, revision=0, email="")
    assert saved.revision == 1
    assert provider.try_form(world.tenant, connection, again=False, live=False, **who).status == (
        "ready"
    )
    assert provider.tried_state(world.tenant, connection).state == "waiting"
    outcome = provider.publish_form(world.tenant, connection, **who)
    assert (outcome.result.status, outcome.menu_use) == ("published", "none")
