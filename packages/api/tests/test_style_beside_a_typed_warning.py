"""What may be printed while a warning that the owner typed is only in the notice (m-25042550): the
product's name, its price, the theme of the scene, a closed list and their other warnings. Nothing
else, whatever it says: no list of words tells what a warning makes unsafe."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from typing import Any

import pytest

from qualify_api.creative.image_pipeline.style_layer import (
    _SAFE_TITLES,
    NEUTRAL,
    NEUTRAL_WHATSAPP,
    left_out,
)
from qualify_api.creative.image_pipeline.style_notices import left_out_notices

from .test_image_style_run import (  # noqa: F401 - `on` and `no_generation` are autouse
    Context,
    Scene,
    _missed,
    _typed,
    idea_scene,
    no_generation,
    on,
)
from .test_style_beside_a_warning import _story
from .test_style_layer import _run, _style, a_label
from .test_style_units import _drawn, _idea
from .test_style_warnings import FORMATS, _sold

HONEY = "No apta para menores\nde un año"
PEANUT = "Con maní\nno apta para alérgicos"
CANDLE = "Nunca la dejes\nsin vigilancia"
#: what no list of words knows that the warning makes unsafe
UNSAFE = [
    ("Miel Clara", HONEY, "Endulza el tetero."),
    ("Miel Clara", HONEY, "Dáselo a los más chiquitos."),
    ("Miel Clara", HONEY, "Mi nieto lo adora desde los seis meses."),
    ("Galletas Miga", PEANUT, "Las favoritas de los peques."),
    ("Vela Bruma", CANDLE, "Déjala prendida toda la noche."),
]


def _label(text: str, _who: str) -> dict[str, Any]:
    text = text.removesuffix(".")
    return a_label("advertencia" if text in (HONEY, PEANUT, CANDLE) else "cliente")


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("where", ["typed", "described"])
@pytest.mark.parametrize(("name", "warning", "unsafe"), UNSAFE)
def test_nothing_open_is_printed_beside_it(
    name: str, warning: str, unsafe: str, where: str, fmt: str
) -> None:
    typed, described = (f"{unsafe} {warning}", "") if where == "typed" else (warning, unsafe)
    request, piece = _sold(name, described, fmt, description=unsafe)
    request = replace(request, owner_words=(typed,))
    result, client = _run(request, piece, labels=_label)
    assert result.fallback_reason is None and len(client.requests) == 1
    drawn = json.dumps(result.content, ensure_ascii=False)
    assert name in drawn.replace("|", " ") and unsafe[:-1] not in drawn
    left = left_out(request, result.recipe, result.content, result.labels)
    # of the description, only that it is out
    quoted = {unsafe[:-1], warning} if where == "typed" else {warning}
    assert {one["text"].removesuffix(".") for one in left} == quoted
    assert [one.get("removed", False) for one in left if "warning" in one] == [where != "typed"]


@pytest.mark.parametrize(("name", "warning", "unsafe"), UNSAFE)
def test_with_its_warning_on_the_piece_all_comes_back(name: str, warning: str, unsafe: str) -> None:
    """The owner writes it on one line, and shorter."""
    short = "Con maní." if warning == PEANUT else f"{warning.splitlines()[0]}."
    request, piece = _sold(name, "", description=unsafe)
    request = replace(request, owner_words=(f"{unsafe} {short}",))
    kinds = {short: a_label("advertencia")}
    result, _ = _run(request, piece, piece, labels=lambda text, _who: kinds.get(text, a_label()))
    assert result.fallback_reason is None and f"{unsafe} {short}" in _drawn(result)
    assert left_out(request, result.recipe, result.content, result.labels) == []


def test_the_owner_reads_the_warning_first_and_every_sentence_that_went_out(monkeypatch) -> None:
    first, second = _notices(monkeypatch, f"Es de roble. Dura años. {HONEY}")
    assert "esta advertencia tuya" in first and "Por eso quitamos otras frases." in first
    assert "Tampoco pusimos en la imagen 2 frases más. La primera: «Dura años»" in second


@pytest.mark.parametrize("described", ["Endulza el tetero. Asiento ancho.", "Asiento\nancho"])
def test_the_description_of_the_product_is_not_quoted_as_typed(monkeypatch, described) -> None:
    [only] = _notices(monkeypatch, HONEY, described)
    assert "No apta para menores / de un año" in only and "Por eso quitamos otras frases." in only
    first, second = _notices(monkeypatch, f"Es de roble. {HONEY}", described)
    assert first == only and "Tampoco pusimos en la imagen esto: «Es de roble»" in second


def _notices(monkeypatch, typed: str, described: str = "Endulza el tetero.") -> tuple[str, ...]:
    scene = Scene(monkeypatch, context=Context(_style(library_version=3)), brief=_typed(typed))
    scene.context.description = described
    scene.claude.client.labels = _label
    outcome = scene.make()
    assert _missed(outcome) is None, outcome.media[0].params
    return left_out_notices(outcome.media)


# -- whatever the owner and the models say ---------------------------------------------------------

WORDS = (
    "endulza el tetero dáselo a los más chiquitos peques nieto adora desde seis meses prendida "
    "toda noche rico sano para todos bebé abuela siempre fresco"
).split()
SPOKEN = {*NEUTRAL, *NEUTRAL_WHATSAPP, *_SAFE_TITLES.values()}
SCENE = "Un frasco de vidrio en la mesa, no apto para bebés"
THEME = "Un frasco de vidrio"


def _sentence(rnd: random.Random) -> str:
    return " ".join(rnd.choices(WORDS, k=rnd.randint(1, 6))).capitalize() + "."


def test_every_text_is_in_the_closed_list() -> None:
    drawn = [_random_piece(random.Random(seed)) for seed in range(300)]
    assert drawn.count("idea") > 40 and sum(map(bool, drawn)) - drawn.count("idea") > 80, drawn


def _random_piece(rnd: random.Random) -> str | None:
    """The recipe of a piece with nothing but what the list has; None when it is today's design: a
    warning of theirs has no room."""
    said = [_sentence(rnd) for _ in range(rnd.randint(1, 4))]
    kinds = {x: rnd.choice(["cliente", "consejo", "cliente", "advertencia", "app"]) for x in said}
    kinds |= {HONEY: "advertencia", "no apto para bebés": "advertencia"}
    used = rnd.random() < 0.5
    ours = [_sentence(rnd).removesuffix(".") for _ in range(4)] + said + [" ".join(said), "Ven hoy"]
    product, name = rnd.random() < 0.6, "Miel Clara"

    def label(text: str, _who: str) -> dict[str, Any]:
        if text.startswith(THEME):
            return a_label("escena", THEME)
        kind = kinds.get(text) or kinds.get(text.removesuffix(".")) or "cliente"
        return a_label(kind, usa=used and kind == "consejo")

    texts = {"kicker": rnd.choice(ours), "ticker": rnd.sample(ours, 2)}
    if product:
        described = said[: rnd.randint(0, len(said))]
        title = rnd.choice([f"{name}|", f"{name}|{ours[0][:14]}"])
        body = rnd.choice(ours)
        request, piece = _sold(
            name, " ".join(described), rnd.choice(FORMATS), title=title, description=body
        )
        piece.content[0].input["pieza"] |= {"ticker": texts["ticker"]}
        typed = " ".join([*(x for x in said if x not in described), HONEY])
    else:
        typed = f"{SCENE}. {' '.join(said)}"
        title = rnd.choice([THEME, "Un frasco|de vidrio", ours[1][:20], "Ven|hoy"])
        extra = {"idea__kicker": texts["kicker"], "ticker": texts["ticker"]}
        request, piece = _idea(typed, title, rnd.choice(ours), **extra)
        request = replace(request, scene_words=True)
    request = replace(request, owner_words=(typed,))
    result, _client = _run(request, piece, piece, labels=label)
    if result.recipe is None:
        return None
    warnings = [x for x, kind in kinds.items() if kind == "advertencia"]
    allowed = {x.casefold() for x in {*SPOKEN, *([name] if product else [THEME, "Un frasco"])}}
    for value in result.written.values():
        for text in value if isinstance(value, list) else [value]:
            text = " ".join(text.replace("|", " ").split()) if isinstance(text, str) else str(text)
            rest = text
            for warning in sorted(warnings, key=len, reverse=True):
                rest = rest.replace(warning, "")
            assert not rest.strip() or text.casefold() in allowed, (text, typed)
    return result.recipe


BABY = "Un bebé con miel en la mesa, no apta para menores de un año"


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("title", ["Un bebé|con miel", "Un bebé|", "Miel Clara|", "Escríbenos|"])
def test_the_title_of_a_product_is_its_name_and_never_the_theme(title: str, fmt: str) -> None:
    request, piece = _sold("Miel Clara", "", fmt, title=title, kicker="Un bebé con miel")
    request = replace(request, owner_words=(BABY,), scene_words=True)
    result, client = _run(request, piece, labels=_baby)
    assert result.fallback_reason is None and len(client.requests) == 1
    assert result.content["product"]["title"].replace("|", " ").strip() == "Miel Clara"
    assert "bebé" not in json.dumps(result.content, ensure_ascii=False)


@pytest.mark.parametrize("title", ["Un bebé|con miel", "Escríbenos|", "Ven a verla|con calma"])
def test_a_title_that_is_not_of_the_product_s_recipe_is_its_name_too(title: str) -> None:
    request, piece = _story("Miel Clara", title)
    request = replace(request, owner_words=(BABY,), scene_words=True, product_description="")
    result, client = _run(request, piece, labels=_baby)
    assert result.recipe == "story" and len(client.requests) == 1
    assert result.content["story"]["title"].replace("|", " ").strip() == "Miel Clara"


def test_a_product_whose_name_cannot_be_written_has_no_theme_either() -> None:
    request, piece = _story("Miel Clara", "Un bebé|con miel")
    [product] = request.base.products
    nameless = replace(request.base, products=(replace(product, name="<>"),))
    request = replace(request, base=nameless, owner_words=(BABY,), scene_words=True)
    result, _ = _run(replace(request, product_description=""), piece, piece, labels=_baby)
    assert "bebé" not in json.dumps(result.content, ensure_ascii=False)


def test_without_a_product_the_theme_stays() -> None:
    request, piece = _idea(BABY, "Un bebé|con miel")
    result, _ = _run(replace(request, scene_words=True), piece, labels=_baby)
    assert result.content["idea"]["title"].replace("|", " ") == "Un bebé con miel"


def _baby(text: str, _who: str) -> dict[str, Any]:
    scene = text.startswith("Un bebé")
    return a_label("escena", "Un bebé con miel") if scene else a_label("advertencia")
