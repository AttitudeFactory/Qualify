"""m-25042561: the data templates' words and layouts, and the CLI's refusals. Offline."""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from contextlib import nullcontext
from datetime import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.brand_system.slots import SlotKind, read_recipe
from qualify_creative.render.client import RemotionRenderClient, RenderTimeout

from qualify_api.business_info.hours import Shift
from qualify_api.creative import data_template_cli
from qualify_api.creative import data_template_piece as making
from qualify_api.creative import data_templates as templates
from qualify_api.creative.data_templates import REFUSALS, Template
from qualify_api.creative.image_pipeline.style_layer import drawable_document

from .test_style_layer import _style

ADDRESS = "Calle 10 # 5-20, Centro"


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_the_styled_document_keeps_the_look_and_only_the_template_s_recipe(fmt: str) -> None:
    brand = drawable_document(_style())
    document = templates.styled_document(brand, Template.LOCATION, fmt)
    own = {"recipes", "legibility"}
    assert {k: v for k, v in document.items() if k not in own} == {
        k: v for k, v in brand.items() if k not in own
    }
    assert document["legibility"]["contain_logo"] and document["legibility"]["min_text_px"]
    system = BrandVisualSystem.model_validate(document)
    recipe = read_recipe(system, "location")
    assert recipe.format == fmt and not recipe.unknown
    # only the address is a datum; no price, ticker, photo nor tag with fixed words
    assert {s.kind for s in recipe.slots} <= {
        SlotKind.HEADLINE,
        SlotKind.LOCATION,
        SlotKind.LOGO,
    }
    items = [i for block in system.recipes["location"].blocks for i in block.items or ()]
    assert not any(item.text for item in items)


def test_the_content_holds_the_fixed_title_and_saved_data_only() -> None:
    printed = templates.location_content(ADDRESS, None)["location"]
    assert set(printed) == {"title", "address"} and printed["title"] == "Dónde estamos"
    full = templates.location_content(ADDRESS, "asset://abc", "Panadería Sol")
    assert full["brand"] == {"logo": "asset://abc"}
    assert full["location"]["place"] == "Panadería Sol"


@pytest.mark.parametrize(
    ("address", "held"),
    [
        ("Carrera 45 # 123-67", "Carrera_45_#_123-67"),
        ("local 214, piso 2, etapa III", "local_214, piso_2, etapa_III"),
        ("Km 14 vía al mar, casa de campo, apto. B", "Km_14 vía al mar, casa de campo, apto._B"),
    ],
)
def test_a_short_word_or_number_never_parts_from_its_pair(address: str, held: str) -> None:
    joined = templates.no_break(address)
    read = joined.replace("\u2011", "-")
    assert read.replace("\u00a0", "_") == held
    assert read.replace("\u00a0", " ") == address


def test_a_house_number_does_not_break_at_its_dash() -> None:
    assert templates.no_break("Calle 10 # 5-20") == "Calle\u00a010\u00a0#\u00a05\u201120"


@pytest.mark.parametrize("library", [None, 1, 2, 3])
def test_every_generation_of_style_holds_the_logo_in_its_box(library: int | None) -> None:
    fixtures = Path(__file__).parents[2] / "creative" / "tests" / "fixtures"
    if library is None:
        style = drawable_document(_style())
    else:
        name = f"brand_style_compiled.library_v{library}.json"
        style = json.loads((fixtures / name).read_text(encoding="utf-8"))["document"]
    for fmt in templates.FORMATS:
        document = templates.styled_document(style, Template.LOCATION, fmt)
        assert document["legibility"]["contain_logo"] and document["legibility"]["min_text_px"]
        boxes = [b["box"] for b in document["recipes"]["location"]["blocks"]]
        for n, (x, y, w, h) in enumerate(boxes):  # no two blocks of the recipe share room
            for ox, oy, ow, oh in boxes[n + 1 :]:
                assert min(x + w, ox + ow) <= max(x, ox) or min(y + h, oy + oh) <= max(y, oy)


def _report(
    logo: tuple[int, int, int, int] | None,
    title_top: int,
    *,
    scale: float = 1.0,
    note_height: int = 40,
    bottom: int = 1200,
) -> PieceReport:
    def item(name: str, y: int, h: int) -> dict[str, object]:
        return {
            "item": name,
            "box": (100, y, 800, h),
            "px": 38,
            "on_logo": 0,
            "on_product": 0,
            "crossed": 0,
            "cut": 0,
        }

    layout = {
        "logo": logo,
        "product": None,
        "cutout": None,
        "photo": None,
        "smallest_text_px": 38,
        "texts": [item("headline", title_top, 200), item("note", bottom - 60, note_height)],
        "overlaps": [],
        "ornaments": [],
    }
    return PieceReport.model_validate(
        {"piece": "location", "price_drawn": False, "smallest_text_scale": scale, "layout": layout}
    )


def test_the_title_keeps_its_air_under_a_logo_of_any_height() -> None:
    tall = (400, 290, 90, 200)  # ends at 490
    assert templates.layout_problem(_report(tall, 490 + templates.LOGO_GAP), "9:16") is None
    assert templates.layout_problem(_report(tall, 500), "9:16") == "not_drawn"
    assert templates.layout_problem(_report(None, 280), "4:5") is None


def test_a_shrunk_text_and_the_story_s_safe_areas_are_refused() -> None:
    assert templates.layout_problem(_report(None, 500, scale=0.95), "4:5") == "not_drawn"
    assert templates.layout_problem(_report(None, 200), "9:16") == "not_drawn"
    assert templates.layout_problem(_report(None, 500, bottom=1600), "9:16") == "not_drawn"
    assert templates.name_wraps(_report(None, 500, note_height=100))
    assert not templates.name_wraps(_report(None, 500))


