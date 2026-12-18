"""m-25143472 (PR B): «Audio» · «De tus publicaciones» in «Mostrar a la IA» — the sound of
the videos created in Qualify. The rows without sound, not measured yet or with a problem,
the list asked again while a row is not measured, the empty state, the seconds still free
in the foot, «Agregar» with the server's answers (error, notice, trimmed), the origin in
the brief (the server's validator is the judge) and the cap. `CreativeState` standalone,
handlers through `.fn`; `load_piece_sounds` and `make_piece_sound_reference` are fakes:
offline, nothing is read from R2, cut or paid."""

from __future__ import annotations

import asyncio
import io
import wave
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.piece_sound_keys import piece_sound_key
from qualify_api.creative.video_pipeline import ai_parts as contract_ai
from qualify_api.creative.video_pipeline import validate_brief_recipe

from . import clip_editor_vm
from . import clip_refs_vm as vm
from . import creative_state as cs
from .creative_provider import build_brief, piece_sound_limits
from .creative_state import CreativeState
from .test_clip_refs_state import _BRAND, _TENANT, _with_part

_PIECES = [UUID(f"d0000000-0000-4000-8000-00000000000{n}") for n in range(1, 6)]
_SHA = "0123456789abcdef"
_PHONE = f"t/{_TENANT}/uploads/cancion.mp3"


def _video(n: int) -> str:
    return f"t/{_TENANT}/generated/{_PIECES[n]}/video-0.mp4"


def _row(
    n: int,
    *,
    measured: bool = True,
    has_audio: str = "1",
    seconds: float = 12.0,
    problem: str = "",
    notice: str = "",
) -> dict[str, str]:
    """A row as `load_piece_sounds` gives it (every value text)."""
    known = measured
    usable = known and has_audio == "1" and not problem
    return {
        "piece": str(_PIECES[n]),
        "key": _video(n),
        "label": f"Video {n + 1}",
        "view": f"/r2media/poster-{n}",
        "measured": "1" if known else "",
        "has_audio": has_audio if known else "",
        "duration_s": f"{seconds:.1f}" if known else "",
        "duration_label": f"0:{int(seconds):02d}" if known else "",
        "used_s": vm.seconds_label(min(seconds, 15)).replace(",", ".") if usable else "",
        "used_label": vm.seconds_label(min(seconds, 15)) if usable else "",
        "max_s": "15",
        "trimmed": "1" if notice else "",
        "notice": notice,
        "problem": problem,
    }


_NO_SOUND = "Este video no tiene sonido. Elige otro."
_TOO_SHORT = (
    "El sonido de este video dura menos de 2 segundos y la IA necesita al menos 2 segundos. "
    "Elige otro video."
)
_TRIMMED = "La IA usa solo los primeros 15 segundos de este sonido."


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The state's lock, the session and the paths faked; `load` / `pauses` / `cuts`
    record what the screen asked of the server."""
    record: dict[str, Any] = {
        "lists": [],
        "loads": 0,
        "pauses": 0,
        "waits": [],
        "cuts": [],
        "answers": {},
    }

    async def enter(self: CreativeState) -> CreativeState:
        return self

    async def leave(self: CreativeState, *_exc: object) -> None:
        return None

    async def ids(self: CreativeState) -> tuple[UUID, UUID]:
        return _TENANT, _BRAND

    async def load(tenant_id: UUID, brand_id: UUID, model: str | None = None) -> tuple:
        assert (tenant_id, brand_id) == (_TENANT, _BRAND)
        record["loads"] += 1
        lists = record["lists"]
        return tuple(lists.pop(0) if len(lists) > 1 else lists[0])

    async def mint(tenant_id: UUID, rows: Sequence[dict[str, str]], known: dict) -> dict:
        # as the real one: no path for a video without sound
        return {
            r["key"]: f"/r2media/play-{r['piece'][-1]}"
            for r in rows
            if r["key"] not in known and r.get("has_audio") != "0"
        }

    async def pause(seconds: float) -> None:
        record["pauses"] += 1
        record["waits"].append(seconds)
        hook = record.get("on_pause")
        if hook is not None:
            hook()

    async def cut(tenant_id: UUID, brand_id: UUID, key: str, **kw: Any) -> dict[str, Any]:
        record["cuts"].append({"key": key, **kw})
        answer = record["answers"].get(key)
        if answer is None:
            raise AssertionError(f"no answer for {key}")
        return answer(kw) if callable(answer) else answer

    monkeypatch.setattr(CreativeState, "__aenter__", enter, raising=False)
    monkeypatch.setattr(CreativeState, "__aexit__", leave, raising=False)
    monkeypatch.setattr(CreativeState, "_clip_sound_ids", ids)
    monkeypatch.setattr(cs, "load_piece_sounds", load)
    monkeypatch.setattr(cs, "_mint_sound_srcs", mint)
    monkeypatch.setattr(cs, "_clip_sound_pause", pause)
    monkeypatch.setattr(cs, "make_piece_sound_reference", cut)
    return record


def _ok(n: int, seconds: float = 12.0, *, trimmed: bool = False, notice: str = "") -> Callable:
    """The server's answer for the video of piece `n`: its sound cut to `seconds`."""

    def answer(kw: dict[str, Any]) -> dict[str, Any]:
        key = piece_sound_key(_TENANT, _PIECES[n], _SHA, seconds, ".mp3")
        return {
            "reference": {
                "kind": "audio",
                "key": key,
                "start_s": kw["start_s"],
                "end_s": kw["end_s"],
                "row": kw["row"],
                "origin": "piece",
                "source_id": str(_PIECES[n]),
                "product_id": None,
            },
            "used_seconds": seconds,
            "source_seconds": 40.0 if trimmed else seconds,
            "trimmed": trimmed,
            "notice": notice,
            "error": "",
        }

    return answer


