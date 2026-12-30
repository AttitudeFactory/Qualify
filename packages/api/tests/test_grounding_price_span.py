import pytest

from qualify_api.assisted.grounding import (
    PRICE_SPAN,
    GroundedProduct,
    Grounding,
    has_price_token,
)


@pytest.mark.parametrize(
    "price",
    [
        "$45.000 COP",
        "$45.000COP",
        "$45.000 pesos colombianos",
        "Bs. 1.500 VES",
        "Bs. 1.500,50",
        "US$ 10 USD",
        "€10,50",
        "18 USDT",
        "USDT 18",
        "$12",
        "15 pesos",
        "COP 20.000",
    ],
)
def test_the_whole_price_is_matched(price: str) -> None:
    assert PRICE_SPAN.sub("", f"Cuesta {price} hoy") == "Cuesta  hoy"
    assert has_price_token(price)


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("$10 copas", " copas"),
        ("$10 solo hoy", " solo hoy"),
        ("$10. Dólares no aceptamos", " Dólares no aceptamos"),
        ("$10, pesos o efectivo", " pesos o efectivo"),
        ("$10 en efectivo", " en efectivo"),
    ],
)
def test_ordinary_words_stay(text: str, left: str) -> None:
    assert PRICE_SPAN.sub("", text) == left


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("Combo $5 COP 20.000", "Combo"),
        ("Combo $5 COP20.000", "Combo"),
        ("Combo $5 COP\u00a020.000", "Combo"),
        ("Combo USD 5 COP 20.000", "Combo"),
        ("Combo $10 EUR 9", "Combo"),
        ("Combo $45.000 COP", "Combo"),
        ("Combo $45.000\u00a0COP", "Combo"),
        ("Combo Bs.\u00a01.500,50", "Combo"),
        ("$45.000 COP 2 unidades", "unidades"),
    ],
)
def test_no_amount_leaks_past_the_scrub(text: str, left: str) -> None:
    grounding = Grounding(products=(GroundedProduct("Combo", description=text),))

    assert grounding.without_prices().products[0].description == left