def test_every_refusal_has_its_words_and_the_hash_follows_the_data() -> None:
    assert all(REFUSALS.values())
    one = templates.data_sha256(Template.LOCATION, {"address": ADDRESS})
    assert one != templates.data_sha256(Template.LOCATION, {"address": ADDRESS + "."})


def _args(*extra: str) -> list[str]:
    ids = ["--tenant", str(uuid4()), "--brand", str(uuid4()), "--user", str(uuid4())]
    return [*ids, "--template", "location", "--format", "4:5", *extra]


def test_the_cli_refuses_to_run_without_a_tenant() -> None:
    with pytest.raises(SystemExit):
        data_template_cli.main(_args()[2:])


def test_the_cli_says_what_it_writes_and_does_nothing_without_yes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_template_cli, "make_template", lambda **_: pytest.fail("made"))
    assert data_template_cli.main(_args()) == 2
    said = capsys.readouterr().out
    assert "This writes a publication" in said and "Nothing was written" in said


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_anything_on_top_of_anything_or_off_the_canvas_is_refused(fmt: str) -> None:
    pin_y = {"4:5": 560, "9:16": 820}[fmt]
    assert templates.layout_problem(_report(None, 300), fmt) is None
    # the title over the name, over the pin, and a logo over the name
    assert templates.layout_problem(_report(None, 1000), fmt) == "not_drawn"
    assert templates.layout_problem(_report(None, pin_y), fmt) == "not_drawn"
    assert templates.layout_problem(_report((200, 1120, 100, 100), 300), fmt) == "not_drawn"
    off = _report(None, 300)
    assert off.layout is not None
    off.layout.texts[0].box = (-10, 300, 1200, 200)
    assert templates.layout_problem(off, fmt) == "not_drawn"


def test_an_address_of_only_signs_says_nothing_and_odd_characters_are_seen() -> None:
    assert not templates.readable("|| -") and templates.readable("Cll 5")


@pytest.mark.parametrize(
    ("px", "width", "height", "scale", "problem"),
    [
        (100, 800, 200, 1.0, None),
        (100, 950, 200, 1.0, "too_wide"),
        (50, 800, 200, 1.0, "too_long"),  # under its recipe's size
        (60, 800, 370, 0.9, "too_long"),  # its stack is the one that filled its box
        (100, 800, 200, 0.9, "not_drawn"),  # something else shrank: the title
    ],
)
def test_the_address_is_blamed_only_when_it_is_what_does_not_fit(
    px: int, width: int, height: int, scale: float, problem: str | None
) -> None:
    report = _report(None, 300, scale=scale)
    assert report.layout is not None
    body = report.layout.texts[0].model_copy(
        update={"item": "body", "px": px, "box": (86, 820, width, height)}
    )
    report.layout.texts.append(body)
    assert templates.layout_problem(report, "4:5") == problem


def _fit(answers: list[tuple[str | None, bool]]) -> tuple[list[templates.Fit], str | None]:
    """`fit_drawing` over a draw that answers each of `answers`, then its last one."""
    tried: list[templates.Fit] = []

    def draw(fit: templates.Fit) -> tuple[None, str | None, bool]:
        tried.append(fit)
        return None, *answers[min(len(tried), len(answers)) - 1]

    return tried, templates.fit_drawing("Sol", draw)[2]


def test_the_title_shrinks_before_anything_is_refused() -> None:
    tried, problem = _fit([("not_drawn", False), ("not_drawn", False), (None, False)])
    assert problem is None and [(f.title_size, f.name) for f in tried] == [
        (100, "Sol"),
        (90, "Sol"),
        (80, "Sol"),
    ]
    tried, problem = _fit([("not_drawn", False)])
    assert problem == "not_drawn" and tried[-1].title_size == templates.TITLE_SIZES[-1]


def test_a_wide_address_grows_less_and_then_breaks_anywhere() -> None:
    tried: list[templates.Fit] = []

    def draw(fit: templates.Fit) -> tuple[None, str | None, bool]:
        tried.append(fit)
        return None, None if fit.grow_to == 1 and not fit.glued else "too_wide", False

    *_, problem = templates.fit_drawing("", draw)
    assert problem is None
    first, look, *ladder = tried
    assert (look.grow_to, look.glued, look.tied) == (1, False, False)  # one look at the least
    assert [f.grow_to for f in [first, *ladder]] == [*templates.GROW_SIZES] * 2
    assert not tried[-1].glued


def test_the_name_is_the_first_to_go() -> None:
    tried, problem = _fit([(None, True), (None, False)])
    assert problem is None and [f.name for f in tried] == ["Sol", ""]


def test_a_short_address_breaks_at_its_comma_and_never_before_the_number_sign() -> None:
    held = templates.no_break("Calle 10 # 5-20, Centro Norte", glued=True)
    assert held.replace("\u00a0", "_").replace("\u2011", "-") == ("Calle_10_#_5-20, Centro_Norte")
    loose = templates.no_break("Sobre la vía 8 # 3")
    assert loose.replace("\u00a0", "_") == "Sobre la vía 8_#_3"


@pytest.mark.parametrize(
    ("address", "held"),
    [
        ("Carrera 7 N° 12-34", "N°_12-34"),
        ("Carrera 7 Nº 12", "Nº_12"),
        ("Carrera 7 No. 12", "No._12"),
        ("Carrera 7 # 12", "#_12"),
        ("Entre 15 - 20", "15_-_20"),
        ("Casa 15A - 20", "15A_-_20"),
    ],
)
def test_a_number_sign_and_a_spaced_range_stay_on_one_line(address: str, held: str) -> None:
    joined = templates.no_break(address)
    read = joined.replace("\u00a0", " ").replace("\u2011", "-")
    assert held in joined.replace("\u00a0", "_").replace("\u2011", "-") and read == address


