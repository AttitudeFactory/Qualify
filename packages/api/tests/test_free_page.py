"""The HTML of a free design: only what was checked is drawn, and no figure is the model's."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qualify_api.creative.image_pipeline.free_page import TAGS, build_page, read_answer

MANIFEST = Path(__file__).parents[2] / "render/templates/free_still/manifest.json"
FACTS = {"precio": "$ 5", "producto": "Shawarma"}


def _page(document: str):  # noqa: ANN202
    return build_page(document, FACTS, {"logo", "plato"})


def test_the_form_the_template_takes() -> None:
    page = _page(
        '<!doctype html><html lang="es"><head><meta charset="utf-8"><title>x</title>'
        "<style>.a{color:red}</style><style>.b{background:url(asset:plato)}</style></head>"
        '<body class="a"><img src="asset:logo" alt="Logo de 1990"><p>Hoy {{ precio }}</p></body>'
    )
    assert not page.problems
    assert page.html == (
        '<!doctype html><html lang="es"><head><style>.a{color:red}\n'
        '.b{background:url(asset:plato)}</style></head><body class="a">'
        '<img src="asset:logo"><p>Hoy $ 5</p></body></html>'
    )
    assert page.keys == ["precio"] and page.text == "Hoy $ 5"


def test_facts_are_escaped() -> None:
    page = build_page("<p>{{a}}</p>", {"a": "<b onclick=x>1</b>"}, ())
    assert "&lt;b onclick=x&gt;1&lt;/b&gt;" in page.html and not page.problems


def test_the_tags_are_the_ones_of_the_template() -> None:
    raw = json.loads(MANIFEST.read_text("utf-8"))

    def lists(value: object) -> list[list[str]]:
        if isinstance(value, dict):
            return [found for inner in value.values() for found in lists(inner)]
        return [value] if isinstance(value, list) and "fegaussianblur" in value else []

    assert [set(found) for found in lists(raw)] == [set(TAGS)]


@pytest.mark.parametrize(
    "document",
    [
        "<script>alert(1)</script>",
        "<iframe src='#a'></iframe>",
        "<object data='x'></object>",
        "<div onclick='x()'>a</div>",
        "<link rel='stylesheet' href='https://x.y/a.css'>",
        "<img src='https://x.y/a.png'>",
        "<img src='file:///etc/passwd'>",
        "<img src='/etc/passwd'>",
        "<img src='data:image/png;base64,AA'>",
        "<img src='asset:nada'>",
        "<img alt='$5'>",
        "<img>",
        "<div style='background:url(https://x.y/a.png)'></div>",
        r"<style>a{background:u\72l(file:///a)}</style>",
        "<style>@import 'https://x.y/a.css';</style>",
        "<style>@font-face{font-family:a}</style>",
        "<style>@counter-style x{system:fixed;symbols:'5'}</style>",
        "<svg><rect fill='url(https://x.y/#a)'/></svg>",
        "<svg><use href='asset:logo'/></svg>",
        '<style>a{content:"/*"}b{background:url(//x.y/a)}c{content:"*/"}</style>',
        # the bypasses the independent review found
        "<style>div{background:ur</style><style>l(file:///x.png)}</style>",
        "<style>i{background:url(#a/*)}div{background:url(file:///x.png)}q{d:url(/*/)}</style>",
        '<style>i{content:"\f}div{background:url(file:///x.png)}q{d:"}</style>',
        '<style>i{content:"\r}div{background:url(file:///x.png)}q{d:"}</style>',
        "<svg><rect mask=\"image-set('file:///x.png' 1x)\"/></svg>",
        "<svg><rect mask=\"src('file:///x.png')\"/></svg>",
        "<p>a&#12;b</p>",
        "<p>\u202e05$</p>",
        "<p>&#x202e;05$</p>",
        "<div title='{{precio}}'></div>",
        "<style>a{--x:{{precio}}}</style>",
        "<p>{{otro}}</p>",
        "<p>{{dirección}}</p>",
        "<p>{{precio-nuevo}}</p>",
        "<p>{{mi dato}}</p>",
        "<p>{{pre<b></b>cio}}</p>",
        "<p>{</p><p>{precio}}</p>",
        "<p>" + "a" * 200_000 + "</p>",
    ],
)
def test_what_is_never_drawn(document: str) -> None:
    assert _page(document).unsafe


@pytest.mark.parametrize(
    "document",
    [
        "<p>Solo $12</p>",
        "<p>&#57;</p>",
        "<p>½ kilo</p>",
        "<p>٣ x ٢</p>",
        "<svg><text>24 horas</text></svg>",
        "<style>a:after{content:'3x2'}</style>",
        "<style>a:after{content:'gratis'}</style>",
        "<style>a{--p:'x'}a:after{content:var(--p)}</style>",
        "<style>a:after{content:counter(a)}</style>",
        "<style>a:after{content:attr(class)}</style>",
        '<style>a:after{content:"font: $5"}</style>',
        '<style>a:after{content:"</style><style>$5"}</style>',
        "<style>li{list-style:devanagari inside}</style>",
        "<style>li{list-style:decimal}</style>",
        "<style>li{list-style-type:'5'}</style>",
        "<p style=\"text-overflow:'5'\">a</p>",
    ],
)
def test_a_figure_or_a_text_of_the_model_is_not_the_final_piece(document: str) -> None:
    page = _page(document)
    assert page.invented and not page.unsafe


@pytest.mark.parametrize(
    "between",
    [
        "",
        ".",
        ",",
        "’",
        "&#8203;",
        "&shy;",
        "\u200d.\u2060",
        "\u034f",
        "\u200a",
        "</b><i>",
        "</b>.<i>",
        "</b><!-- x --><i>",
        # other points that look like the one of a price
        "·",
        "</b>·<i>",
        "\u066b",
        "\u201a",
        "\uff0e",
        "\u2800",
    ],
)
def test_two_facts_that_touch_make_a_false_figure(between: str) -> None:
    page = build_page(
        f"<p><b>{{{{precio}}}}{between}{{{{cifra_2}}}}</b></p>",
        {"precio": "$22.000", "cifra_2": "50"},
        (),
    )
    assert any("pegados" in problem for problem in page.invented)


def test_two_words_in_their_own_tags_may_be_two_lines() -> None:
    facts = {"zona": "Cedritos", "detalle": "frente al parque 5"}
    apart = build_page("<div><b>{{zona}}</b><span>{{detalle}}</span></div>", facts, ())
    assert not apart.problems
    assert build_page("<div>{{zona}}{{detalle}}</div>", facts, ()).problems
    # a point in the middle joins two figures, not two words
    assert not build_page("<div>{{zona}}·{{detalle}}</div>", facts, ()).problems


@pytest.mark.parametrize("between", [" ", " · ", "</p><p>", "<br>", " o llévate "])
def test_two_facts_apart_are_two_figures(between: str) -> None:
    assert not _page(f"<p>{{{{precio}}}}{between}{{{{producto}}}}</p>").problems


@pytest.mark.parametrize(
    "hidden", ["&shy;", "&#8203;", "\u2060", "\ufeff", "\u034f", "\ufe0f", "\u2800"]
)
def test_what_draws_nothing_is_not_kept(hidden: str) -> None:
    page = _page(f"<p>di{hidden}ez mil {{{{pre{hidden}cio}}}}</p>")
    assert page.text == "diez mil $ 5" and "<p>diez mil $ 5</p>" in page.html


@pytest.mark.parametrize("word", ["dоs", "ԁоѕ", "gratιs", "𝐝𝐨𝐬", "ｄｏｓ", "ⓓⓞⓢ", "dıez"])
def test_a_letter_that_only_looks_latin(word: str) -> None:
    assert any("alfabeto" in problem for problem in _page(f"<p>{word} por uno</p>").invented)


def test_spanish_and_its_neighbours_are_latin() -> None:
    assert not _page("<p>¡Ñoquis, pingüino, açaí y smørrebrød de la Mª! ★ ♥</p>").problems


def test_a_price_in_dots_is_not_read() -> None:
    assert _page("<style>p{-webkit-text-security:disc}</style><p>{{precio}}</p>").invented


def test_an_escaped_quote_does_not_hide_a_figure() -> None:
    assert _page(r'<style>a:after{content:"\"$5"}</style>').problems


def test_numbers_of_the_css_and_symbols_are_fine() -> None:
    page = _page(
        "<style>p{font:700 40px 'Source Sans 3';width:100%}p:after{content:'→'}"
        "li{list-style:disc inside}</style><ul><li>Hola</li></ul><p>{{producto}}</p>"
    )
    assert not page.problems


def test_the_text_is_read_with_and_without_the_inline_tags() -> None:
    page = _page("<p><span>dos</span><span>por</span> uno</p><h1><b>P</b>izza {{precio}}</h1>")
    assert page.text == "dos por uno\nP izza $ 5"
    assert page.glued == "dospor uno\nPizza $ 5"
    assert page.written[1] == "dospor uno\nPizza …"


def test_the_answer() -> None:
    assert read_answer("uno\n```html\n<p>a</p>\n```\n```html\n<p>b</p>\n```") == ("<p>b</p>", False)
    assert read_answer("Está lista.\napproved.") == (None, True)
    assert read_answer("No está approved todavía") == (None, False)