def _open_sounds(
    state: CreativeState, record: dict[str, Any], *lists: list, once: bool = False
) -> None:
    """«Mostrar a la IA» on «Audio» with «De tus publicaciones» open, its watch run.
    `once`: only the first reading (as if a newer watch took over at the first wait),
    so a row not measured stays «Revisando su sonido…»."""
    record["lists"] = [list(rows) for rows in lists]
    if once:

        def stop() -> None:
            state._clip_ref_sounds_epoch += 1

        record["on_pause"] = stop
    state.clip_edit_playhead = 3.0
    CreativeState.open_clip_flow.fn(state, clip_editor_vm.FLOW_REF)
    CreativeState.set_clip_ref_kind.fn(state, "audio")
    events = CreativeState.set_clip_ref_source.fn(state, vm.SRC_PIECES)
    assert len(events) == 1  # the watch of the sounds
    assert state.clip_ref_sounds_state in ("loading", "ready")  # "ready": read before
    asyncio.run(CreativeState.watch_clip_ref_sounds.fn(state, state._clip_ref_sounds_epoch))


def _add(state: CreativeState) -> list[Any]:
    events = CreativeState.add_clip_ref_pending.fn(state)
    assert len(events) == 1 and state.clip_ref_adding  # cut off the event loop
    part_id = next(s["id"] for s in state._clip_ai_spans())

    async def run() -> list[Any]:
        return [e async for e in CreativeState.add_clip_ref_sounds.fn(state, part_id)]

    out = asyncio.run(run())
    assert state.clip_ref_adding is False
    return out


# -- the tab ---------------------------------------------------------------------------


def test_audio_offers_the_phone_and_the_publications_in_their_order() -> None:
    assert vm.sources_for("audio") == ["phone", "pieces"]
    assert vm.SOURCE_LINES["audio"][vm.SRC_PIECES] == "El sonido de los videos que ya creaste"


@pytest.mark.usefixtures("ai_on")
def test_publications_kept_open_on_a_kind_change_read_the_sounds(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    state.clip_edit_playhead = 3.0
    CreativeState.open_clip_flow.fn(state, clip_editor_vm.FLOW_REF)
    CreativeState.set_clip_ref_source.fn(state, vm.SRC_PIECES)  # on «Foto»
    before = state._clip_ref_sounds_epoch
    events = CreativeState.set_clip_ref_kind.fn(state, "audio")
    assert state.clip_ref_source == vm.SRC_PIECES
    assert len(events) == 1 and state._clip_ref_sounds_epoch == before + 1


# -- the rows --------------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_rows_without_sound_not_measured_or_with_a_problem(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    rows = [
        _row(0),
        _row(1, has_audio="0", problem=_NO_SOUND, seconds=10.0),
        _row(2, measured=False),
        _row(3, seconds=1.0, problem=_TOO_SHORT),
        _row(4, seconds=40.0, notice=_TRIMMED),
    ]
    _open_sounds(state, server, rows, once=True)
    shown = {r["key"]: r for r in state.clip_ref_sound_rows}
    assert shown[_video(0)]["line"] == "0:12 · Con sonido" and shown[_video(0)]["off"] == ""
    assert shown[_video(0)]["src"] == "/r2media/play-1"
    assert shown[_video(0)]["play"] == "Escuchar el sonido de Video 1"
    assert shown[_video(1)]["line"] == "0:10 · Sin sonido" and shown[_video(1)]["off"] == "1"
    assert shown[_video(1)]["name"] == "Video 2, sin sonido"
    assert shown[_video(2)]["line"] == "Revisando su sonido…" and shown[_video(2)]["off"] == ""
    assert shown[_video(3)]["line"] == _TOO_SHORT and shown[_video(3)]["off"] == "1"
    assert shown[_video(4)]["notice"] == _TRIMMED
    # the silent one and the short one cannot be chosen: the tab says why
    CreativeState.pick_clip_ref_sound.fn(state, _video(1))
    assert state.clip_ref_pending == [] and state.clip_ref_tab_note == _NO_SOUND
    CreativeState.pick_clip_ref_sound.fn(state, _video(3))
    assert state.clip_ref_pending == [] and state.clip_ref_tab_note == _TOO_SHORT
    # one not measured yet can (the server measures it when it is added)
    CreativeState.pick_clip_ref_sound.fn(state, _video(2))
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    assert state.clip_ref_numbers == {_video(2): "1", _video(0): "2"}
    assert [(p["origin"], p["source_id"]) for p in state.clip_ref_pending] == [
        ("piece", str(_PIECES[2])),
        ("piece", str(_PIECES[0])),
    ]
    picked = {r["key"]: r for r in state.clip_ref_sound_rows}[_video(0)]
    assert picked["number"] == "2"
    assert picked["name"] == "Video 1, 0:12, elegido, número 2"
    assert state.clip_ref_foot["button"] == "Agregar 2 audios"
    CreativeState.pick_clip_ref_sound.fn(state, _video(2))  # tapped again: let go
    assert state.clip_ref_numbers == {_video(0): "1"}