@pytest.mark.parametrize(
    "address", ["Apartamento 1203 - 1204", "Carrera 7 N° 12-34", "Local 4 # 100A - 205"]
)
@pytest.mark.parametrize("problem", ["too_long", "too_wide", "not_drawn"])
def test_an_address_accepted_without_tying_is_never_refused(address: str, problem: str) -> None:
    tried: list[templates.Fit] = []

    def draw(fit: templates.Fit) -> tuple[None, str | None, bool]:
        tried.append(fit)
        return None, problem if fit.tied else None, False

    fit, _, refused = templates.fit_drawing("", draw, lambda f: templates.ties(address, f))
    # the same letters, only without the tie: one more drawing
    assert refused is None and tried == [templates.Fit(), templates.Fit(tied=False)]
    assert fit == templates.Fit(tied=False)


def test_each_size_is_tried_tied_and_then_loose_and_the_largest_wins() -> None:
    def draw(fit: templates.Fit) -> tuple[None, str | None, bool]:
        return None, None if fit.grow_to <= 80 and not fit.tied else "too_wide", False

    fit, _, refused = templates.fit_drawing("", draw, lambda _: True)
    assert refused is None and (fit.grow_to, fit.tied) == (80, False)


def test_an_address_the_tie_does_not_change_is_never_drawn_twice() -> None:
    address = "Calle 10 # 5-20, Centro"
    assert not templates.ties(address, templates.Fit())
    assert templates.no_break(address) == templates.no_break(address, tied=False)
    assert templates.ties("Apartamento 1203 - 1204", templates.Fit(glued=False))


def _week(*days: tuple[range, int, int]) -> list[Shift]:
    return [Shift(d, time(a), time(b)) for span, a, b in days for d in span]


def _read(text: str) -> str:
    return text.replace("\u00a0", " ")


def test_equal_days_are_grouped_and_the_unmarked_ones_said_closed() -> None:
    rows = templates.hours_rows(_week((range(1, 6), 8, 18), (range(6, 7), 23, 2)))
    assert [(r.label, [_read(h) for h in r.lines]) for r in rows] == [
        ("Lunes a viernes", ["8 a. m. a 6 p. m."]),
        ("Sábado", ["11 p. m. a 2 a. m."]),
        ("Domingo", ["Cerrado"]),
    ]
    assert templates.hours_rows([]) == ()
    assert templates.hours_rows(_week((range(1, 8), 0, 0)))[0].lines == ("24 horas",)
    assert templates.hours_rows(_week((range(1, 6), 0, 0)))[0].lines == ("Todo el día",)


def test_uruguay_reads_on_the_24_hour_clock() -> None:
    [row, _] = templates.hours_rows(_week((range(1, 7), 8, 18)), twenty_four_hour=True)
    assert [_read(h) for h in row.lines] == ["08:00 a 18:00"]


def test_the_loose_hours_read_the_same_and_hold_nothing() -> None:
    rows = templates.hours_rows(_week((range(1, 6), 8, 18)))
    held = templates.rows_content(Template.HOURS, rows, None)["hours"]
    loose = templates.rows_content(Template.HOURS, rows, None, tied=False)["hours"]
    assert "\u00a0a\u00a0" in held["time0"] and "\u00a0a\u00a0" not in loose["time0"]
    assert loose["time0"].count("a.\u00a0m.") == 1 and loose["time0"].count("p.\u00a0m.") == 1
    assert {k: _read(v) for k, v in held.items()} == {k: _read(v) for k, v in loose.items()}


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_the_longest_week_goes_in_two_columns_of_the_dense_recipe(fmt: str) -> None:
    shifts = [Shift(d, time(a, 30), time(a + 2, d)) for d in range(1, 8) for a in (6, 11, 17)]
    rows = templates.hours_rows(shifts)
    assert [len(c) for c in templates.columns(rows)] == [4, 3]
    document = templates.styled_document(
        drawable_document(_style()), Template.HOURS, fmt, rows=rows
    )
    stacks = [b for b in document["recipes"]["hours"]["blocks"] if b["type"] == "text_stack"]
    slots = [i["slot"] for b in stacks for i in b["items"]]
    content = templates.rows_content(Template.HOURS, rows, None, "Negocio")["hours"]
    assert {s.split(".")[1] for s in slots} == set(content)
    assert max(len(b["items"]) for b in stacks) <= 8


def test_a_word_nothing_can_hold_is_refused_after_two_drawings() -> None:
    tried: list[templates.Fit] = []

    def draw(fit: templates.Fit) -> tuple[None, str, bool]:
        tried.append(fit)
        return None, "too_wide", False

    *_, refused = templates.fit_drawing("Negocio", draw)
    assert refused == "too_long"
    assert [(f.grow_to, f.glued, f.tied) for f in tried] == [(100, True, True), (1, False, False)]


def test_the_dense_recipe_is_tried_only_after_the_airy_one() -> None:
    rows = templates.hours_rows(
        [Shift(d, time(a), time(a + 4, d)) for d in range(1, 8) for a in (7, 14)]
    )
    tried: list[tuple[bool, bool]] = []

    def draw(fit: templates.Fit, tied: bool) -> tuple[None, str | None, bool]:
        tried.append((fit.dense, tied))
        return None, None if fit.dense else "too_long", False

    fit, _, refused = templates.fit_rows("", draw, rows)
    assert refused is None and fit.dense
    # each airy pass: the first drawing and one look at the least, then on to the next
    assert tried == [(False, True)] * 2 + [(False, False)] * 2 + [(True, True)]


