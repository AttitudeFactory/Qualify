"""The product cutout's pure parts (m-25042551): the key rule, the cut, its automatic check,
the outline and the price. Synthetic images only."""

from __future__ import annotations

import io
from decimal import Decimal

import numpy as np
import pytest
from PIL import Image

from qualify_creative import product_cutout as pc
from qualify_creative.pricing import JsonPricingTable

RED = (200, 40, 30)
BOTTLE_GREEN = (10, 140, 50)


def _png(pixels: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(pixels.astype(np.uint8), mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _scene(background: tuple[int, int, int], product: tuple[int, int, int] = RED) -> np.ndarray:
    """A 200×200 image with a 100×100 product in the middle."""
    pixels = np.zeros((200, 200, 3), dtype=np.float32) + np.array(background, dtype=np.float32)
    pixels[50:150, 50:150] = product
    return pixels


def _rgba(result: pc.ProductCut) -> np.ndarray:
    image = Image.open(io.BytesIO(result.data))
    assert image.format == "WEBP" and image.mode == "RGBA"
    return np.asarray(image)


# --- the key rule ---


def test_green_is_the_key_unless_the_centre_is_saturated_green() -> None:
    photo = _scene((240, 240, 240))
    assert pc.choose_key(Image.fromarray(photo.astype(np.uint8))) == pc.KEY_GREEN
    photo[60:100, 60:100] = BOTTLE_GREEN  # 11 % of the central 120×120
    assert pc.choose_key(Image.fromarray(photo.astype(np.uint8))) == pc.KEY_MAGENTA


@pytest.mark.parametrize(("side", "key"), [(12, pc.KEY_GREEN), (24, pc.KEY_MAGENTA)])
def test_the_line_is_two_per_cent_of_the_centre(side: int, key: str) -> None:
    photo = _scene((240, 240, 240))
    photo[90 : 90 + side, 90 : 90 + side] = BOTTLE_GREEN  # 1 % and 4 % of 120×120
    assert pc.choose_key(Image.fromarray(photo.astype(np.uint8))) == key


def test_green_outside_the_centre_and_pale_green_do_not_count() -> None:
    photo = _scene((240, 240, 240))
    photo[:30] = BOTTLE_GREEN  # a plant behind the product
    photo[60:140, 60:140] = (150, 185, 90)  # lettuce: green, not saturated
    assert pc.choose_key(Image.fromarray(photo.astype(np.uint8))) == pc.KEY_GREEN


def test_blue_is_never_a_key() -> None:
    assert set(pc.KEYS) == {pc.KEY_GREEN, pc.KEY_MAGENTA}
    assert pc.other_key(pc.KEY_GREEN) == pc.KEY_MAGENTA
    assert pc.other_key(pc.KEY_MAGENTA) == pc.KEY_GREEN


def test_the_request_names_the_key_and_the_authorized_model() -> None:
    params = pc.cutout_params(Image.new("RGB", (64, 64), RED), pc.KEY_MAGENTA)
    assert params["model"] == "dola-seedream-5-0-pro-260628" and params["size"] == "1K"
    assert "pure magenta background (#FF00FF)" in str(params["prompt"])
    assert "pure green background (#00FF00)" in pc.cutout_prompt(pc.KEY_GREEN)
    (image,) = params["images"]  # type: ignore[misc]
    assert image.startswith("data:image/jpeg;base64,")


# --- the cut ---


@pytest.mark.parametrize(
    ("key", "background"), [(pc.KEY_GREEN, (6, 230, 45)), (pc.KEY_MAGENTA, (252, 25, 235))]
)
def test_the_product_stays_and_the_background_goes(
    key: str, background: tuple[int, int, int]
) -> None:
    pixels = _scene(background)
    # a soft edge half way to the key: the halo every anti-aliased product has
    pixels[49, 50:150] = (np.array(RED) + np.array(background)) / 2
    result = pc.cut(_png(pixels), key)
    rgba = _rgba(result)
    assert (rgba[..., 3] > 250).sum() >= 98 * 98
    assert (rgba[..., 3] > 128).sum() >= 100 * 100 - 4  # only the corners are rounded
    assert result.key_left == 0
    solid = np.abs(rgba[..., :3].astype(int) - np.array(RED)).max(axis=2) <= 1
    assert (rgba[..., 3] > 0).sum() == (solid & (rgba[..., 3] > 0)).sum()  # no rim at all
    seen = rgba[rgba[..., 3] > 25][:, :3].astype(int)
    excess = (
        seen[:, 1] - np.maximum(seen[:, 0], seen[:, 2])
        if key == pc.KEY_GREEN
        else np.minimum(seen[:, 0], seen[:, 2]) - seen[:, 1]
    )
    assert excess.max() <= 0  # nothing visible keeps the key's tint
    left, top, right, bottom = result.bbox
    assert (left, right) == pytest.approx((0.23, 0.77), abs=0.01)
    assert (top, bottom) == pytest.approx((0.225, 0.77), abs=0.01)


def test_a_painted_shadow_in_the_keys_tone_goes_too() -> None:
    pixels = _scene((0, 235, 40))
    pixels[150:170, 40:160] = (5, 90, 20)  # dark green: far from the key in distance
    rgba = _rgba(pc.cut(_png(pixels), pc.KEY_GREEN))
    assert rgba.shape[0] <= 110  # trimmed at the product: no shadow row survived


def test_a_pocket_of_key_inside_the_product_is_cut() -> None:
    pixels = _scene((0, 235, 40))
    pixels[90:110, 90:110] = (0, 235, 40)  # the gap between two bottles
    result = pc.cut(_png(pixels), pc.KEY_GREEN)
    hole = _rgba(result)[..., 3] < 5
    assert hole[49:60, 49:60].all()  # the middle of the pocket
    assert (_rgba(result)[..., 3] > 128).sum() == pytest.approx(100 * 100 - 20 * 20, rel=0.01)


def test_the_product_at_the_images_edge_is_not_wrapped_around() -> None:
    pixels = np.zeros((200, 200, 3), dtype=np.float32) + np.array((0, 235, 40))
    pixels[60:140, :60] = (120, 160, 60)  # touches the left edge, slightly green
    rgba = _rgba(pc.cut(_png(pixels), pc.KEY_GREEN))
    # the right edge is background: it must not count as «near» for the left edge's pixels,
    # which would lose their own green
    middle = rgba[rgba.shape[0] // 2, 0]
    assert tuple(middle[:3]) == (120, 160, 60)


def test_a_serrated_edge_is_feathered_without_growing() -> None:
    pixels = _scene((0, 235, 40), (40, 40, 45))
    pixels[150:154, 50:150:2] = (5, 90, 20)  # a shadow taken out in steps of one pixel
    pixels[150:154, 51:150:2] = (40, 40, 45)
    alpha = _rgba(pc.cut(_png(pixels), pc.KEY_GREEN))[..., 3]
    ragged = np.abs(np.diff(alpha[-8:].astype(int), axis=1)) > 200
    assert not ragged[:, 8:-8].any()
    assert (alpha > 0).sum() <= 100 * 104


def test_loose_specks_go_and_a_second_item_stays() -> None:
    pixels = _scene((0, 235, 40))
    pixels[60:90, 165:185] = RED  # a small cup beside the tray
    for y in (20, 100, 180):
        pixels[y : y + 3, 20:23] = (40, 40, 40)
    result = pc.cut(_png(pixels), pc.KEY_GREEN)
    assert (_rgba(result)[..., 3] > 128).sum() == pytest.approx(100 * 100 + 30 * 20, rel=0.01)
    assert result.bbox[0] == pytest.approx(0.23, abs=0.01)  # the specks at x=20 are gone


# --- the rule ---


def _photo(centre: tuple[int, int, int] = RED) -> Image.Image:
    return Image.fromarray(_scene((240, 240, 240), centre).astype(np.uint8))


def _with_key_inside(side: int) -> bytes:
    pixels = _scene((0, 235, 40))
    pixels[100 - side // 2 : 100 + side // 2, 100 - side // 2 : 100 + side // 2] = (20, 120, 45)
    return _png(pixels)


def test_a_clean_cut_may_be_shown() -> None:
    verdict = pc.judge_cut(_photo(), _png(_scene((0, 235, 40))), pc.KEY_GREEN)
    assert verdict.problem is None and verdict.retry_key is None and verdict.cut is not None


def test_the_key_left_in_the_product_asks_for_the_other_key() -> None:
    verdict = pc.judge_cut(_photo(), _with_key_inside(20), pc.KEY_GREEN)  # 4 % of the product
    assert verdict.cut is not None and verdict.cut.key_left == pytest.approx(0.04, abs=0.005)
    assert (verdict.problem, verdict.retry_key) == (pc.KEY_LEFT, pc.KEY_MAGENTA)


def test_a_trace_of_key_is_accepted() -> None:
    verdict = pc.judge_cut(_photo(), _with_key_inside(8), pc.KEY_GREEN)  # 0.6 %
    assert verdict.problem is None


def test_magenta_is_not_tried_on_a_purple_product() -> None:
    purple = _photo((120, 50, 200))
    assert not pc.key_allowed(purple, pc.KEY_MAGENTA)
    verdict = pc.judge_cut(purple, _with_key_inside(20), pc.KEY_GREEN)
    assert verdict.problem == pc.KEY_LEFT and verdict.retry_key is None


def test_a_green_and_purple_product_has_no_key() -> None:
    photo = np.asarray(_photo((120, 50, 200))).copy()
    photo[60:100, 60:100] = BOTTLE_GREEN
    assert pc.choose_key(Image.fromarray(photo)) is None


def test_clear_glass_goes_straight_to_the_outline() -> None:
    verdict = pc.judge_cut(_photo(), _with_key_inside(60), pc.KEY_GREEN)  # 36 %
    assert verdict.problem == pc.KEY_LEFT and verdict.retry_key is None


def test_a_background_that_is_not_the_key_is_worth_the_other_one() -> None:
    dark = pc.judge_cut(_photo(), _png(_scene((10, 110, 30))), pc.KEY_GREEN)  # green, but far
    white = pc.judge_cut(_photo(), _png(_scene((255, 255, 255))), pc.KEY_GREEN)
    for verdict in (dark, white):
        assert verdict.cut is None and verdict.problem == pc.BACKGROUND_NOT_KEY
        assert verdict.retry_key == pc.KEY_MAGENTA


def test_the_better_attempt_is_kept_not_the_last() -> None:
    assert pc.best_attempt([0.02, 0.05]) == 0
    assert pc.best_attempt([0.05, 0.02]) == 1
    assert pc.best_attempt([0.05, 0.05]) == 0
    assert pc.best_attempt([0.05, None]) == 0  # nothing could be cut of the second
    assert pc.best_attempt([0.49, 0.47]) is None  # glass: neither is worth showing
    assert pc.best_attempt([None]) is None and pc.best_attempt([]) is None


@pytest.mark.parametrize(
    ("pixels", "code"),
    [
        (_scene((255, 255, 255)), pc.BACKGROUND_NOT_KEY),  # the prompt was ignored
        (_scene((255, 0, 255)), pc.BACKGROUND_NOT_KEY),  # the other key
        (np.zeros((200, 200, 3)) + np.array((0, 255, 0)), pc.NO_PRODUCT),
    ],
)
def test_an_image_that_is_not_a_cut_is_refused(pixels: np.ndarray, code: str) -> None:
    with pytest.raises(pc.CutoutError) as error:
        pc.cut(_png(pixels), pc.KEY_GREEN)
    assert error.value.code == code


def test_bytes_that_are_not_an_image_are_refused() -> None:
    with pytest.raises(pc.CutoutError) as error:
        pc.cut(b"no", pc.KEY_GREEN)
    assert error.value.code == pc.UNREADABLE_IMAGE


# --- the outline ---


def _answer(*polygons: list[tuple[float, float]]) -> dict[str, object]:
    return {
        "polygons": [{"label": "x", "points": [{"x": x, "y": y} for x, y in p]} for p in polygons]
    }


SQUARE = [(0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)]


def test_the_outline_masks_the_real_photo() -> None:
    photo = Image.fromarray(_scene((240, 240, 240)).astype(np.uint8))
    result = pc.outline_cut(photo, pc.validate_outline(_answer(SQUARE)))
    rgba = _rgba(result)
    assert result.key_left is None and result.coverage == pytest.approx(0.25, abs=0.01)
    assert tuple(rgba[rgba.shape[0] // 2, rgba.shape[1] // 2]) == (*RED, 255)
    assert rgba[0, 0, 3] == 0


def test_overlapping_polygons_in_any_direction_add_up() -> None:
    photo = Image.new("RGB", (200, 200), RED)
    reverse = [(0.5, 0.5), (0.5, 0.9), (0.9, 0.9), (0.9, 0.5)]
    result = pc.outline_cut(photo, pc.validate_outline(_answer(SQUARE, reverse)))
    assert result.coverage == pytest.approx(0.25 + 0.16 - 0.0625, abs=0.01)


def test_the_outline_is_clamped_and_small_scraps_are_dropped() -> None:
    outline = pc.validate_outline(
        _answer([(-1, 0), (2, 0), (0.5, 3)], [(0, 0), (0.01, 0), (0, 0.01)], [(0, 0), (1, 1)])
    )
    assert outline == (((0.0, 0.0), (1.0, 0.0), (0.5, 1.0)),)


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"polygons": []},
        {"polygons": [{"points": [{"x": "a", "y": 0}]}]},
        _answer([(float("nan"), 0), (1, 0), (1, 1)]),
        None,
    ],
)
def test_an_unusable_outline_is_refused(answer: object) -> None:
    with pytest.raises(pc.CutoutError) as error:
        pc.validate_outline(answer)
    assert error.value.code == pc.BAD_OUTLINE


def test_a_turned_photo_is_read_upright() -> None:
    image = Image.new("RGB", (40, 20), RED)
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    image.save(buf, format="JPEG", exif=exif)
    assert pc.decode_photo(buf.getvalue()).size == (20, 40)


# --- the price ---


def test_one_attempt_is_quoted_at_the_price_of_one_1k_image() -> None:
    table = pc.pricing_table()
    assert table.version == "v11"
    assert pc.cutout_quote_usd() == Decimal("0.045") == pc.cutout_real_cost_usd(1)
    assert pc.cutout_real_cost_usd(0) == Decimal(0)


def test_v11_only_adds_the_cutout() -> None:
    old, new = JsonPricingTable("v10")._entries, JsonPricingTable("v11")._entries
    added = dict(new[pc.CUTOUT_MODEL])
    assert added.pop(pc.CUTOUT_UNIT)
    assert {**new, pc.CUTOUT_MODEL: added} == old