# -- asked again while a row is not measured --------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_list_is_asked_again_until_every_row_is_measured(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(
        state,
        server,
        [_row(0, measured=False), _row(1)],
        [_row(0, measured=False), _row(1)],
        [_row(0), _row(1)],
    )
    assert server["loads"] == 3 and server["pauses"] == 2
    assert [r["line"] for r in state.clip_ref_sound_rows] == [
        "0:12 · Con sonido",
        "0:12 · Con sonido",
    ]


@pytest.mark.usefixtures("ai_on")
def test_nothing_is_asked_again_once_every_row_is_measured(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0), _row(1, has_audio="0", problem=_NO_SOUND)])
    assert server["loads"] == 1 and server["pauses"] == 0


@pytest.mark.usefixtures("ai_on")
def test_the_asking_stops_when_the_source_or_the_panel_closes(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    server["on_pause"] = lambda: CreativeState.set_clip_ref_source.fn(state, vm.SRC_PHONE)
    _open_sounds(state, server, [_row(0, measured=False)])
    assert server["loads"] == 1 and server["pauses"] == 1
    # the panel closed while it waited
    server["loads"] = server["pauses"] = 0
    server["on_pause"] = lambda: CreativeState.done_clip_block.fn(state)
    _open_sounds(state, server, [_row(0, measured=False)])
    assert server["loads"] == 1 and server["pauses"] == 1


@pytest.mark.usefixtures("ai_on")
def test_a_newer_watch_stops_the_older_one(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    server["on_pause"] = lambda: CreativeState.retry_clip_ref_sounds.fn(state)
    _open_sounds(state, server, [_row(0, measured=False)])
    assert server["loads"] == 1 and server["pauses"] == 1


@pytest.mark.usefixtures("ai_on")
def test_the_asking_stops_when_nothing_changes_and_says_so(server: dict[str, Any]) -> None:
    """Code review 11: the waits grow (4, 8…) and the same rows unmeasured for 3
    readings stop the asking; those say «No pudimos revisar su sonido» and are off."""
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0, measured=False), _row(1)])
    assert server["loads"] == vm.SOUNDS_STALE_ROUNDS and server["waits"] == [4.0, 8.0]
    row = state.clip_ref_sound_rows[0]
    assert row["line"] == "No pudimos revisar su sonido" and row["off"] == "1"
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    assert state.clip_ref_pending == []
    assert state.clip_ref_sounds_empty == {"line": "", "help": ""}


@pytest.mark.usefixtures("ai_on")
def test_the_asking_backs_off_and_has_an_end(server: dict[str, Any]) -> None:
    """Rows that keep changing are asked again with growing waits, at most
    `SOUNDS_POLL_ROUNDS` readings."""
    state, _part = _with_part()
    lists = [
        [_row(n % 2, measured=False), _row((n + 1) % 2)] for n in range(vm.SOUNDS_POLL_ROUNDS + 3)
    ]
    _open_sounds(state, server, *lists)
    assert server["loads"] == vm.SOUNDS_POLL_ROUNDS
    assert server["waits"][:5] == [4.0, 8.0, 16.0, 30.0, 30.0]
    assert [vm.poll_wait(n) for n in range(5)] == [4.0, 8.0, 16.0, 30.0, 30.0]
    assert any(r["line"] == vm.SOUND_UNREADABLE for r in state.clip_ref_sound_rows)


# -- the empty state ---------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_empty_only_when_every_video_is_measured(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    assert state.clip_ref_sounds_empty == {"line": "", "help": ""}  # never read yet
    _open_sounds(state, server, [])
    assert state.clip_ref_sounds_empty == {"line": vm.SOUNDS_EMPTY, "help": vm.SOUNDS_EMPTY_HELP}
    assert vm.SOUNDS_EMPTY == "Aún no tienes videos creados en Qualify."
    # one still being measured may have sound: the list shows
    state.clip_ref_sounds = [_row(0, measured=False), _row(1, has_audio="0", problem=_NO_SOUND)]
    assert state.clip_ref_sounds_empty == {"line": "", "help": ""}
    # every one measured, none with sound
    state.clip_ref_sounds = [_row(0, has_audio="0", problem=_NO_SOUND)]
    assert state.clip_ref_sounds_empty["line"] == (
        "Tus videos creados no tienen sonido. Sube un audio desde tu dispositivo."
    )
    state.clip_ref_sounds = [_row(0)]
    assert state.clip_ref_sounds_empty == {"line": "", "help": ""}


