"""m-25188444: the guide in the preview for the AI parts not made yet (design signed by
Deivid on 2026-11-30, `docs/mockups/guia-vista-previa/notas.md`) — the reel's stretch read
once per analysis (`reel_wait_provider.ai_part_guides`), the description's backdrop (D9,
`clip_refs_vm.first_reference` + `CreativeState._clip_ai_backdrop`), what each preview
block carries (`edit_sequence`), and the script's modes (`edit-sequence-core.js`, run by
`node`). Offline: no database, no R2, nothing paid."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.video_pipeline import ai_parts as contract_ai

from . import ai_block_vm as ai_vm
from . import clip_editor_vm, clip_refs_vm, edit_sequence, reel_wait_provider
from .creative_state import CreativeState

_TENANT = UUID("a0000000-0000-4000-8000-000000000001")
_ANALYSIS = "b0000000-0000-4000-8000-000000000002"
_OTHER = "b0000000-0000-4000-8000-000000000003"
_PHOTO = f"uploads/{_TENANT}/clip/uno.jpg"
_PHOTO_2 = f"uploads/{_TENANT}/clip/dos.jpg"
_VIDEO = f"t/{_TENANT}/uploads/ref.mp4"
_AUDIO = f"t/{_TENANT}/uploads/voz.mp3"
_SOURCE = "/avatar/source/instagram/abc/x?s=sig"
_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_NODE = shutil.which("node")
needs_node = pytest.mark.skipif(_NODE is None, reason="node is not installed")


# -- the reel's stretch: one read per analysis ---------------------------------------------


def _analysis(*shots: tuple[int, float, float]) -> SimpleNamespace:
    return SimpleNamespace(
        shots=[SimpleNamespace(shot_index=i, start_s=s, end_s=e) for i, s, e in shots]
    )


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """`get_analysis` faked: `_ANALYSIS` has three cuts, its copy stored; `_OTHER`'s
    copy was purged (`part_source_path` ""). Each read is counted."""
    seen: list[str] = []
    analyses = {
        _ANALYSIS: _analysis((0, 0.0, 2.5), (1, 2.5, 4.0), (2, 4.0, 7.25)),
        _OTHER: _analysis((0, 0.0, 3.0)),
    }

    def get_analysis(tenant_id: UUID, analysis_id: UUID) -> Any:
        assert tenant_id == _TENANT
        seen.append(str(analysis_id))
        found = analyses.get(str(analysis_id))
        if found is not None:
            found.id = analysis_id
        return found

    monkeypatch.setattr(reel_wait_provider.reel_analysis, "get_analysis", get_analysis)
    monkeypatch.setattr(
        reel_wait_provider,
        "part_source_path",
        lambda analysis: _SOURCE if str(analysis.id) == _ANALYSIS else "",
    )
    return seen


def test_each_part_gets_its_stretch_of_the_reel_with_one_read(reads: list[str]) -> None:
    plans = [
        {"analysis_id": _ANALYSIS, "shot_indexes": [0], "mode": "edit"},
        {"analysis_id": _ANALYSIS, "shot_indexes": [1, 2], "mode": "extend"},
        {"mode": "reference", "description": "Sin reel"},
        {"analysis_id": _ANALYSIS, "shot_indexes": [9]},  # a cut the analysis does not know
    ]
    guides, cache = reel_wait_provider.ai_part_guides(_TENANT, plans)
    assert guides == [
        (_SOURCE, 0.0, 2.5),
        (_SOURCE, 2.5, 7.2),
        ("", 0.0, 0.0),
        ("", 0.0, 0.0),
    ]
    assert reads == [_ANALYSIS]
    # small: the copy's path and the cuts, never the analysis' JSON
    assert set(cache[_ANALYSIS]) == {"source", "shots", "at"}


def test_a_purged_copy_gives_no_guide(reads: list[str]) -> None:
    guides, _cache = reel_wait_provider.ai_part_guides(
        _TENANT, [{"analysis_id": _OTHER, "shot_indexes": [0]}]
    )
    assert guides == [("", 0.0, 0.0)]


def test_a_missing_analysis_gives_no_guide(reads: list[str]) -> None:
    gone = "b0000000-0000-4000-8000-0000000000ff"
    guides, cache = reel_wait_provider.ai_part_guides(
        _TENANT,
        [{"analysis_id": gone, "shot_indexes": [0]}, {"analysis_id": "nope", "shot_indexes": [0]}],
    )
    assert guides == [("", 0.0, 0.0), ("", 0.0, 0.0)]
    assert cache[gone]["source"] == ""
    assert reads == [gone]  # a malformed id is never read


def test_the_cache_never_reads_the_same_analysis_again(reads: list[str]) -> None:
    plans = [{"analysis_id": _ANALYSIS, "shot_indexes": [0]}]
    _g, cache = reel_wait_provider.ai_part_guides(_TENANT, plans, clock=lambda: 1000.0)
    # the part now covers other cuts (a stretch left out swapped in): no read either
    moved = [{"analysis_id": _ANALYSIS, "shot_indexes": [2]}]
    guides, cache = reel_wait_provider.ai_part_guides(_TENANT, moved, cache, clock=lambda: 1001.0)
    assert guides == [(_SOURCE, 4.0, 7.2)]
    assert reads == [_ANALYSIS]
    # …until it is old: then it is read again (the copy may be purged meanwhile)
    late = 1000.0 + reel_wait_provider.GUIDE_CACHE_SECONDS + 1
    reel_wait_provider.ai_part_guides(_TENANT, moved, cache, clock=lambda: late)
    assert reads == [_ANALYSIS, _ANALYSIS]


def test_part_stretch_is_unchanged() -> None:
    analysis = _analysis((0, 0.04, 2.46), (1, 2.46, 5.0))
    assert reel_wait_provider.part_stretch(analysis, [0, 1]) == (0.0, 5.0)  # type: ignore[arg-type]
    assert reel_wait_provider.part_stretch(analysis, [7]) is None  # type: ignore[arg-type]


# -- D9: the first reference of a part ----------------------------------------------------


def _ref(
    uid: str, kind: str, start: float, row: int = 0, *, origin: str = "owner", key: str = ""
) -> dict[str, Any]:
    keys = [key or {"photo": _PHOTO, "video": _VIDEO, "audio": _AUDIO}[kind]]
    return {
        "uid": uid,
        "kind": kind,
        "keys": keys,
        "start": start,
        "end": start + 3.0,
        "row": row,
        "origin": origin,
    }


def _plan(
    uses: dict[str, list[str]], ignored: dict[str, list[int]] | None = None
) -> dict[str, Any]:
    return {
        "parts": [
            {"entry": 0, "n": 1, "start": 0.0, "end": 8.0, "mode": "reference", "uses": uses}
        ],
        "ignored": ignored or {},
    }


def _first(items: list[dict[str, Any]], uses: dict[str, list[str]], **kw: Any) -> str:
    return clip_refs_vm.first_reference(_plan(uses, kw.pop("ignored", None)), items, 0, 10.0, **kw)


def test_the_first_reference_is_the_earliest_photo_or_video() -> None:
    items = [_ref("v", "video", 1.0), _ref("p", "photo", 2.0)]
    assert _first(items, {"photo": ["p"], "video": ["v"]}) == "v"
    items = [_ref("v", "video", 3.0), _ref("p", "photo", 2.0)]
    assert _first(items, {"photo": ["p"], "video": ["v"]}) == "p"


def test_a_tie_in_start_goes_to_the_upper_row_then_to_the_photo() -> None:
    items = [_ref("p", "photo", 1.0, row=1), _ref("v", "video", 1.0, row=0)]
    assert _first(items, {"photo": ["p"], "video": ["v"]}) == "v"
    items = [_ref("v", "video", 1.0), _ref("p", "photo", 1.0)]
    assert _first(items, {"photo": ["p"], "video": ["v"]}) == "p"


def test_an_audio_is_passed_over_and_alone_gives_nothing() -> None:
    items = [_ref("a", "audio", 0.0), _ref("p", "photo", 2.0)]
    assert _first(items, {"photo": ["p"], "audio": ["a"]}) == "p"
    assert _first([_ref("a", "audio", 0.0)], {"audio": ["a"]}) == ""


def test_the_product_block_and_what_the_part_ignores_do_not_count() -> None:
    product = {**_ref("prod", "photo", 0.0), "origin": "product", "whole": "1"}
    items = [product, _ref("p", "photo", 4.0)]
    assert _first(items, {"photo": ["prod", "p"]}) == "p"
    assert _first([product], {"photo": ["prod"]}) == ""
    items = [_ref("v", "video", 0.0), _ref("p", "photo", 4.0)]
    assert _first(items, {"photo": ["p"], "video": ["v"]}, ignored={"v": [1]}) == "p"


def test_a_video_without_a_picture_is_passed_over_like_an_audio() -> None:
    items = [_ref("v", "video", 0.0), _ref("p", "photo", 4.0)]
    assert _first(items, {"photo": ["p"], "video": ["v"]}, skip={"v"}) == "p"
    assert _first([_ref("v", "video", 0.0)], {"video": ["v"]}, skip={"v"}) == ""
    assert _first(items, {"photo": ["p"]}) == "p"
    assert clip_refs_vm.first_reference(_plan({"photo": ["p"]}), items, 3, 10.0) == ""


# -- what each preview block carries ---------------------------------------------------------


def _ai_item(guide: dict[str, Any] | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "ai:p1",
        "key": "ai:p1",
        "kind": "ai",
        "src_start": 0.0,
        "src_end": 5.0,
        "speed": 1.0,
        "thumb": "/p.jpg",
    }
    if guide is not None:
        item["ai_guide"] = guide
    return item


def _block(guide: dict[str, Any] | None) -> dict[str, Any]:
    seq = edit_sequence.from_timeline(
        [_ai_item(guide)], [], {}, missing_text=ai_vm.MISSING_DESCRIPTION
    ).to_dict()
    return seq["blocks"][0]


_MARK = "Parte con IA 1 · se crea al tocar «Crear»"


@pytest.mark.parametrize("mode", ["edit", "extend"])
def test_a_part_that_follows_the_reel_says_guia_del_reel(mode: str) -> None:
    block = _block(
        {
            "mode": mode,
            "description": "Una mano sirve el yogur",
            "guide_url": "__QB__" + _SOURCE,
            "guide_start": 0.0,
            "guide_end": 2.5,
            "backdrop": "__QB__/up/uno.jpg",
        }
    )
    assert block["guide_url"] == "__QB__" + _SOURCE
    assert block["guide_start"] == 0.0 and block["guide_end"] == 2.5  # a 0:00 start stays
    assert block["guide_label"] == "Así lo hará la IA (guía del reel)"
    assert block["guide_short"] == "Guía del reel"
    assert block["guide_quiet"] == "Así lo hará la IA (guía del reel), sin sonido"
    assert block["guide_stop"] == "No es tu video final."
    assert block["guide_said"] == (
        f"{_MARK}. Así lo hará la IA (guía del reel). No es tu video final."
    )
    # its description stays: what it falls back to when the stretch does not load (D12)
    assert block["brief"] == "«Una mano sirve el yogur»"
    assert block["backdrop"] == "__QB__/up/uno.jpg"
    assert block["url"] == ""  # still never a playable address of its own


def test_a_new_part_inspired_by_the_reel_says_idea_del_reel() -> None:
    block = _block(
        {
            "mode": "reference",
            "description": "x",
            "guide_url": "/s",
            "guide_start": 1.0,
            "guide_end": 3.0,
        }
    )
    assert block["guide_label"] == "Idea del reel: la IA la hará nueva"
    assert block["guide_short"] == "Idea del reel"


def test_without_a_reel_the_description_shows() -> None:
    block = _block(
        {"mode": "reference", "description": "  Una mano sirve el yogur  ", "backdrop": ""}
    )
    assert "guide_url" not in block and "guide_label" not in block
    assert block["brief"] == "«Una mano sirve el yogur»"
    assert block["brief_key"] == "Así lo hará la IA (lo que contaste)"
    assert (
        block["brief_said"]
        == f"{_MARK}. Así lo hará la IA (lo que contaste): Una mano sirve el yogur"
    )
    assert block["backdrop"] == ""


def test_a_missing_description_says_what_to_do() -> None:
    block = _block({"mode": "reference", "description": ""})
    said = "Falta contar qué pasa en la parte con IA 1. Tócala en la pista para contarlo."
    assert block["brief"] == said
    assert block["brief_key"] == ""
    assert block["brief_said"] == f"{_MARK}. {said}"


def test_a_stretch_of_no_length_is_no_guide() -> None:
    block = _block(
        {
            "mode": "edit",
            "description": "x",
            "guide_url": "/s",
            "guide_start": 2.0,
            "guide_end": 2.0,
        }
    )
    assert "guide_url" not in block


def test_a_block_without_the_guide_is_the_json_of_before() -> None:
    plain = _block(None)
    assert not any(name in plain for name in edit_sequence._GUIDE_FIELDS)
    photo = edit_sequence.from_timeline(
        [{"id": "f", "key": "f.jpg", "kind": "photo", "dur": 2.0}], [], {"f.jpg": "/f.jpg"}
    ).to_dict()["blocks"][0]
    assert set(photo) == {
        "key", "kind", "out_start", "out_end", "url", "poster", "label", "src_start",
        "src_end", "speed", "rotate", "dur", "join", "join_s", "join_dir",
    }  # fmt: skip


def test_the_words_are_the_signed_ones() -> None:
    """notas.md §3, word for word — and never in the script."""
    assert edit_sequence.GUIDE_LABEL == "Así lo hará la IA (guía del reel)"
    assert edit_sequence.IDEA_LABEL == "Idea del reel: la IA la hará nueva"
    assert (edit_sequence.GUIDE_SHORT, edit_sequence.IDEA_SHORT) == (
        "Guía del reel",
        "Idea del reel",
    )
    assert edit_sequence.GUIDE_STOP == "No es tu video final."
    assert edit_sequence.BRIEF_KEY == "Así lo hará la IA (lo que contaste)"
    assert edit_sequence.BRIEF_MISSING_NEXT == "Tócala en la pista para contarlo."
    script = (_ASSETS / "edit-preview.js").read_text(encoding="utf-8")
    core = (_ASSETS / "edit-sequence-core.js").read_text(encoding="utf-8")
    for words in ("Así lo hará", "Guía del reel", "Idea del reel", "No es tu video", "sin sonido"):
        for quote in ('"', "'", '", ', "', "):
            assert quote + words not in script and quote + words not in core, words


# -- the state: the backdrop (D9), the reader and the switch ---------------------------------


@pytest.fixture
def ai_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.setenv(contract_ai.CLIP_AI_PARTS_SWITCH, "on")


@pytest.fixture
def ai_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    monkeypatch.delenv(contract_ai.CLIP_AI_PARTS_SWITCH, raising=False)


def _state(images: bool = True) -> CreativeState:
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "Promoción de 2×1 los martes"
    if images:
        state.clip_images = [
            {"key": _PHOTO_2, "name": "dos.jpg", "source": "catalog", "role": "product"}
        ]
        state.clip_sequence = [_PHOTO_2]
    state._clip_session_tenant = str(_TENANT)
    return state


def _with_part(state: CreativeState, **plan: Any) -> str:
    state.clip_edit_playhead = 0.0
    CreativeState.open_clip_flow.fn(state, ai_vm.ADD_KEY)
    block = state.clip_edit_block
    state._clip_ai_put(block, {**state._clip_ai_plan(block), **plan})
    return block


@pytest.fixture
def refs_plan(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The contract's answer faked: the test says what part 0 uses."""
    answer: dict[str, Any] = _plan({})
    monkeypatch.setattr(CreativeState, "_clip_refs_plan", lambda self: answer)
    monkeypatch.setattr(CreativeState, "_clip_refs_total", lambda self: 10.0)
    return answer


