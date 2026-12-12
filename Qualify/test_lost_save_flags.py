"""A «saving» flag written by a process that died (state is saved to disk across restarts,
one worker) is lost work, not a save in progress: `process_token.PROCESS` tells them apart."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from . import brand_finish
from . import creative_wizard_pages as wiz
from .auth_state import AuthState
from .brand_avatar_panel import BrandAvatarState
from .brand_documents import BrandDocumentState
from .creative_state import CreativeState
from .process_token import PROCESS
from .voice_lab import VoiceLabState

LOST = "another-process"


class _Page:
    """A background handler's `self` / `state`: attributes, `async with`, and the states."""

    def __init__(self, **attrs: Any) -> None:
        self.creative, self.wizard = CreativeState(), wiz.BrandWizardState()
        self.connect = wiz.BrandConnectState()
        self.voice, self.docs = VoiceLabState(), BrandDocumentState()
        self.avatar = BrandAvatarState()
        self.__dict__.update(attrs)

    async def __aenter__(self) -> _Page:
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    async def get_state(self, cls: type) -> Any:
        return {
            CreativeState: self.creative,
            wiz.BrandWizardState: self.wizard,
            wiz.BrandConnectState: self.connect,
            VoiceLabState: self.voice,
            BrandDocumentState: self.docs,
            BrandAvatarState: self.avatar,
            AuthState: AuthState(),
        }[cls]


def _creative(process: str) -> CreativeState:
    creative = CreativeState()
    creative.kit_saving, creative._kit_saving_process = True, process
    return creative


def _load_brand(creative: Any) -> Any:
    async def no_ids() -> None:
        return None

    creative.__dict__.setdefault("_session_ids", no_ids)
    asyncio.run(CreativeState.load_brand.fn(creative))
    return creative


class _Self(_Page):
    _forget_dead_jobs = CreativeState._forget_dead_jobs

    def __init__(self, process: str) -> None:
        super().__init__()
        base = _creative(process)
        for name in ("kit_saving", "_kit_saving_process", "kit_loading", "kit_error"):
            setattr(self, name, getattr(base, name))
        self.kit_notice, self._kit_draft_loaded = "", True
        self._brand_id, self.kit_positioning = "b", "Un café de barrio"
        self._process = PROCESS


def test_load_brand_clears_a_lost_flag_before_any_early_return_and_keeps_what_was_typed() -> None:
    page = _load_brand(_Self(LOST))  # no session: the early return
    assert page.kit_saving is False
    assert page.kit_positioning == "Un café de barrio"  # whatever the session typed stays
    assert page._kit_draft_loaded is True


def test_load_brand_never_clears_a_live_flag() -> None:
    assert _load_brand(_Self(PROCESS)).kit_saving is True


def _save(page: _Page, monkeypatch) -> bool:
    async def no_ids(_state: Any) -> None:
        return None

    monkeypatch.setattr(brand_finish, "session_ids", no_ids)
    return asyncio.run(brand_finish.save_brand_kit(page))


def test_a_lost_flag_does_not_block_a_save_but_a_live_one_does(monkeypatch) -> None:
    lost = _Page()
    lost.creative = _creative(LOST)
    _save(lost, monkeypatch)
    assert lost.creative.kit_error  # it ran (no session says so) …
    assert lost.creative.kit_saving is False  # … and released the flag as always
    live = _Page()
    live.creative = _creative(PROCESS)
    assert _save(live, monkeypatch) is False
    assert live.creative.kit_saving is True and not live.creative.kit_error  # refused, untouched


@pytest.mark.parametrize("error", [RuntimeError("boom"), asyncio.CancelledError()])
def test_an_escaping_error_or_cancellation_releases_the_flag(monkeypatch, error: BaseException):
    page = _Page()

    async def broken(*_a: Any, **_k: Any) -> bool:
        raise error

    monkeypatch.setattr(brand_finish, "_write_kit", broken)
    with pytest.raises(type(error)):
        asyncio.run(brand_finish.save_brand_kit(page))
    assert page.creative.kit_saving is False


def _progress(page: _Page, monkeypatch) -> list[bool]:
    asked: list[bool] = []

    async def no_ids(_state: Any) -> None:
        asked.append(True)

    monkeypatch.setattr(brand_finish, "session_ids", no_ids)
    page.creative._kit_draft_loaded = page.wizard._assets_loaded = True
    asyncio.run(brand_finish.save_progress(page, brand_finish.MANUAL_FLOW))
    return asked


@pytest.mark.parametrize("which", ["kit", "progress"])
def test_save_progress_ignores_a_lost_flag_and_respects_a_live_one(monkeypatch, which: str):
    for process, runs in ((LOST, True), (PROCESS, False)):
        page = _Page()
        if which == "kit":
            page.creative = _creative(process)
        else:
            page.wizard._progress_saving, page.wizard._progress_process = True, process
        assert bool(_progress(page, monkeypatch)) is runs, (which, process)


def _busy_everywhere(page: _Page) -> None:
    page.voice.analyzing, page.voice.analysis_stage = True, "transcribing"
    page.docs.brief_busy, page.docs.brief_stage, page.docs.brandboard_busy = True, "reading", True
    page.connect.analyzing = page.connect.suggesting_hashtags = True
    page.voice.cloning, page.wizard.detecting_fonts, page.avatar.working = True, True, True
    page.connect.adding_manual, page.connect.discovering = True, True
    page.connect.discovery_running = "Buscando"


def _all_busy(page: _Page) -> list[bool]:
    return [
        page.voice.analyzing,
        bool(page.voice.analysis_stage),
        page.docs.brief_busy,
        bool(page.docs.brief_stage),
        page.docs.brandboard_busy,
        page.connect.analyzing,
        page.connect.suggesting_hashtags,
        page.voice.cloning,
        page.wizard.detecting_fonts,
        page.avatar.working,
        page.connect.adding_manual,
        page.connect.discovering,
        bool(page.connect.discovery_running),
    ]


@pytest.mark.parametrize("before", ["", "old-process"])
def test_a_new_process_forgets_every_job_the_old_one_had(before: str) -> None:
    page = _Self(PROCESS)
    page._process = before
    _busy_everywhere(page)
    _load_brand(page)
    assert not any(_all_busy(page)) and page._process == PROCESS
    assert page.kit_positioning == "Un café de barrio"


def test_the_same_process_touches_none_of_them() -> None:
    page = _Self(PROCESS)
    _busy_everywhere(page)
    _load_brand(page)
    assert all(_all_busy(page))


def test_a_failing_logo_reload_does_not_clear_another_saves_flag(monkeypatch) -> None:
    page = _Page()

    async def write(*_a: Any, **_k: Any) -> tuple[bool, Any]:
        # the write released its flag; another save of this session has taken it since
        page.creative.kit_saving, page.creative._kit_saving_process = True, PROCESS
        return True, ("tenant", "brand", "user")

    async def reload(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("logo")

    monkeypatch.setattr(brand_finish, "_write_kit", write)
    monkeypatch.setattr(brand_finish, "reload_business_logo", reload)
    with pytest.raises(RuntimeError):
        asyncio.run(brand_finish.save_brand_kit(page))
    assert page.creative.kit_saving is True