@pytest.mark.usefixtures("ai_on")
def test_a_list_that_cannot_be_read_offers_to_try_again(
    server: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_a: Any, **_k: Any) -> tuple:
        raise RuntimeError("db down")

    monkeypatch.setattr(cs, "load_piece_sounds", broken)
    state, _part = _with_part()
    _open_sounds(state, server, [])
    assert state.clip_ref_sounds_state == "failed"
    assert state.clip_ref_sounds_empty == {"line": "", "help": ""}
    assert len(CreativeState.retry_clip_ref_sounds.fn(state)) == 1
    assert state.clip_ref_sounds_state == "loading"


# -- the foot's seconds --------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_foot_says_the_seconds_of_sound_still_free(server: dict[str, Any]) -> None:
    total = float(piece_sound_limits()["total_s"])
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0, seconds=6.0), _row(1, measured=False)], once=True)
    assert state.clip_ref_foot["seconds"] == f"Quedan {vm.seconds_label(total)} segundos de sonido."
    assert state.clip_ref_foot["status"].startswith("Elige una o varias.")
    # an owner's audio whose file said 4.5 s, and a piece's sound of 6 s, chosen
    state._clip_ref_audio_seconds = {_PHONE: 4.5}
    state._clip_ref_toggle("audio", _PHONE, name="cancion.mp3", source="upload")
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    CreativeState.pick_clip_ref_sound.fn(state, _video(1))  # not measured: 0 s for now
    assert state.clip_ref_foot["seconds"] == (
        f"Quedan {vm.seconds_label(total - 10.5)} segundos de sonido."
    )
    # a sound already under the part counts by its key
    under = piece_sound_key(_TENANT, _PIECES[4], _SHA, total - 10.5, ".mp3")
    state.clip_refs = [
        vm.new_item([], "audio", [under], 2.0, 7.0, origin="piece", source_id=str(_PIECES[4]))
    ]
    # option A: under the minimum, only the cap's line (no seconds line)
    assert state.clip_ref_foot["status"] == "Ya no caben más audios en esta parte con IA."
    assert state.clip_ref_foot["seconds"] == ""
    shown = {r["key"]: r for r in state.clip_ref_sound_rows}
    assert shown[_video(0)]["off"] == ""  # chosen: it can still be let go
    state.clip_ref_pending = []
    assert {r["key"]: r for r in state.clip_ref_sound_rows}[_video(0)]["off"] == ""
    # with the part's seconds taken, a new one is not chosen
    whole = piece_sound_key(_TENANT, _PIECES[4], _SHA, total, ".mp3")
    state.clip_refs = [
        vm.new_item([], "audio", [whole], 2.0, 7.0, origin="piece", source_id=str(_PIECES[4]))
    ]
    assert {r["key"]: r for r in state.clip_ref_sound_rows}[_video(0)]["off"] == "1"
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    assert state.clip_ref_pending == []


@pytest.mark.usefixtures("ai_on")
def test_a_sound_already_under_the_part_says_it_is_there(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    under = piece_sound_key(_TENANT, _PIECES[0], _SHA, 12.0, ".mp3")
    state.clip_refs = [
        vm.new_item([], "audio", [under], 2.0, 7.0, origin="piece", source_id=str(_PIECES[0]))
    ]
    row = state.clip_ref_sound_rows[0]
    assert row["off"] == "1" and row["line"] == "0:12 · Con sonido · Ya está"
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    assert state.clip_ref_pending == []
    assert state.clip_ref_tab_note == "Ese audio ya está debajo de la parte con IA 1."


# -- «Agregar» ---------------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_adding_cuts_each_sound_and_lays_it_under_the_part(server: dict[str, Any]) -> None:
    total = float(piece_sound_limits()["total_s"])
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0, seconds=6.0), _row(1, measured=False), _row(2)], once=True)
    server["answers"] = {
        _video(0): _ok(0, 6.0),
        _video(1): _ok(1, 4.0, trimmed=True),  # trimmed, without its notice
        _video(2): {"error": _NO_SOUND},
    }
    state._clip_ref_audio_seconds = {_PHONE: 3.0}
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    state._clip_ref_toggle("audio", _PHONE, name="cancion.mp3", source="upload")
    CreativeState.pick_clip_ref_sound.fn(state, _video(1))
    events = _add(state)
    # each cut asks for what is still free, on the first free row, with the active model
    assert [(c["key"], c["row"], c["model"], c["max_seconds"]) for c in server["cuts"]] == [
        (_video(0), 0, None, total),
        (_video(1), 2, None, total - 9.0),
    ]
    assert all((c["start_s"], c["end_s"]) == (2.0, 7.0) for c in server["cuts"])
    laid = [(i["keys"][0], i["origin"], i["source_id"], i["row"]) for i in state.clip_refs]
    assert laid == [
        (piece_sound_key(_TENANT, _PIECES[0], _SHA, 6.0, ".mp3"), "piece", str(_PIECES[0]), 0),
        (_PHONE, "owner", "", 1),
        (piece_sound_key(_TENANT, _PIECES[1], _SHA, 4.0, ".mp3"), "piece", str(_PIECES[1]), 2),
    ]
    assert all((i["start"], i["end"]) == (2.0, 7.0) for i in state.clip_refs)
    # several added: the shortened one is named (UX review 5)
    assert state.clip_edit_notice.startswith(
        "Agregaste 3 audios de referencia a la parte con IA 1. "
        "Video 2: la IA usa solo los primeros 4 segundos de este sonido."
    )
    assert state.clip_ref_pending == [] and events  # the panel closed on the first


