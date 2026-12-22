"""The cutout drawer's words and rows (m-25042551 (b)), pure."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qualify_api.creative import product_cutouts as pc

from . import catalog_cutout_vm as vm

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _photo(state: str, media_id: str = "m1", **kw: object) -> vm.CutoutVM:
    return vm.CutoutVM(media_id=media_id, product_name="Shawarma", state=state, **kw)


@pytest.mark.parametrize(
    ("state", "badge", "text", "buttons"),
    [
        (pc.STATE_WORKING, ("Quitando el fondo…", "neutral"), vm.WORKING_ONE, ("", "")),
        (pc.STATE_READY, ("Foto por revisar", "warn"), vm.COMPARE, (vm.USE_WHOLE, vm.USE)),
        (pc.STATE_SECOND_WORKING, ("Quitando el fondo…", "neutral"), vm.WORKING_SECOND, ("", "")),
        (
            pc.STATE_SECOND_READY,
            ("Foto por revisar", "warn"),
            vm.SECOND_READY,
            (vm.USE_WHOLE, vm.USE),
        ),
        (
            pc.STATE_APPROVED,
            ("Con foto sin fondo", "ok"),
            vm.KEPT_PIECES,
            (vm.STOP_USING, vm.KEEP_USING),
        ),
        (
            pc.STATE_REJECTED,
            ("Con tu foto completa", "neutral"),
            vm.COMPARE,
            (vm.USE_WHOLE, vm.USE),
        ),
        (
            pc.STATE_NOTHING_WORKED,
            ("Con tu foto completa", "neutral"),
            vm.NOTHING_WORKED,
            ("", vm.UNDERSTOOD),
        ),
    ],
)
def test_each_state_says_its_badge_text_and_buttons(
    state: str, badge: tuple[str, str], text: str, buttons: tuple[str, str]
) -> None:
    photo = _photo(state)
    assert vm.badge_of(photo, ended="") == badge
    assert vm.body_text(photo, ended="", several=False) == text
    assert vm.button_labels(photo) == buttons


def test_ready_offers_the_other_way_only_while_it_is_free() -> None:
    assert vm.button_labels(_photo(pc.STATE_READY, can_try_other_way=True))[0] == vm.TRY_OTHER


def test_the_working_text_follows_how_many_and_how_long() -> None:
    working = pc.STATE_WORKING
    assert vm.working_text(working, several=True, slow=False) == vm.WORKING_SEVERAL
    assert vm.working_text(working, several=True, slow=True) == vm.WORKING_SLOW


def test_slow_is_over_two_minutes() -> None:
    def view(seconds: int) -> vm.CutoutVM:
        photo = SimpleNamespace(
            media_id=uuid4(),
            product_id=uuid4(),
            product_name="S",
            object_key="k",
            is_primary=True,
        )
        return vm.build_cutout_vm(
            SimpleNamespace(
                photo=photo,
                state=pc.STATE_WORKING,
                cutout=None,
                can_try_other_way=False,
                can_request=False,
                working_since=NOW - timedelta(seconds=seconds),
            ),
            now=NOW,
        )

    assert view(119).slow is False and view(121).slow is True


def test_the_queue_is_what_waits_with_the_deferred_last() -> None:
    photos = [
        _photo(pc.STATE_READY, "a"),
        _photo(pc.STATE_APPROVED, "b"),
        _photo(pc.STATE_SECOND_READY, "c"),
    ]
    assert [p.media_id for p in vm.to_review(photos)] == ["a", "c"]
    assert [p.media_id for p in vm.to_review(photos, ["a"])] == ["c", "a"]


def test_the_counter() -> None:
    assert vm.subtitle("S", queue_total=1, remaining=1) == "S"
    assert vm.subtitle("S", queue_total=4, remaining=3) == "S · Quedan 3"
    assert vm.subtitle("S", queue_total=4, remaining=1) == "S · Es la última"


def test_tiles_cards_alts_and_addresses() -> None:
    retry = _photo(pc.STATE_NOTHING_WORKED, can_request=True)
    assert vm.tile_kind(retry) == vm.TILE_RETRY
    assert vm.tile_kind(_photo(pc.STATE_NONE)) == vm.TILE_REQUEST
    assert "1 foto sin fondo" in vm.card_text(1) and "22 fotos" in vm.card_text(22)
    assert vm.cutout_alt("S", pc.STATE_READY) == "Foto sin fondo de S, por revisar"
    query = {"volver": "/create", "producto": "p", "flujo": "producto", "paso": "3"}
    assert vm.cutout_href(query, media_id="m") == "/catalog?volver=%2Fcreate&recorte=m"
    assert vm.cutout_href({}, queue=True) == "/catalog?recortes=1"
    assert vm.cutout_href({"recorte": "m"}) == "/catalog"


def _owner_texts() -> dict[str, str]:
    """Every sentence the owner can read: the constants, the built ones and the errors."""
    internal = {"ONE_PARAM", "QUEUE_PARAM"}  # the address, not words
    texts = {
        name: value
        for name, value in vars(vm).items()
        if name.isupper() and name not in internal and isinstance(value, str)
    }
    texts |= {f"end {key}": value for key, value in vm._END_TEXT.items()}
    texts |= {f"card {n}": vm.card_text(n) for n in (1, 7)}
    texts["alt"] = vm.cutout_alt("Arepa", pc.STATE_READY)
    errors = [pc.ProductCutoutError]
    for error in errors:  # grows as it goes: subclasses of subclasses too
        errors += error.__subclasses__()
    texts |= {error.__name__: error.message for error in errors}
    return texts


def test_no_owner_text_says_recorte() -> None:
    texts = _owner_texts()
    assert {"TITLE", "DailyCapReached", "CutoutsOff", "end queue_done"} <= set(texts)
    assert {name: text for name, text in texts.items() if "recort" in text.lower()} == {}
