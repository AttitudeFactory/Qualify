"""The one «‹ <place>» (`ui.back_link`, docs/design-system.md §12.2, m-25418613)."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest
import reflex as rx

from . import data_post_vm, investment_profile_page
from .ad_forms_page import ad_forms_index
from .ad_results_page import ad_result_detail_index
from .catalog_vm import (
    CHATS_RETURN_PATH,
    CREATE_RETURN_PATH,
    IDEAS_MODE,
    return_place_for,
)
from .investment_profile_page import investment_profile_index
from .planner_page import planner_index
from .ui import back_link

_APP = Path(__file__).resolve().parent
_CSS = (_APP.parent / "assets" / "qualify.css").read_text(encoding="utf-8")


def test_it_takes_exactly_one_way_out() -> None:
    with pytest.raises(ValueError):
        back_link("Anuncios")
    with pytest.raises(ValueError):
        back_link("Anuncios", href="/promotions", on_click=rx.console_log("x"))


@pytest.mark.parametrize("way", [{"href": "/promotions"}, {"on_click": rx.console_log("x")}])
def test_it_is_one_44px_element_named_after_the_place(way: dict) -> None:
    rendered = str(back_link("Anuncios", **way).render())
    assert rendered.count('"ghost"') == 1
    assert "q-back" in rendered and "var(--q-tap)" in rendered
    assert "LucideChevronLeft" in rendered
    assert '"Anuncios"' in rendered  # the visible text is only the place
    assert "Volver a Anuncios" in rendered and '"ghost"' in rendered
    assert "color" not in rendered.lower()  # accent ink: Radix's own


def test_the_accessible_name_can_be_overridden() -> None:
    rendered = str(back_link("Los 4 pasos", href="/x", aria_label="Volver a los 4 pasos").render())
    assert "Volver a los 4 pasos" in rendered and "Volver a Los 4 pasos" not in rendered


def test_the_css_keeps_it_44px_tall_and_cuts_a_long_name() -> None:
    rule = re.search(r"\.radix-themes \.rt-Button\.q-back \{(.*?)\}", _CSS, re.DOTALL)
    assert rule, "no .q-back rule"
    for line in ("box-sizing: border-box;", "height: var(--q-tap);", "min-width: 0;"):
        assert line in rule.group(1)
    assert ".q-back > span { overflow: hidden; text-overflow: ellipsis; }" in _CSS


@pytest.mark.parametrize("page", [ad_result_detail_index, ad_forms_index])
def test_anuncios_is_in_the_header_in_every_state(page) -> None:  # noqa: ANN001
    """In the page's one header, before its body: no loading / failed condition reaches it."""
    assert "Volver a Anuncios" in str(page().render())
    source = inspect.getsource(page)
    assert source.count("page_header(") == 1
    kicker = source.index('kicker=back_link("Anuncios", href="/promotions")')
    assert source.index("page_header(") < kicker < source.index("page_body(")


def test_every_investment_header_outside_the_steps_has_it() -> None:
    """One header per state; back to the ad's wizard when it sent the owner here."""
    source = (_APP / "investment_profile_page.py").read_text(encoding="utf-8")
    assert source.count("page_header(") == source.count("kicker=_way_back()") == 3
    rendered = str(investment_profile_index().render())
    assert "Volver a Tu anuncio" in rendered and "Volver a Anuncios" in rendered
    # a plain link would meet `offer_gate` and come back to the offer
    way_back = inspect.getsource(investment_profile_page._way_back)
    assert 'back_link("Tu anuncio", on_click=S.leave)' in way_back


def test_tu_semana_has_it_in_the_header() -> None:
    source = inspect.getsource(planner_index)
    assert source.index("kicker=planner_back_link()") < source.index("page_body(")


_TOUCHED = (
    "ad_forms_page.py",
    "ad_results_page.py",
    "brand_style_choice_page.py",
    "business_info_page.py",
    "chat_settings_page.py",
    "create_gallery_page.py",
    "creator_sheet_page.py",
    "creators_page.py",
    "data_post_page.py",
    "final_review_panel.py",
    "investment_profile_page.py",
    "planner_back.py",
    "ui/steps.py",
    "whatsapp_page.py",
)


@pytest.mark.parametrize("name", _TOUCHED)
def test_no_hand_made_way_back_is_left(name: str) -> None:
    source = (_APP / name).read_text(encoding="utf-8")
    # `"chevron-left", ` as an argument list: a carousel's «anterior» picks its arrow with `if`
    assert not re.search(r'rx\.icon\("(chevron|arrow)-left",', source)
    assert not re.search(
        r"def _?(back_link|back|to_origin|back_to_ads|back_to_chats|exit)\(", source
    )


@pytest.mark.parametrize(
    ("return_to", "place"),
    [
        (CREATE_RETURN_PATH, "Tu publicación"),
        (f"{CREATE_RETURN_PATH}?modo={IDEAS_MODE}", "Ideas de videos"),
        (CHATS_RETURN_PATH, "Por responder"),
        ("/whatsapp?tab=chats", "Por responder"),
        ("/brand/kit/estilo?volver=/create", "Tu estilo"),
        (data_post_vm.ROUTE, data_post_vm.TITLE),
        (data_post_vm.screen_path(data_post_vm.CONTACT), data_post_vm.TITLE),
    ],
)
def test_the_place_of_a_way_back(return_to: str, place: str) -> None:
    assert return_place_for(return_to) == place


def test_in_a_step_head_a_phone_shows_it_at_14px() -> None:
    """At 16 px «Horario, menú y más» was cut beside «Paso N de M» in 360 px."""
    assert ".radix-themes .q-step-head .q-back { font-size: var(--font-size-2); }" in _CSS