@pytest.mark.usefixtures("ai_on")
def test_an_error_is_said_and_that_sound_is_not_added(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0), _row(1, measured=False)], once=True)
    server["answers"] = {
        _video(0): _ok(0, 12.0, trimmed=True, notice=_TRIMMED),
        _video(1): {"error": _NO_SOUND},
    }
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    CreativeState.pick_clip_ref_sound.fn(state, _video(1))
    _add(state)
    assert [i["source_id"] for i in state.clip_refs] == [str(_PIECES[0])]
    assert state.clip_edit_notice.strip() == (
        f"Agregaste un audio de referencia a la parte con IA 1. {_TRIMMED} Video 2: {_NO_SOUND}"
    )


@pytest.mark.usefixtures("ai_on")
def test_nothing_added_keeps_the_panel_and_says_why(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0, measured=False)], once=True)
    server["answers"] = {_video(0): {"error": _NO_SOUND}}
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    assert _add(state) == []
    assert state.clip_refs == [] and state.clip_ref_pending == []
    assert state.clip_ref_tab_note == f"Video 1: {_NO_SOUND}"
    assert clip_editor_vm.flow_of(state.clip_edit_block) == clip_editor_vm.FLOW_REF


@pytest.mark.usefixtures("ai_on")
def test_a_failing_cut_is_said_as_the_server_says_it(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])

    def boom(_kw: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("r2 down")

    server["answers"] = {_video(0): boom}
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    _add(state)
    assert state.clip_ref_tab_note == (
        "Video 1: No pudimos sacar el sonido de este video. Prueba de nuevo."
    )


@pytest.mark.usefixtures("ai_on")
def test_the_brief_sends_the_piece_as_origin_and_the_validator_takes_it(
    server: dict[str, Any],
) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    server["answers"] = {_video(0): _ok(0, 12.0)}
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    _add(state)
    brief = build_brief(_BRAND, **state._generator_form())  # type: ignore[arg-type]
    assert validate_brief_recipe(brief, tenant_id=_TENANT) == ()
    sent = [r for r in brief.media.clip_references if r.kind == "audio"]
    key = piece_sound_key(_TENANT, _PIECES[0], _SHA, 12.0, ".mp3")
    assert [(r.key, r.origin, r.source_id, r.start_s, r.end_s) for r in sent] == [
        (key, "piece", str(_PIECES[0]), 2.0, 7.0)
    ]


# -- the cap --------------------------------------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_the_cap_of_audios_still_holds(server: dict[str, Any]) -> None:
    cap = int(vm.caps().get("audio") or 0)
    assert cap >= 1
    state, _part = _with_part()
    rows = [_row(n, measured=False) for n in range(min(cap + 1, len(_PIECES)))]
    assert len(rows) > cap
    _open_sounds(state, server, rows[:1], once=True)
    state.clip_ref_sounds = rows
    for row in rows:
        CreativeState.pick_clip_ref_sound.fn(state, row["key"])
    assert len(state.clip_ref_pending) == cap
    last = {r["key"]: r for r in state.clip_ref_sound_rows}[rows[-1]["key"]]
    assert last["off"] == "1" and last["number"] == ""
    assert state.clip_ref_foot["cap"].startswith(f"Llegaste a {cap} audios")


# -- the phone's audio seconds -------------------------------------------------------------


def test_an_upload_that_is_not_an_audio_says_no_seconds_and_rewinds() -> None:
    file = io.BytesIO(b"not an audio at all")
    file.seek(5)
    assert cs._upload_audio_seconds(file) is None
    assert file.tell() == 0


# -- second round of reviews (UX + code) -------------------------------------------------


@pytest.mark.usefixtures("ai_on")
def test_a_failure_anywhere_in_a_reading_ends_in_failed(
    server: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code review 10: the session read or the paths minted failing never leaves
    «loading»: «failed», with «Probar de nuevo»."""

    async def broken_mint(*_a: Any) -> dict:
        raise RuntimeError("token store down")

    monkeypatch.setattr(cs, "_mint_sound_srcs", broken_mint)
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    assert state.clip_ref_sounds_state == "failed"

    async def broken_ids(self: CreativeState) -> tuple[UUID, UUID]:
        raise RuntimeError("auth down")

    monkeypatch.setattr(CreativeState, "_clip_sound_ids", broken_ids)
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    assert state.clip_ref_sounds_state == "failed"
    assert vm.SOUNDS_FAILED == (
        "No pudimos traer tus videos. Prueba de nuevo o sube un audio desde tu dispositivo."
    )


@pytest.mark.usefixtures("ai_on")
def test_a_business_without_a_brand_sees_the_empty_state(
    server: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_brand(self: CreativeState) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_clip_sound_ids", no_brand)
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    assert server["loads"] == 0
    assert state.clip_ref_sounds_state == "ready"
    assert state.clip_ref_sounds_empty["line"] == vm.SOUNDS_EMPTY


@pytest.mark.usefixtures("ai_on")
def test_a_list_of_another_business_is_dropped(
    server: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code review 16: the list remembers its business; another one's is dropped."""
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    assert state._clip_ref_sounds_tenant == str(_TENANT)
    other = UUID("e0000000-0000-4000-8000-000000000009")
    seen: list[list[dict[str, str]]] = []

    async def other_ids(self: CreativeState) -> tuple[UUID, UUID]:
        seen.append(list(self.clip_ref_sounds))
        return other, _BRAND

    async def other_load(tenant_id: UUID, brand_id: UUID, model: str | None = None) -> tuple:
        return ()

    monkeypatch.setattr(CreativeState, "_clip_sound_ids", other_ids)
    monkeypatch.setattr(cs, "load_piece_sounds", other_load)
    asyncio.run(CreativeState.watch_clip_ref_sounds.fn(state, state._clip_ref_sounds_epoch))
    assert seen and seen[0]  # the old list was still there when the new one was read
    assert state.clip_ref_sounds == [] and state._clip_ref_sounds_tenant == str(other)
    assert state._clip_ref_sound_srcs == {}


@pytest.mark.usefixtures("ai_on")
def test_the_session_ids_come_from_auth_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_clip_sound_ids`: the tenant from `AuthState` on the server, the brand cached or
    read once; None without a session or a brand."""

    class _Auth:
        session_tenant_id = str(_TENANT)

    async def enter(self: CreativeState) -> CreativeState:
        return self

    async def leave(self: CreativeState, *_exc: object) -> None:
        return None

    async def get_state(self: CreativeState, _cls: Any) -> Any:
        return auth

    auth: Any = _Auth()
    asked: list[UUID] = []

    def brand_of(tenant_id: UUID) -> UUID | None:
        asked.append(tenant_id)
        return _BRAND

    monkeypatch.setattr(CreativeState, "__aenter__", enter, raising=False)
    monkeypatch.setattr(CreativeState, "__aexit__", leave, raising=False)
    monkeypatch.setattr(CreativeState, "get_state", get_state)
    monkeypatch.setattr(cs, "default_brand_id", brand_of)
    state = CreativeState()
    assert asyncio.run(state._clip_sound_ids()) == (_TENANT, _BRAND)
    assert asyncio.run(state._clip_sound_ids()) == (_TENANT, _BRAND)
    assert asked == [_TENANT] and state._brand_id == str(_BRAND)  # read once
    auth.session_tenant_id = ""
    assert asyncio.run(state._clip_sound_ids()) is None
    auth.session_tenant_id = str(_TENANT)
    state._brand_id = ""
    monkeypatch.setattr(cs, "default_brand_id", lambda _t: None)
    assert asyncio.run(state._clip_sound_ids()) is None


def test_paths_are_minted_only_for_videos_with_sound(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_mint_sound_srcs`: no ▶ for a video without sound, "" when a path fails, and a
    key already minted is not asked again."""
    asked: list[str] = []

    def issue(tenant_id: UUID, key: str, media: str) -> str:
        asked.append(key)
        if key == _video(2):
            raise RuntimeError("token store down")
        return "/r2media/ok"

    monkeypatch.setattr(cs, "issue_view_path", issue)
    rows = [_row(0), _row(1, has_audio="0", problem=_NO_SOUND), _row(2), _row(3)]
    out = asyncio.run(cs._mint_sound_srcs(_TENANT, rows, {_video(3): "/old"}))
    assert out == {_video(0): "/r2media/ok", _video(2): ""}
    assert asked == [_video(0), _video(2)]


@pytest.mark.usefixtures("ai_on")
def test_adding_never_stays_waiting_when_something_fails(
    server: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code review 9: the session read failing during «Agregar» says the server's
    «failed» words and lets the button go."""
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))

    async def broken_ids(self: CreativeState) -> tuple[UUID, UUID]:
        raise RuntimeError("auth down")

    monkeypatch.setattr(CreativeState, "_clip_sound_ids", broken_ids)
    assert _add(state) == []
    assert state.clip_ref_adding is False and state.clip_refs == []
    assert state.clip_ref_tab_note == vm.sound_failed()
    assert state.clip_ref_foot["button"] == "Agregar este audio"


