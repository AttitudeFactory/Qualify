"""Shared fixtures for the Reflex app's offline tests."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest


@pytest.fixture(autouse=True)
def _business_zone_is_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-24842988: the inbox and reply dates read the business's zone from the database
    (`inbox_provider.tenant_zone`). Offline tests never touch the database for it: the
    zone is UTC unless a test sets its own."""
    from . import inbox_provider, replies_provider

    monkeypatch.setattr(inbox_provider, "tenant_zone", lambda _tenant_id: ZoneInfo("UTC"))
    monkeypatch.setattr(replies_provider, "tenant_zone", lambda _tenant_id: ZoneInfo("UTC"))


@pytest.fixture(autouse=True)
def _piece_dates_zone_is_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-25418605: the dates of pieces, variations and Canva designs read the business's
    zone from the database (`business_time.business_zone`). Offline tests never do: the
    zone is UTC unless a test sets its own."""
    from . import canva_provider, creative_provider, variations_provider

    for module in (canva_provider, creative_provider, variations_provider):
        monkeypatch.setattr(module, "business_zone", lambda _tenant_id: ZoneInfo("UTC"))


@pytest.fixture(autouse=True)
def _no_uncategorized_notice(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-24955838: the «N productos sin categoría» rule is a database read
    (`catalog_provider.uncategorized_notice`). Offline tests never touch the database for
    it: nothing to show, unless a test sets its own."""
    from . import catalog_state, whatsapp_menu_state

    monkeypatch.setattr(catalog_state, "uncategorized_notice", lambda _t, _b: (0, False))
    monkeypatch.setattr(whatsapp_menu_state, "uncategorized_notice", lambda _t, _b: (0, False))


@pytest.fixture(autouse=True)
def _no_payment_methods_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-24955648: «¿cuántas formas de pago ofreces?» is a database read. Offline tests
    never touch the database for it: «could not read» (None), unless a test sets its own."""
    from . import whatsapp_menu_state

    monkeypatch.setattr(whatsapp_menu_state, "_payment_options", lambda _t, _b: None)


@pytest.fixture(autouse=True)
def _generation_queue_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-24993023: a video by parts is only offered with the generation queue on
    (`creative_provider.parts_queue_on`). Offline tests do not depend on this machine's
    `QUALIFY_CREATIVE_DISPATCHER`: the queue is on, unless a test sets its own."""
    from . import creative_provider

    monkeypatch.setattr(creative_provider, "queue_enabled", lambda: True)


@pytest.fixture(autouse=True)
def _menu_map_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-25434833: the menu map is on by default, in `view`, for every business. Here its switch
    is `off` and the list takes in every business, whatever this machine says: a test of the map
    sets the mode, and a test of the defaults deletes both variables."""
    from .menu_map_vm import MENU_MAP_SWITCH, MENU_MAP_TENANTS

    monkeypatch.setenv(MENU_MAP_SWITCH, "off")
    monkeypatch.setenv(MENU_MAP_TENANTS, "all")


@pytest.fixture(autouse=True)
def _menu_autosave_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from .whatsapp_menu_draft_vm import MENU_AUTOSAVE_SWITCH, MENU_AUTOSAVE_TENANTS

    monkeypatch.setenv(MENU_AUTOSAVE_SWITCH, "off")
    monkeypatch.setenv(MENU_AUTOSAVE_TENANTS, "all")


@pytest.fixture
def memory_r2():
    """CM-9 (m-24957283): the in-memory bucket every upload of a test lands in — with the
    `t/` lock (write-once, undeletable) of the production bucket."""
    from qualify_shared.objects.memory import MemoryObjectStore

    return MemoryObjectStore()


@pytest.fixture(autouse=True)
def _uploads_go_to_memory_r2(monkeypatch: pytest.MonkeyPatch, memory_r2) -> None:
    """Offline tests never reach R2: every screen's upload (`upload_store`) writes to the
    in-memory bucket; a test inspects it through `memory_r2`."""
    from qualify_shared.objects.gate import ObjectGate

    from . import upload_store

    gate = ObjectGate(memory_r2)
    monkeypatch.setattr(upload_store, "_gate", lambda: gate)


@pytest.fixture(autouse=True)
def _no_upload_preview_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    """ED-09 (m-25026643): an uploaded video's 480p copy is never asked of the database
    offline; `test_upload_preview_provider.py` drives the real door with fakes."""
    from . import upload_preview_provider

    monkeypatch.setattr(upload_preview_provider, "ask_for_preview", lambda *_a, **_k: None)


@pytest.fixture(autouse=True)
def _no_base_photo_alerts(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-25017279: a missing base photo's alert never reaches the real team channel."""
    from qualify_api.creative import base_photos

    class _Recorder:  # the app never imports `qualify_api.plans` (test_plans.py)
        def __init__(self) -> None:
            self.sent: list[str] = []

        def notify(self, text: str) -> bool:
            self.sent.append(text)
            return True

    recorder = _Recorder()
    monkeypatch.setattr(base_photos, "notifier_factory", lambda: recorder)
    monkeypatch.setattr(base_photos, "alert_dispatch", lambda send: send())


@pytest.fixture(autouse=True)
def _parts_extend_switch_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """EF-09: the mode rule reads «Sigue a la anterior» (`QUALIFY_PARTS_EXTEND`) when a
    plan is made without `extend_on`. Offline tests do not depend on this machine's
    environment: the switch is off, as in production, unless a test sets its own."""
    from qualify_api.creative.part_extend import EXTEND_SWITCH

    monkeypatch.delenv(EXTEND_SWITCH, raising=False)


@pytest.fixture(autouse=True)
def _no_upload_preview_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """ED-09 (m-25026643): the editor's preview never reads the 480p copy's job offline —
    it plays the original; `test_upload_preview_state.py` drives the real read."""
    from . import upload_preview_state

    monkeypatch.setattr(
        upload_preview_state, "choose_play", lambda _t, key: upload_preview_state.PlayChoice(key)
    )