def test_two_columns_are_drawn_at_the_size_of_the_smaller_one() -> None:
    rows = templates.hours_rows(
        [Shift(d, time(a), time(a + 4, d)) for d in range(1, 8) for a in (7, 14)]
    )
    document = templates.styled_document(
        drawable_document(_style()), Template.HOURS, "4:5", rows=rows
    )

    def text_at(x: int, px: int) -> SimpleNamespace:
        return SimpleNamespace(item="body", px=px, box=(x, 700, 300, 50))

    def report(right: int) -> SimpleNamespace:
        texts = [text_at(100, 38), text_at(100, 40), text_at(680, 38), text_at(680, right)]
        return SimpleNamespace(layout=SimpleNamespace(texts=texts))

    assert templates.even_columns(document, report(40), "4:5") is None
    evened = templates.even_columns(document, report(56), "4:5")
    assert evened is not None
    [recipe] = evened["recipes"].values()
    items = [i for b in recipe["blocks"] for i in b.get("items", ()) if i["type"] == "body"]
    assert not any("grow_to" in i for i in items)
    assert {i["size"] for i in items if i["slot"].startswith("hours.time")} == {40}


def test_hours_grown_past_their_box_get_smaller_before_being_refused() -> None:
    rows = templates.hours_rows([Shift(d, time(8), time(18)) for d in range(1, 6)])

    def draw(fit: templates.Fit, tied: bool) -> tuple[None, str | None, bool]:
        return None, "too_long" if fit.grow_to > 70 else None, False

    fit, _, refused = templates.fit_rows("", draw, rows)
    assert refused is None and fit.grow_to == 70


def test_a_short_week_goes_in_two_columns_before_it_is_refused() -> None:
    rows = templates.hours_rows([Shift(d, time(8), time(18)) for d in range(1, 6)])
    assert len(templates.columns(rows)) == 1
    tried: list[tuple[bool, bool]] = []

    def draw(fit: templates.Fit, tied: bool) -> tuple[None, str | None, bool]:
        tried.append((fit.two, fit.dense))
        return None, None if fit.two else "too_long", False

    fit, _, refused = templates.fit_rows("", draw, rows)
    assert refused is None and (fit.two, fit.dense) == (True, False)
    assert tried[-1] == (True, False) and (True, True) not in tried
    document = templates.styled_document(
        drawable_document(_style()), Template.HOURS, "9:16", fit, rows
    )
    [recipe] = document["recipes"].values()
    assert sum(b["type"] == "text_stack" for b in recipe["blocks"]) == 4  # title, name, two


def test_the_clock_is_drawn_only_over_one_group_of_days() -> None:
    every_day = templates.hours_rows([Shift(d, time(12), time(0)) for d in range(1, 8)])
    some = templates.hours_rows([Shift(d, time(8), time(18)) for d in range(1, 6)])
    assert every_day[0].lines[0].replace("\u00a0", " ") == "Mediodía a medianoche"
    for rows, icons in ((every_day, 1), (some, 0)):
        document = templates.styled_document(
            drawable_document(_style()), Template.HOURS, "4:5", rows=rows
        )
        [recipe] = document["recipes"].values()
        assert sum(b["type"] == "icon_feature" for b in recipe["blocks"]) == icons


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_the_block_is_moved_to_the_middle_as_one(fmt: str) -> None:
    rows = templates.hours_rows([Shift(d, time(8), time(18)) for d in range(1, 8)])
    document = templates.styled_document(
        drawable_document(_style()), Template.HOURS, fmt, rows=rows
    )
    text = SimpleNamespace(box=(200, 500, 600, 100))
    report = SimpleNamespace(layout=SimpleNamespace(texts=[text], logo=(400, 300, 200, 100)))
    moved = templates.centred(document, report, fmt)
    assert moved is not None
    [before], [after] = document["recipes"].values(), moved["recipes"].values()
    shifts = {
        round(b["box"][1] - a["box"][1], 3) for a, b in zip(before["blocks"], after["blocks"])
    }
    assert len(shifts) == 1 and shifts.pop() > 0
    assert all(b["box"][1] + b["box"][3] <= 1.0001 for b in after["blocks"])


def test_a_title_that_never_fits_is_not_tried_at_every_level() -> None:
    rows = templates.hours_rows([Shift(d, time(8), time(18)) for d in range(1, 6)])
    tried: list[templates.Fit] = []

    def draw(fit: templates.Fit, tied: bool) -> tuple[None, str, bool]:
        tried.append(fit)
        return None, "not_drawn", False

    *_, refused = templates.fit_rows("Negocio", draw, rows)
    assert refused == "not_drawn" and len(tried) <= 2 * len(templates.TITLE_SIZES)
    assert not any(f.two or f.dense for f in tried)


def test_a_centred_drawing_with_smaller_letters_is_not_kept() -> None:
    def report(*sizes: int) -> SimpleNamespace:
        texts = [SimpleNamespace(px=px) for px in sizes]
        return SimpleNamespace(layout=SimpleNamespace(texts=texts))

    assert templates.keeps_sizes(report(40, 60), report(40, 60))
    assert not templates.keeps_sizes(report(40, 60), report(40, 52))


@pytest.mark.parametrize(
    "name",
    [
        "Nequi 3001234567",
        "Zelle a@b.com",
        "@mitienda",
        "Nequi 300-123",
        "(58) 41-2.12",
        "wa.me/57300",
        "https://pago",
        "www.pagos.co",
        "mipago.link",
        "Cuenta １２３４５６",
    ],
)
def test_a_name_that_may_hold_an_account_or_a_key_is_not_printable(name: str) -> None:
    assert not templates.printable_name(name)


@pytest.mark.parametrize(
    "name",
    ["Nequi", "Efectivo", "Bre-B", "Pago móvil 0102", "Zelle (USD)", "Daviplata 24/7", "BBVA"],
)
def test_a_plain_name_is_printed(name: str) -> None:
    assert templates.printable_name(name)


def _method(name: str, currency: str = "", later: bool = False) -> SimpleNamespace:
    return SimpleNamespace(name=name, currency=currency, pay_on_delivery=later)