@pytest.mark.usefixtures("ai_on")
def test_the_part_gone_while_cutting_adds_nothing(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0)])
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    pick = state.clip_ref_pending[0]
    answer = _ok(0)({"start_s": 2.0, "end_s": 7.0, "row": 0})
    assert state._clip_sounds_land("no-such-part", [(pick, answer)]) == []
    assert state.clip_refs == []
    assert state.clip_ref_tab_note == (
        "La parte con IA cambió mientras preparábamos el sonido. No agregamos nada; toca "
        "«Agregar» otra vez."
    )


@pytest.mark.usefixtures("ai_on")
def test_landing_judges_again_with_the_tracks_as_they_are(server: dict[str, Any]) -> None:
    """Code review 15: one let go while cutting is skipped; one that no longer fits
    (the part's seconds taken meanwhile) is not added and says why."""
    total = float(piece_sound_limits()["total_s"])
    state, _part = _with_part()
    _open_sounds(state, server, [_row(0), _row(1)])
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    CreativeState.pick_clip_ref_sound.fn(state, _video(1))
    part_id = next(s["id"] for s in state._clip_ai_spans())
    kw = {"start_s": 2.0, "end_s": 7.0, "row": 0}
    picks = list(state.clip_ref_pending)
    results = [(picks[0], _ok(0, 12.0)(kw)), (picks[1], _ok(1, 12.0)(kw))]
    # meanwhile: the first let go, and the part's seconds almost all taken
    state.clip_ref_pending = [picks[1]]
    taken = piece_sound_key(_TENANT, _PIECES[4], _SHA, total - 4.0, ".mp3")
    state.clip_refs = [
        vm.new_item([], "audio", [taken], 2.0, 7.0, origin="piece", source_id=str(_PIECES[4]))
    ]
    assert state._clip_sounds_land(part_id, results) == []
    assert len(state.clip_refs) == 1
    assert state.clip_ref_tab_note == "Video 2: Ya no caben más audios en esta parte con IA."
    assert state.clip_ref_pending == []