def _backdrop(state: CreativeState) -> str:
    return state._clip_ai_backdrop({}, 0)


@pytest.mark.usefixtures("ai_on")
def test_backdrop_is_the_first_photo_reference(refs_plan: dict[str, Any]) -> None:
    state = _state()
    state.clip_refs = [_ref("p", "photo", 1.0, key=_PHOTO)]
    refs_plan["parts"][0]["uses"] = {"photo": ["p"]}
    assert _backdrop(state) == clip_editor_vm.upload_path(_PHOTO)


@pytest.mark.usefixtures("ai_on")
def test_backdrop_is_a_video_references_poster(refs_plan: dict[str, Any]) -> None:
    state = _state()
    state._clip_posters = {_VIDEO: "/r2media/poster-token"}  # a Galería video's poster
    state.clip_refs = [_ref("v", "video", 0.0), _ref("p", "photo", 2.0, key=_PHOTO)]
    refs_plan["parts"][0]["uses"] = {"photo": ["p"], "video": ["v"]}
    assert _backdrop(state) == "/r2media/poster-token"


@pytest.mark.usefixtures("ai_on")
def test_backdrop_skips_a_video_without_a_poster(refs_plan: dict[str, Any]) -> None:
    state = _state()
    state.clip_refs = [_ref("v", "video", 0.0), _ref("p", "photo", 2.0, key=_PHOTO)]
    refs_plan["parts"][0]["uses"] = {"photo": ["p"], "video": ["v"]}
    assert _backdrop(state) == clip_editor_vm.upload_path(_PHOTO)