def test_methods_go_by_currency_with_the_rest_last() -> None:
    rows = templates.payment_rows(
        [_method("Efectivo", later=True), _method("Nequi", "COP"), _method("Zelle", "USD")]
    )
    assert [(r.label, [_read(x) for x in r.lines]) for r in rows] == [
        ("En pesos", ["Nequi"]),
        ("En dólares", ["Zelle"]),
        ("También aceptamos", ["Efectivo al recibir"]),
    ]
    assert templates.payments_value(rows) == (
        "En pesos: Nequi / En dólares: Zelle / También aceptamos: Efectivo al recibir"
    )
    [only] = templates.payment_rows([_method("Efectivo")])
    content = templates.rows_content(Template.PAYMENTS, [only], None)["payments"]
    assert only.label == "" and content == {"title": "Formas de pago", "time0": "__Efectivo__"}


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_payments_take_the_layout_of_rows_with_their_own_slots(fmt: str) -> None:
    codes = ["COP", "USD", "VES", "EUR", "USDT", ""]
    methods = [_method(f"Banco {n}", codes[n % 6]) for n in range(10)]
    rows = templates.payment_rows(methods)
    assert [len(c) <= 4 for c in templates.columns(rows)] == [True, True]
    look = drawable_document(_style())
    document = templates.styled_document(look, Template.PAYMENTS, fmt, rows=rows)
    [recipe] = document["recipes"].values()
    slots = [i.get("slot", "") for b in recipe["blocks"] for i in b.get("items", ())]
    assert slots and all(x.startswith("payments.") for x in slots)
    assert all(len(b.get("items", ())) <= 8 for b in recipe["blocks"])
    one = templates.payment_rows([_method("Nequi")])
    [clock] = templates.styled_document(look, Template.PAYMENTS, fmt, rows=one)["recipes"].values()
    assert [b["icon"] for b in clock["blocks"] if b["type"] == "icon_feature"] == ["card"]


def test_the_name_a_refusal_quotes_never_shows_in_a_log() -> None:
    refused = templates.Unavailable("payment_name", name="Nequi 3001234567")
    assert "«Nequi 3001234567»" in refused.text and "3001234567" not in repr(refused)


def test_only_what_exists_is_said_each_on_one_piece() -> None:
    rows = templates.contact_rows("", "mi.negocio", "minegocio.com/Menu")
    assert [(r.label, r.lines) for r in rows] == [
        ("Instagram", ("@mi.negocio",)),
        ("Página web", ("minegocio.com/Menu",)),
    ]
    content = templates.rows_content(Template.CONTACT, rows, None)["contact"]
    assert content["time1"] == "__minegocio.com/Menu__" and content["title"] == "Contacto"
    assert templates.contact_rows("", "", "") == ()
    blocks = templates.contact_blocks("+57 300", "", "minegocio.com")
    assert [(b["kind"], b["value"]) for b in blocks] == [
        ("contact", "+57 300"),
        ("website", "minegocio.com"),
    ]
    one = templates.contact_rows("", "a__b", "")
    assert templates.rows_content(Template.CONTACT, one, None)["contact"]["time0"] == "@a__b"


@pytest.mark.parametrize(
    ("value", "printable"),
    [
        ("minegocio.com/a_b__c*d", True),
        ("@a__b", True),
        ("x.com/**a**", False),
        ("@a__b__", False),
        ("x.com/[[a]]", False),
        ("x.com/a|b", False),
    ],
)
def test_a_value_the_render_would_read_as_markup_is_not_printed(
    value: str, printable: bool
) -> None:
    assert templates.printable_value(value) is printable


@pytest.mark.parametrize(("height", "problem"), [(100, None), (160, "too_long")])
def test_a_contact_that_takes_two_lines_is_refused(height: int, problem: str | None) -> None:
    rows = templates.contact_rows("+57 300", "", "")
    document = templates.styled_document(
        drawable_document(_style()), Template.CONTACT, "4:5", rows=rows
    )
    report = _report(None, 500)
    assert report.layout is not None
    body = report.layout.texts[0].model_copy(
        update={"item": "body", "px": 60, "box": (200, 800, 600, height)}
    )
    report.layout.texts = [body]
    assert templates.layout_problem(report, "4:5", document["recipes"]["contact"]) == problem


@pytest.mark.parametrize(
    "name",
    [
        "Nequi", "Daviplata", "Bre-B", "Pago Móvil", "Binance Pay", "Zelle", "PayPal",
        "Tarjeta débito/crédito", "Banco de Venezuela", "Bancolombia", "PSE", "Contra entrega",
        "4x1000", "Efectivo", "Banco S.A.", "Dos por uno", "S.A.S.", "Inversiones C.A.",
        "Visa/Mastercard", "Nequi/Daviplata", "Crédito / débito", "Bco. de Venezuela",
        "Nequi · Daviplata",
    ],
)  # fmt: skip
def test_an_ordinary_method_name_is_printed(name: str) -> None:
    assert templates.printable_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "mpago.la/2aBcDe", "mpago.li", "tienda.info", "ya.shop",
        "x.shop", "mi.a", "a1.store", "juan arroba gmail",
        "三〇〇一二三四", "Zelle ana.perez", "tres cero cero uno", "Nequi treinta y uno dos tres",
        "Nequi 300 123 4567", "@juan", "Pagos/juan1", "bit.ly/abc",
        "pagos/a.n", "mpago\u3002la", "mpago . la",
        "mpago .la", "mpago·la", "mpago[.]la", "juan(at)gmail", "*", "- -",
    ],
)  # fmt: skip
def test_a_name_shaped_like_a_link_a_number_or_an_address_is_refused(name: str) -> None:
    assert not templates.printable_name(name)


def test_payment_headings_follow_the_currencies() -> None:
    def labels(home: str, *codes: str) -> list[str]:
        methods = [_method("x", code) for code in codes]
        return [row.label for row in templates.payment_rows(methods, home)]

    assert labels("COP", "COP", "COP") == [""]
    assert labels("COP", "COP", "") == [""]
    assert labels("COP", "USD", "") == ["En dólares", "También aceptamos"]
    assert labels("USD", "COP", "") == ["En pesos", "También aceptamos"]
    assert labels("COP", "USD") == ["En dólares"]
    assert labels("COP", "COP", "UYU") == ["En pesos colombianos", "En pesos uruguayos"]
    assert labels("USD", "VES", "EUR", "USDT") == ["En bolívares", "En euros", "En USDT"]
    assert labels("COP", "ABC") == [""]