@pytest.mark.usefixtures("ai_on")
def test_with_the_switch_off_the_sounds_do_nothing(
    server: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _part = _with_part()
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)
    assert CreativeState.set_clip_ref_source.fn(state, vm.SRC_PIECES) == []
    assert CreativeState.retry_clip_ref_sounds.fn(state) == []
    state.clip_ref_sounds = [_row(0)]
    CreativeState.pick_clip_ref_sound.fn(state, _video(0))
    assert state.clip_ref_pending == [] and state.clip_ref_sound_rows == []
    assert server["loads"] == 0


def _wav(seconds: float) -> io.BytesIO:
    """A short silent WAV made in memory (mono, 8 kHz, 16 bits)."""
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0\0" * int(8000 * seconds))
    out.seek(0)
    return out


def test_pyav_reads_a_short_wav_and_rewinds() -> None:
    file = _wav(1.5)
    file.seek(10)
    assert cs._upload_audio_seconds(file) == 1.5
    assert file.tell() == 0
    assert asyncio.run(cs._measure_upload_audio(_wav(2.0))) == 2.0
    assert asyncio.run(cs._measure_upload_audio(None)) is None


@pytest.mark.usefixtures("ai_on")
def test_the_phone_upload_keeps_each_audios_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Code review 12-13: measured after it is stored, paired with its file by position;
    one that does not say its seconds is left out alone."""

    class _File:
        def __init__(self, name: str, data: io.BytesIO) -> None:
            self.name = name
            self.file = data

    async def save(self: CreativeState, files: list[Any]) -> list[tuple[str, str]]:
        return [(f"t/{_TENANT}/uploads/{f.name}", f.name) for f in files]

    monkeypatch.setattr(CreativeState, "_save_uploads", save)
    state, _part = _with_part()
    state.clip_edit_playhead = 3.0
    CreativeState.open_clip_flow.fn(state, clip_editor_vm.FLOW_REF)
    CreativeState.set_clip_ref_kind.fn(state, "audio")
    files = [
        _File("uno.wav", _wav(3.0)),
        _File("dos.mp3", io.BytesIO(b"nothing")),
        _File("tres.wav", _wav(2.5)),
    ]
    asyncio.run(CreativeState.handle_clip_ref_uploads.fn(state, files))
    assert state._clip_ref_audio_seconds == {
        f"t/{_TENANT}/uploads/uno.wav": 3.0,
        f"t/{_TENANT}/uploads/tres.wav": 2.5,
    }
    total = float(piece_sound_limits()["total_s"])
    assert state.clip_ref_foot["seconds"] == (
        f"Quedan {vm.seconds_label(total - 5.5)} segundos de sonido."
    )


# -- #913: the server marks what it could never check (`selectable`) ----------------------

_UNREADABLE = "Este sonido no se puede usar."
_GONE = "Este video ya no está disponible."


def _unchecked(n: int, problem: str = _UNREADABLE) -> dict[str, str]:
    """A row as #913 gives a video it could never check: measured, no sound, its words,
    `selectable` «»."""
    row = _row(n, has_audio="0", problem=problem)
    row.update(duration_s="", duration_label="", selectable="")
    return row


def _sel(row: dict[str, str]) -> dict[str, str]:
    return {**row, "selectable": "1"}


@pytest.mark.usefixtures("ai_on")
def test_selectable_decides_and_an_unchecked_row_says_why(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(
        state,
        server,
        [_sel(_row(0)), _unchecked(1), _unchecked(2, _GONE), _sel(_row(3, measured=False))],
        once=True,
    )
    shown = {r["key"]: r for r in state.clip_ref_sound_rows}
    assert shown[_video(1)]["line"] == _UNREADABLE and shown[_video(1)]["off"] == "1"
    assert shown[_video(1)]["name"] == f"Video 2, {_UNREADABLE}"
    assert shown[_video(1)]["src"] == ""  # nothing to play
    assert shown[_video(2)]["line"] == _GONE and shown[_video(2)]["off"] == "1"
    # a row not measured yet stays choosable: `selectable` decides, not `measured`
    assert shown[_video(3)]["line"] == "Revisando su sonido…" and shown[_video(3)]["off"] == ""
    CreativeState.pick_clip_ref_sound.fn(state, _video(1))
    assert state.clip_ref_pending == [] and state.clip_ref_tab_note == _UNREADABLE
    CreativeState.pick_clip_ref_sound.fn(state, _video(3))
    assert list(state.clip_ref_numbers) == [_video(3)]
    # the server says `selectable` «» even with sound: it is not chosen
    assert vm.sound_pickable({**_row(4), "selectable": ""}) is False
    assert vm.sound_pickable(_row(4)) is True  # an older server without the field


def test_empty_when_no_row_can_be_chosen() -> None:
    silent = _sel(_row(0, has_audio="0", problem=_NO_SOUND))
    assert vm.sounds_empty([silent]) == (vm.SOUNDS_SILENT, "")
    # none could be checked: the proposed words, not «no tienen sonido»
    none = vm.sounds_empty([_unchecked(0), _unchecked(1, _GONE)])
    assert none == (
        "Ninguno de tus videos creados tiene un sonido que la IA pueda usar. Sube un audio "
        "desde tu dispositivo.",
        "",
    )
    assert vm.sounds_empty([silent, _unchecked(1)]) == none
    too_short = _sel(_row(2, seconds=1.0, problem=_TOO_SHORT))
    assert vm.sounds_empty([too_short]) == none
    # one choosable, or one still measured: the list shows
    assert vm.sounds_empty([_unchecked(0), _sel(_row(1))]) == ("", "")
    assert vm.sounds_empty([_unchecked(0), _sel(_row(1, measured=False))]) == ("", "")


@pytest.mark.usefixtures("ai_on")
def test_the_empty_state_shows_with_rows_none_choosable(server: dict[str, Any]) -> None:
    state, _part = _with_part()
    _open_sounds(state, server, [_unchecked(0), _unchecked(1)])
    assert server["loads"] == 1  # every row measured: nothing asked again
    assert state.clip_ref_sounds_empty["line"] == vm.SOUNDS_NONE_USABLE


@pytest.mark.usefixtures("ai_on")
def test_off_rows_stay_readable(server: dict[str, Any]) -> None:
    """Each off row stays in the list (reading order), `aria-disabled` — never
    `disabled` — with its reason in its name; the reason keeps full contrast."""
    from . import clip_editor_view as view

    state, _part = _with_part()
    rows = [_sel(_row(n, measured=False)) for n in range(4)] + [_unchecked(4)]
    _open_sounds(state, server, rows, once=True)
    for row in rows[:3]:
        CreativeState.pick_clip_ref_sound.fn(state, row["key"])
    shown = state.clip_ref_sound_rows
    assert [r["key"] for r in shown] == [r["key"] for r in rows]  # nothing hidden
    full = shown[3]
    assert full["off"] == "1" and full["name"] == "Video 4, ya no caben más audios en esta parte"
    assert shown[4]["name"] == f"Video 5, {_UNREADABLE}"
    js = str(view._ref_sounds().render())
    assert '"aria-disabled"' in js and "disabled:" not in js.replace('"aria-disabled"', "")
    css = (
        Path(view.__file__).resolve().parent.parent / "assets" / "qualify-creative.css"
    ).read_text(encoding="utf-8")
    assert '.q-ref-sound[data-off="1"] .q-ref-sound__play { opacity: .45; }' in css
    assert (
        '.q-ref-sound__pick[aria-disabled="true"] { cursor: not-allowed; border-style: dashed; }'
        in css
    )