@pytest.mark.usefixtures("ai_on")
def test_backdrop_skips_an_audio_for_the_products_photo(refs_plan: dict[str, Any]) -> None:
    state = _state()
    product = {**_ref("prod", "photo", 0.0, key=_PHOTO_2), "origin": "product", "whole": "1"}
    state.clip_refs = [_ref("a", "audio", 0.0), product]
    refs_plan["parts"][0]["uses"] = {"audio": ["a"], "photo": ["prod"]}
    assert _backdrop(state) == clip_editor_vm.upload_path(_PHOTO_2)


@pytest.mark.usefixtures("ai_on")
def test_backdrop_without_references_is_the_products_photo() -> None:
    state = _state()
    assert state.clip_refs == []
    assert _backdrop(state) == clip_editor_vm.upload_path(_PHOTO_2)


@pytest.mark.usefixtures("ai_on")
def test_backdrop_without_product_is_the_dark_card() -> None:
    assert _backdrop(_state(images=False)) == ""


@pytest.mark.usefixtures("ai_on")
def test_the_preview_plays_the_guide_already_read() -> None:
    state = _state()
    block = _with_part(state, analysis_id=_ANALYSIS, shot_indexes=[1], mode="edit")
    assert state.clip_ai_guide_key == _ANALYSIS
    # not read yet: the description (none here) over the product's photo
    (ai,) = [b for b in state._clip_sequence().to_dict()["blocks"] if b["kind"] == "ai"]
    assert "guide_url" not in ai
    assert ai["brief"].startswith("Falta contar qué pasa en la parte con IA 1.")
    assert ai["backdrop"] == clip_editor_vm.SEQ_BASE + clip_editor_vm.upload_path(_PHOTO_2)
    state._clip_ai_guides = {_ANALYSIS: {"source": _SOURCE, "shots": [[1, 2.5, 4.0]], "at": 1.0}}
    # read for another business: never shown here (review)
    state._clip_ai_guides_tenant = "c0000000-0000-4000-8000-0000000000aa"
    (ai,) = [b for b in state._clip_sequence().to_dict()["blocks"] if b["kind"] == "ai"]
    assert "guide_url" not in ai
    state._clip_ai_guides_tenant = str(_TENANT)
    (ai,) = [b for b in state._clip_sequence().to_dict()["blocks"] if b["kind"] == "ai"]
    assert ai["guide_url"] == clip_editor_vm.SEQ_BASE + _SOURCE
    assert (ai["guide_start"], ai["guide_end"]) == (2.5, 4.0)
    assert ai["guide_label"] == edit_sequence.GUIDE_LABEL
    # the poster of today is not touched
    assert state._clip_ai_poster(state._clip_ai_plan(block), 0) == clip_editor_vm.upload_path(
        _PHOTO_2
    )