@pytest.mark.parametrize(
    ("name", "printed"),
    [("Efectivo", "Efectivo al\xa0recibir"), ("Efectivo al recibir", "Efectivo al recibir")],
)
def test_on_delivery_is_said_once(name: str, printed: str) -> None:
    [row] = templates.payment_rows([_method(name, later=True)])
    assert row.lines == (printed,)


def test_ten_methods_in_one_currency_go_on_two_columns() -> None:
    rows = templates.payment_rows([_method(f"M{n}", "COP") for n in range(10)], "COP")
    first, second = templates.columns(rows)
    assert len(first[0].lines) == len(second[0].lines) == 5
    content = templates.rows_content(Template.PAYMENTS, rows, None)["payments"]
    assert content["time0"].startswith("__M0__") and content["time1"].startswith("__M5__")
    assert not any(key.startswith("days") for key in content)


def _dishes(*sections: tuple[str, int]) -> list[templates.Dish]:
    return [
        templates.Dish(name, f"{name} {n}", "$1") for name, count in sections for n in range(count)
    ]


def test_a_menu_page_repeats_the_title_of_a_section_that_goes_on() -> None:
    dishes = _dishes(("Platos", 8), ("Bebidas", 8))
    pages = templates.menu_pages(dishes, 6)
    assert [[(r.label, len(r.lines)) for r in page] for page in pages] == [
        [("Platos", 5)],
        [("Platos", 3), ("Bebidas", 1)],
        [("Bebidas", 5)],
        [("Bebidas", 2)],
    ]
    # nothing lost, nothing moved
    assert [line for page in pages for row in page for line in row.lines] == [
        dish.line for dish in dishes
    ]


def test_one_section_needs_no_title_and_a_dish_without_price_says_none() -> None:
    [[row]] = templates.menu_pages([templates.Dish("Otros", "Arepa")], 9)
    assert row.label == "" and row.lines == ("Arepa\t",)
    assert templates.menu_blocks([templates.Dish("Otros", "Arepa", "$3.000")]) == [
        {"kind": "products", "label": "Arepa", "value": "Arepa · $3.000"}
    ]


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_a_menu_page_is_one_column_at_one_size(fmt: str) -> None:
    [page] = templates.menu_pages(_dishes(("A", 5), ("B", 5)), 12)
    look = drawable_document(_style())
    document = templates.styled_document(look, Template.MENU, fmt, rows=page)
    [recipe] = document["recipes"].values()
    stacks = [b for b in recipe["blocks"] if any(i["type"] == "body" for i in b.get("items", ()))]
    assert len(stacks) == 1
    assert {i["size"] for i in stacks[0]["items"]} == {40}
    assert not any(b["type"] == "icon_feature" for b in recipe["blocks"])


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_two_columns_of_payments_stand_56_px_apart(fmt: str) -> None:
    rows = templates.payment_rows([_method(f"M{n}") for n in range(10)])
    look = drawable_document(_style())
    document = templates.styled_document(look, Template.PAYMENTS, fmt, rows=rows)
    wider = templates.spread(document)
    assert wider is not None

    def gap(doc: dict) -> float:
        [recipe] = doc["recipes"].values()
        left, right = sorted(
            (
                b["box"]
                for b in recipe["blocks"]
                if any(i["type"] == "body" for i in b.get("items", ()))
            ),
            key=lambda box: box[0],
        )
        return right[0] - left[0] - left[2]

    assert 56 <= gap(wider) * 1080 < 57


def test_payment_names_hold_their_line_while_they_fit() -> None:
    rows = templates.payment_rows([_method("Banco de ejemplo")])
    tied = templates.rows_content(Template.PAYMENTS, rows, None)["payments"]
    loose = templates.rows_content(Template.PAYMENTS, rows, None, tied=False)["payments"]
    assert tied["time0"] == "__Banco de ejemplo__" and loose["time0"] == "Banco de ejemplo"


def test_the_number_an_ai_piece_prints_is_read_for_the_old_data_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_creative.brand_system import slots  # noqa: PLC0415

    from qualify_api.business_info.stale import outdated_kinds, styled_blocks  # noqa: PLC0415

    slot = SimpleNamespace(kind=slots.SlotKind.CONTACT, path="contact.number")
    monkeypatch.setattr(slots, "read_recipe", lambda *_: SimpleNamespace(slots=[slot]))
    [block] = styled_blocks(_style(), {"content": {"contact": {"number": "+57 300"}}})
    assert block == {"kind": "contact", "value": "+57 300"}
    specs = [{"info_blocks": [block]}]
    same = outdated_kinds(specs, hours=None, location=None, contact="+57 300")
    assert not same
    assert outdated_kinds(specs, hours=None, location=None, contact="+57 301") == {"contact"}


@pytest.mark.parametrize(
    ("display", "internal", "printed"),
    [
        ("+57 300 123 4567", "1089", "+57 300 123 4567"),
        ("+598 (99) 123-456", "1089", "+598 (99) 123-456"),
        ("106540352242922", "106540352242922", ""),
        ("+106540352242922", "106540352242922", ""),
        ("3001234567", "1089", ""),
        ("+57 123", "1089", ""),
        ("+1234567890123456", "1089", ""),
    ],
)
def test_only_a_value_shaped_like_a_phone_is_printed(
    display: str, internal: str, printed: str
) -> None:
    assert templates.phone_number(display, internal) == printed


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_each_way_to_reach_has_its_own_stack_and_size(fmt: str) -> None:
    rows = templates.contact_rows("+57 300 123 4567", "negocio", "minegocio.com")
    document = templates.styled_document(
        drawable_document(_style()), Template.CONTACT, fmt, rows=rows
    )
    [recipe] = document["recipes"].values()
    stacks = [b for b in recipe["blocks"] if any(i["type"] == "body" for i in b.get("items", ()))]
    assert [(b["items"][0]["size"], b["items"][1]["size"]) for b in stacks] == [
        (36, 56),
        (36, 36),
        (36, 36),
    ]
    assert not any("grow_to" in b["items"][0] for b in stacks)
    tops = [b["box"][1] for b in stacks]
    assert tops == sorted(tops) and len(set(tops)) == 3


