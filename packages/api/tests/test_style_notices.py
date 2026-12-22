"""What the owner reads when a publication missed the brand's style (m-25192166)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline import style_notices as notices
from qualify_api.creative.image_pipeline import style_run
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX, DraftDetail, DraftWarning

CODES = (
    style_run.NO_RECIPE,
    style_run.DOES_NOT_FIT,
    style_run.FILE_MISSING,
    style_run.STYLE_UNREADABLE,
    style_run.TEXTS_REFUSED,
    style_run.DRAWING_REFUSED,
    style_run.RENDER_FAILED,
    style_run.FAILED,
)


def _params(code: str, detail: str = "") -> dict[str, Any]:
    return style_run.StyleFallback(code, detail).params()


@pytest.mark.parametrize(
    ("code", "detail", "text"),
    [
        (style_run.NO_RECIPE, "square: no recipe", notices.NO_DESIGN_TEXT),
        (style_run.DOES_NOT_FIT, "price", notices.DOES_NOT_FIT_TEXT),
        (style_run.FILE_MISSING, "the brand's logo: FileNotFoundError", notices.LOGO_GONE_TEXT),
        (style_run.FILE_MISSING, "the brand's logo", notices.LOGO_GONE_TEXT),  # an empty file
        (style_run.FILE_MISSING, "the brand's logo: TimeoutError", notices.AGAIN_TEXT),
        (style_run.FILE_MISSING, "the product's cutout: ObjectNotFound", notices.CUTOUT_GONE_TEXT),
        (style_run.FILE_MISSING, "a photo of the style: ObjectNotFound", notices.PHOTO_GONE_TEXT),
        (style_run.FILE_MISSING, "a photo of the style: ReadTimeout", notices.AGAIN_TEXT),
        (style_run.FILE_MISSING, "the style draws a medium that is gone", notices.PHOTO_GONE_TEXT),
        *((code, "x", notices.AGAIN_TEXT) for code in CODES[3:]),
        ("a code of tomorrow", "", notices.AGAIN_TEXT),
    ],
)
def test_each_reason_has_its_sentence(code: str, detail: str, text: str) -> None:
    assert notices.fallback_text(_params(code, detail)) == text


def test_nothing_is_said_of_a_piece_that_missed_nothing() -> None:
    assert notices.fallback_text(None) == notices.fallback_text({}) == ""
    assert notices.style_notice([SimpleNamespace(params={"composer": "brand_still"})]) is None


def test_every_sentence_says_what_happened_first_and_one_next_step() -> None:
    texts = [v for k, v in vars(notices).items() if k.endswith("_TEXT")]
    assert len(texts) == 6
    for text in texts:
        assert text.startswith("Esta publicación salió sin el estilo de tu marca: ")
        assert text.count(". ") == 1 and text.endswith(".") and len(text) < 200


def _detail(*media: dict[str, Any] | None, **over: Any) -> DraftDetail:
    fields: dict[str, Any] = {
        name: None for name in DraftDetail.__dataclass_fields__ if name != "media"
    }
    rows = tuple(SimpleNamespace(params=p, position=i) for i, p in enumerate(media))
    return DraftDetail(**{**fields, "media": rows, **over})


def test_the_piece_says_it_once_beside_its_other_notices() -> None:
    price = {"composition_warnings": [{"code": "price", "detail": "El precio no cupo."}]}
    missed = _params(style_run.NO_RECIPE)
    detail = _detail({**price, **missed}, missed)
    assert detail.warnings == (
        DraftWarning("price", "El precio no cupo."),
        DraftWarning("brand_style:no_recipe", notices.NO_DESIGN_TEXT),
    )
    assert _detail({}, None).warnings == ()


@pytest.mark.parametrize(
    ("cause", "step"),
    [
        ("brand_style:no_recipe", notices.KEPT_NO_DESIGN_STEP),
        ("brand_style:does_not_fit", notices.KEPT_NO_DESIGN_STEP),
        ("brand_style:render_failed", notices.KEPT_AGAIN_STEP),
        ("render_error", ""),
        ("", ""),
    ],
)
def test_a_piece_that_stays_says_what_to_do(cause: str, step: str) -> None:
    assert notices.kept_step(cause) == step


def test_the_planner_says_it_beside_its_approve_button() -> None:
    from qualify_api.planner.draft_post_reader import _style_note

    kept = f"{KEPT_PREVIOUS_PREFIX} esta vez no pudimos usar el estilo de tu marca."
    image = SimpleNamespace(params=_params(style_run.FAILED))
    plain = SimpleNamespace(params={"composer": "layer_still"})
    assert _style_note(SimpleNamespace(failure_detail=None), [image]) == notices.AGAIN_TEXT
    assert _style_note(SimpleNamespace(failure_detail=kept), [plain]) == kept
    assert _style_note(SimpleNamespace(failure_detail="otra cosa"), [plain]) == ""


def test_the_kits_letter_and_colours_are_not_missed_on_a_styled_piece() -> None:
    kit = {
        "composition_warnings": [
            {"code": "brand_font_default", "detail": "letra"},
            {"code": "brand_colors_default", "detail": "colores"},
            {"code": "price_not_printed", "detail": "precio"},
        ]
    }
    style, today = {"composer": "brand_still"}, {"composer": "layer_still"}
    assert [w.detail for w in _detail({**kit, **style}, style).warnings] == ["precio"]
    # one image with today's look is enough for them to be true
    for media in (({**kit, **style}, today), ({**kit, **today},), (kit,)):
        assert [w.detail for w in _detail(*media).warnings] == ["letra", "colores", "precio"]