@pytest.mark.usefixtures("ai_on")
def test_one_sequence_reads_the_blocks_pictures_once(
    refs_plan: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _state()
    _with_part(state, mode="reference", description="Uno")
    _with_part(state, mode="reference", description="Dos")
    state.clip_refs = [_ref("p", "photo", 1.0, key=_PHOTO)]
    refs_plan["parts"][0]["uses"] = {"photo": ["p"]}
    real = CreativeState._clip_block_thumbs
    calls: list[int] = []

    def counted(self: CreativeState) -> dict[str, str]:
        calls.append(1)
        return real(self)

    monkeypatch.setattr(CreativeState, "_clip_block_thumbs", counted)
    blocks = [b for b in state._clip_sequence().to_dict()["blocks"] if b["kind"] == "ai"]
    assert len(blocks) == 2 and all(b["brief"] for b in blocks)
    assert len(calls) == 1
    # the texts, effects and «slower» never go through the guides
    calls.clear()
    monkeypatch.setattr(
        CreativeState,
        "_clip_backdrop_ctx",
        lambda self, blocks: (_ for _ in ()).throw(AssertionError("no guides here")),
    )
    state._clip_sequence(guides=False)
    assert len(calls) == 1


@pytest.mark.usefixtures("ai_on")
def test_the_reader_reads_each_reel_once_on_the_server(
    reads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def tenant(self: CreativeState) -> UUID:
        return _TENANT

    monkeypatch.setattr(CreativeState, "_clip_preview_tenant", tenant)
    state = _state()
    _with_part(state, analysis_id=_ANALYSIS, shot_indexes=[0], mode="edit")
    asyncio.run(CreativeState.load_clip_ai_guides.fn(state))
    asyncio.run(CreativeState.load_clip_ai_guides.fn(state))
    assert reads == [_ANALYSIS]
    assert state._clip_ai_guides[_ANALYSIS]["source"] == _SOURCE
    assert state._clip_ai_guides_tenant == str(_TENANT)


@pytest.mark.usefixtures("ai_off")
def test_switch_off_nothing_changes(reads: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    async def tenant(self: CreativeState) -> UUID:
        raise AssertionError("never read off the switch")

    monkeypatch.setattr(CreativeState, "_clip_preview_tenant", tenant)
    state = _state()
    before = state._clip_sequence().to_json()
    state.clip_ai_parts = [{"uid": "p1", "plan": {"analysis_id": _ANALYSIS, "shot_indexes": [0]}}]
    state.clip_sequence = [ai_vm.token("p1"), _PHOTO_2]
    assert state.clip_ai_guide_key == ""
    asyncio.run(CreativeState.load_clip_ai_guides.fn(state))
    assert reads == []
    assert state._clip_sequence().to_json() == before


# -- the script's modes (node) -------------------------------------------------------------


def _core(body: str) -> Any:
    script = (
        f"const core = require({json.dumps(str(_ASSETS / 'edit-sequence-core.js'))});\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));\n"
    )
    assert _NODE is not None
    out = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


def _seq_block(guide: dict[str, Any] | None) -> dict[str, Any]:
    item = _ai_item(guide)
    item["src_end"] = 5.0
    photo = {"id": "f", "key": "f.jpg", "kind": "photo", "dur": 2.0}
    return edit_sequence.from_timeline(
        [photo, item], [], {"f.jpg": "/f.jpg"}, missing_text=ai_vm.MISSING_DESCRIPTION
    ).to_dict()


@needs_node
def test_the_guide_is_always_muted_and_holds_its_last_frame() -> None:
    seq = _seq_block(
        {
            "mode": "edit",
            "description": "x",
            "guide_url": "/s",
            "guide_start": 10.0,
            "guide_end": 12.0,
        }
    )
    got = _core(
        f"const s = {json.dumps(seq)}; const b = s.blocks[1];"
        " return [core.aiShows(b, 2.5, false), core.aiShows(b, 6.5, false),"
        " core.aiShows(s.blocks[0], 0.5, false)];"
    )
    assert got[0]["mode"] == "guide" and got[0]["muted"] is True
    assert got[0]["at"] == pytest.approx(10.5) and got[0]["hold"] is False
    # the part (5 s) is longer than the stretch (2 s): held on its last frame
    assert got[1]["mode"] == "guide" and got[1]["hold"] is True
    assert got[1]["at"] == pytest.approx(11.96)
    assert got[2]["mode"] == ""  # a photo of the owner: nothing of this


@needs_node
def test_a_guide_that_fails_falls_back_to_the_description() -> None:
    seq = _seq_block(
        {
            "mode": "edit",
            "description": "x",
            "guide_url": "/s",
            "guide_start": 0.0,
            "guide_end": 2.0,
        }
    )
    got = _core(f"const b = {json.dumps(seq)}.blocks[1]; return core.aiShows(b, 2.5, true);")
    assert got["mode"] == "brief" and got["muted"] is True
    no_reel = _seq_block({"mode": "reference", "description": ""})
    got = _core(f"const b = {json.dumps(no_reel)}.blocks[1]; return core.aiShows(b, 2.5, false);")
    assert got["mode"] == "brief"
    plain = _seq_block(None)  # the switch off: no guide fields, nothing new
    got = _core(f"const b = {json.dumps(plain)}.blocks[1]; return core.aiShows(b, 2.5, false);")
    assert got["mode"] == ""


@needs_node
def test_the_capsules_name_says_sin_sonido_and_the_pause_line() -> None:
    seq = _seq_block(
        {
            "mode": "edit",
            "description": "x",
            "guide_url": "/s",
            "guide_start": 0.0,
            "guide_end": 2.0,
        }
    )
    got = _core(
        f"const b = {json.dumps(seq)}.blocks[1];"
        " return [core.guideName(b, false, false), core.guideName(b, true, false),"
        " core.guideName(b, true, true), core.aiSaid(b, 'guide'), core.aiSaid(b, 'brief'),"
        " core.aiSaid(b, ''), core.aiSaid(b, 'guide', true)];"
    )
    assert got == [
        "Así lo hará la IA (guía del reel)",
        "Así lo hará la IA (guía del reel), sin sonido",
        "Así lo hará la IA (guía del reel), sin sonido. No es tu video final.",
        f"{_MARK}. Así lo hará la IA (guía del reel). No es tu video final.",
        f"{_MARK}. Así lo hará la IA (lo que contaste): x",
        "",
        # O4: paused with the sound on, the announcement says it is silent too
        f"{_MARK}. Así lo hará la IA (guía del reel), sin sonido. No es tu video final.",
    ]


@needs_node
def test_the_guides_wait_never_ends_paused_and_late_is_not_bad() -> None:
    got = _core(
        "return ["
        " core.guideWait({playing: false, ready: false, loading: true, rounds: 9}),"
        " core.guideWait({playing: false, ready: false, loading: false, rounds: 9}),"
        " core.guideWait({playing: true, ready: true, loading: false, rounds: 1}),"
        " core.guideWait({playing: true, ready: false, loading: true, rounds: 1}),"
        " core.guideWait({playing: true, ready: false, loading: true, rounds: 3}),"
        " core.guideWait({playing: true, ready: false, loading: false, rounds: 1})];"
    )
    # paused: never a verdict; playing: rounds while the network brings it, then «late»
    assert got == ["idle", "idle", "ready", "wait", "late", "late"]
    script = (_ASSETS / "edit-preview.js").read_text(encoding="utf-8")
    # «late» falls back for this visit only — only the `error` listener marks it bad
    late = script.split('else if (verdict === "late") {', 1)[1].split("}", 1)[0]
    assert "st.guideLate = seqVisit(st);" in late and "badGuides" not in late
    assert script.count("st.badGuides[url] = true;") == 1
    assert "if (!g || !play || g.readyState >= 2) {" in script  # armed only while playing
    # a new sequence tries its guides again
    assert "st.badGuides = {};" in script.split("function seqLoad", 1)[1].split("function ", 1)[0]


def test_the_fallback_is_said_and_the_fade_under_an_ai_part_is_dimmed() -> None:
    script = (_ASSETS / "edit-preview.js").read_text(encoding="utf-8")
    fell = script.split("function seqGuideFellBack", 1)[1].split("function ", 1)[0]
    assert 'st.saidKey = "";' in fell and "seqAiSay(host);" in fell
    assert 'if (region.textContent) region.textContent = "";' in script
    assert 'if (aiUnder) pic = under.backdrop || under.poster || "";' in script
    assert 'img.toggleAttribute("data-guide", !!pic && aiUnder);' in script
    css = (_ASSETS / "qualify-creative.css").read_text(encoding="utf-8")
    assert ".q-edit-seq [data-edit-seq-under][data-guide] { filter: saturate(0.4)" in css


def test_the_descriptions_words_are_white_for_both_themes() -> None:
    """Deivid, 2026-12-01: white-a12 instead of gray-11 (contrast on the light theme)."""
    css = (_ASSETS / "qualify-creative.css").read_text(encoding="utf-8")
    key = css.split(".q-edit-seq__brief-k {", 1)[1].split("}", 1)[0]
    assert "color: var(--white-a12);" in key
    assert "font-size: var(--font-size-1);" in key and "font-weight: 650;" in key
    assert (
        ".q-edit-seq__brief[data-empty] .q-edit-seq__brief-q"
        " { color: var(--white-a12); font-style: italic; }"
    ) in css
    brief = css.split("/* m-25188444 (design signed", 1)[1].split("@media (prefers-reduced", 1)[0]
    assert "gray-11" not in brief


def test_the_sound_button_never_reaches_the_guide() -> None:
    script = (_ASSETS / "edit-preview.js").read_text(encoding="utf-8")
    assert "g.muted = true; // D7: the reel never sounds" in script
    assert 'if (video && seqState(host).mode === "video") video.muted = !on;' in script
    # the guide is its own player, outside the two that take turns (and their sound)
    assert 'host.querySelector("video[data-edit-seq-guide]")' in script
    css = (_ASSETS / "qualify-creative.css").read_text(encoding="utf-8")
    assert "filter: saturate(0.4); opacity: 0.6;" in css
    assert (
        '.q-edit-seq[data-edit-state="playing"] .q-edit-seq__guide-stop { display: none; }' in css
    )