def test_the_menu_that_leaves_out_a_description_tells_the_owner() -> None:
    plain = SimpleNamespace(params={"data_template": {"template": "menu"}})
    left = SimpleNamespace(params={"data_template": {"descriptions_left_out": True}})
    assert templates.menu_notices([plain, SimpleNamespace(params=None)]) == ()
    assert templates.menu_notices([plain, left]) == (templates.MENU_NOTICE,)
    assert templates.MENU_NOTICE.startswith("La imagen muestra solo nombres y precios.")


def test_contact_leaves_the_same_air_above_each_datum() -> None:
    rows = templates.contact_rows("+57 300 123 4567", "mi.negocio", "minegocio.com")
    look = drawable_document(_style())
    document = templates.styled_document(look, Template.CONTACT, "4:5", rows=rows)
    [recipe] = document["recipes"].values()
    boxes = [
        b["box"] for b in recipe["blocks"] if any(i["type"] == "body" for i in b.get("items", ()))
    ]

    def text_(item: str, x: float, y: float, h: float) -> SimpleNamespace:
        return SimpleNamespace(item=item, box=(x, y, 200.0, h), px=40.0, cut=0)

    name = text_("note", 440.0, 500.0, 40.0)  # ends at 540
    data = [text_("body", b[0] * 1080 + 10, b[1] * 1350 + 5 * n, 80.0) for n, b in enumerate(boxes)]
    report = SimpleNamespace(layout=SimpleNamespace(texts=[name, *data]))

    moved = templates.even_gaps(document, report, "4:5")

    [after] = moved["recipes"].values()
    tops = [
        data[n].box[1] + (block["box"][1] - boxes[n][1]) * 1350
        for n, block in enumerate(
            b for b in after["blocks"] if any(i["type"] == "body" for i in b.get("items", ()))
        )
    ]
    gaps = [tops[0] - 540, tops[1] - tops[0] - 80, tops[2] - tops[1] - 80]
    assert max(gaps) - min(gaps) < 1 and gaps[0] > 0
    assert tops[2] + 80 == pytest.approx(data[2].box[1] + 80, abs=1)  # the block ends where it did


def test_a_dish_counts_as_one_line_until_a_page_does_not_fit() -> None:
    dishes = [
        templates.Dish("Otros", f"Ensalada mediterránea con pollo asado {n}") for n in range(12)
    ]
    assert len(templates.menu_pages(dishes, 12)) == 1
    assert len(templates.menu_pages(dishes, 12, long_names=True)) == 2


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_a_menu_has_its_titles_and_lines_at_one_size_between_64_px_margins(fmt: str) -> None:
    dishes = [templates.Dish("Platos", "Arepa"), templates.Dish("Bebidas", "Agua")]
    [rows] = templates.menu_pages(dishes, 12)
    look = drawable_document(_style())
    document = templates.styled_document(look, Template.MENU, fmt, rows=rows)
    [recipe] = document["recipes"].values()
    [stack] = [b for b in recipe["blocks"] if any(i["type"] == "body" for i in b.get("items", ()))]
    assert {(i["size"], i["grow_to"]) for i in stack["items"]} == {(40, 40)}
    x, _, w, _ = stack["box"]
    assert x * 1080 == pytest.approx(64, abs=1) and (1 - x - w) * 1080 == pytest.approx(64, abs=1)


def _assert_whole_and_drawable(
    dishes: list[templates.Dish], capacity: int, long_names: bool = False
) -> None:
    pages = templates.menu_pages(dishes, capacity, long_names=long_names)
    evened = templates.evened_pages(dishes, pages, capacity, long_names=long_names)
    if evened:
        assert len(evened) == len(pages)
        _assert_pages(dishes, evened, capacity)
    _assert_pages(dishes, pages, capacity)


def _assert_pages(
    dishes: list[templates.Dish], pages: tuple[tuple[templates.Row, ...], ...], capacity: int
) -> None:
    assert [line for page in pages for row in page for line in row.lines] == [
        dish.line for dish in dishes
    ]
    look = drawable_document(_style())
    for rows in pages:
        assert all(row.lines for row in rows)  # no title alone
        assert sum(len(row.lines) + bool(row.label) for row in rows) <= capacity
        document = templates.styled_document(look, Template.MENU, "4:5", rows=rows)
        [recipe] = document["recipes"].values()
        assert all(len(block.get("items", ())) <= 8 for block in recipe["blocks"])


@pytest.mark.parametrize("categories", range(1, 13))
def test_a_page_holds_no_more_sections_than_the_render_draws(categories: int) -> None:
    dishes = [templates.Dish(f"C{n}", f"Plato {n}") for n in range(categories)]
    _assert_whole_and_drawable(dishes, 12)


def test_random_menus_lose_no_dish() -> None:
    random_ = random.Random(25042561)
    for _ in range(300):
        dishes = [
            templates.Dish(category, "x" * random_.randint(3, 80) + f" {category}{n}")
            for category in (f"C{c}" for c in range(random_.randint(1, 12)))
            for n in range(random_.randint(1, 9))
        ]
        capacity = random_.choice(templates.MENU_CAPACITIES)
        _assert_whole_and_drawable(dishes, capacity, long_names=False)


def test_a_last_page_of_one_or_two_shares_evenly_without_more_pages() -> None:
    dishes = [templates.Dish(f"C{n}", f"Plato {n}") for n in range(5)]
    pages = templates.menu_pages(dishes, 12)
    evened = templates.evened_pages(dishes, pages, 12)
    assert [len(page) for page in pages] == [4, 1]
    assert [len(page) for page in evened] == [3, 2]

    plain = [templates.Dish("Otros", f"Plato {n:02d}") for n in range(13)]
    evened = templates.evened_pages(plain, templates.menu_pages(plain, 12), 12)
    assert [len(page[0].lines) for page in evened] == [7, 6]
    enough = [templates.Dish("Otros", f"Plato {n:02d}") for n in range(15)]
    assert templates.evened_pages(enough, templates.menu_pages(enough, 12), 12) is None


def _menu_offline(
    monkeypatch: pytest.MonkeyPatch, compose: Callable[..., object], products: int = 30
) -> object:
    """`make_template` of a menu with every read faked: a refusal stores nothing."""
    look = drawable_document(_style())
    dishes = tuple(templates.Dish("Otros", f"Plato {n:02d}") for n in range(products))
    menu = making._Menu(dishes, ("p",) * products, "Nuestro menú", (False,) * products)
    fakes = {
        "brand_style_enabled": lambda _: True,
        "tenant_session": lambda _: nullcontext(),
        "_made": lambda *_: None,
        "active_style": lambda **_: SimpleNamespace(version_id=uuid4(), library_version=3),
        "_menu": lambda *_: menu,
        "BrandKitService": lambda: SimpleNamespace(get_kit=lambda **_: None),
        "drawable_document": lambda _: look,
        "DbStyleContext": lambda: SimpleNamespace(files=lambda *_: {}),
        "_logo": lambda *_: None,
        "DbBrandNames": lambda: lambda **_: "Negocio de ejemplo",
        "compose_brand_still": compose,
        "check_render": lambda *_, **__: [],
    }
    for name, fake in fakes.items():
        monkeypatch.setattr(making, name, fake)
    monkeypatch.setattr(templates, "layout_problem", lambda *_: None)
    monkeypatch.setattr(templates, "name_wraps", lambda *_: False)
    return making.make_template(
        tenant_id=uuid4(),
        brand_id=uuid4(),
        user_id=uuid4(),
        template=Template.MENU,
        fmt="9:16",
        request_key=uuid4(),
        gate=None,  # type: ignore[arg-type] - nothing is stored
        render=RemotionRenderClient(),
    )


def _still() -> SimpleNamespace:
    report = SimpleNamespace(smallest_text_scale=1.0, layout=None)
    out = BytesIO()
    Image.new("RGB", (8, 10), "white").save(out, "PNG")
    return SimpleNamespace(png=out.getvalue(), job_id="j", report={}, piece_report=report)


def test_a_menu_out_of_drawings_asks_for_fewer_categories(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert templates.menu_drawing_limit(40) == 70
    assert templates.menu_drawing_limit(120) == templates.MENU_MAX_DRAWINGS == 90
    monkeypatch.setattr(templates, "menu_drawing_limit", lambda _: 2)
    drawn: list[object] = []

    def compose(*_: object, **__: object) -> object:
        drawn.append(1)
        return _still()

    refused = _menu_offline(monkeypatch, compose)
    assert refused == templates.Unavailable("menu_too_long") and len(drawn) == 2
    assert "Elige menos categorías" in refused.text


def test_a_slow_render_ends_a_menu_at_its_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock, waits = [0.0], []
    monkeypatch.setattr(making, "monotonic", lambda: clock[0])

    def compose(client: RemotionRenderClient, *_: object, **kwargs: float) -> object:
        waits.append((client._timeout, kwargs["timeout_seconds"]))
        clock[0] += 50  # each drawing waits in the queue
        return _still()

    refused = _menu_offline(monkeypatch, compose)
    assert refused == templates.Unavailable("not_drawn") and "Inténtalo de nuevo" in refused.text
    assert waits == [(90, 90), (40, 40)]  # no drawing is waited for past the deadline


def test_a_render_that_gives_up_leaves_a_menu_to_try_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def compose(*_: object, **__: object) -> object:
        raise RenderTimeout("timeout", 504, "queued")

    assert _menu_offline(monkeypatch, compose) == templates.Unavailable("not_drawn")


@pytest.mark.parametrize(
    "name",
    ["Desde $20.000", "Bco.Venezuela", "Crédito 30/60", "Bco.Mercantil"],
)
def test_prices_abbreviations_and_terms_are_names(name: str) -> None:
    assert templates.printable_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "Mpago.La", "Pagos.COM", "www.Pagos", "Bco.venezuela", "pagos.abc", "Pagos 30/juan",
        "wa.me/30/60", "30/60/juan", "300/123/4567", "Pago 3001.234.567",
    ],
)  # fmt: skip
def test_what_reads_as_a_link_or_an_account_stays_refused(name: str) -> None:
    assert not templates.printable_name(name)


#: The same examples the saving of a way of paying is tested with.
ALIASES = ("CASA.PERRO.SOL", "ANA.PEREZ.MP", "Casa.Perro.Sol")
NAMES_WITH_DOTS = ("J.P.Morgan", "Bco.Venezuela", "Zelle Ana.Perez")


@pytest.mark.parametrize(
    "name", [*ALIASES, "Pagos.EE", "Banco.EU", "Pago.Click", "Nequi.LAT"]
)  # fmt: skip
def test_a_payment_alias_or_a_new_ending_is_refused(name: str) -> None:
    assert not templates.printable_name(name)


@pytest.mark.parametrize("name", NAMES_WITH_DOTS)
def test_initials_and_abbreviations_are_names(name: str) -> None:
    assert templates.printable_name(name)
