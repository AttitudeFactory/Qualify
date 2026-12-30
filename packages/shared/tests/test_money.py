import ast
from decimal import Decimal
from pathlib import Path

import pytest

from qualify_shared.money import (
    add_by_currency,
    clean_code,
    currency_name,
    currency_words,
    format_number,
    format_price,
    format_totals,
)

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        ("45000", "COP", "$45.000 COP"),
        ("9.99", "USD", "$9,99 USD"),
        ("1500.5", "VES", "Bs. 1.500,50"),
        ("400", "UYU", "$400 UYU"),
        ("1000", "CLP", "$1.000 CLP"),
        ("10.5", "EUR", "€10,50"),
        ("18", "USDT", "18 USDT"),
        ("30", "PEN", "30 PEN"),
        ("12500", "XYZ", "12.500 XYZ"),
        ("45000", " cop ", "$45.000 COP"),
        ("12500", None, "12.500"),
        ("12500", "", "12.500"),
        ("0", "COP", "$0 COP"),
        ("-5000", "COP", "-$5.000 COP"),
        ("-0.5", "VES", "-Bs. 0,50"),
        ("-18", "USDT", "-18 USDT"),
        ("-0.001", "USD", "$0 USD"),
        ("1E+30", "USD", "$1E+30 USD"),
        ("-1E+30", "USD", "-$1E+30 USD"),
    ],
)
def test_format_price(amount: str, currency: str | None, expected: str) -> None:
    assert format_price(Decimal(amount), currency) == expected


def test_format_number_shows_cents_only_when_there_are_some() -> None:
    assert format_number(Decimal("1234567.00")) == "1.234.567"
    assert format_number(Decimal("-1234.5")) == "-1.234,50"


def test_totals_are_kept_apart_by_currency() -> None:
    totals = add_by_currency(
        [("usd", Decimal("7")), ("COP", Decimal("50000")), (" cop", Decimal("8000"))]
    )
    assert list(totals.items()) == [("COP", Decimal("58000")), ("USD", Decimal("7"))]
    assert format_totals(totals) == "$58.000 COP + $7 USD"
    assert format_totals(add_by_currency([(None, Decimal("3"))])) == "3"
    assert format_totals({}) == "0"


def test_codes_names_and_words() -> None:
    assert clean_code(None) == "" and clean_code(" ves ") == "VES"
    assert currency_name("cop") == "Pesos colombianos (COP)"
    assert currency_name("USDT") == "USDT" and currency_name("XYZ") == "XYZ"
    assert currency_name(None) == "" and currency_words(None) == ""
    assert currency_words("UYU") == "pesos" and currency_words("xyz") == "XYZ"


#: Modules allowed to write their own currency-name table, with why.
_OWN_TABLE_ALLOWED = {
    # Wording printed on pieces; changes with the piece templates, not with chat prices.
    "packages/api/src/qualify_api/creative/data_templates.py",
    # Not names: folds the currency words read in a clip's text into one token each.
    "packages/api/src/qualify_api/creative/clip_text_data.py",
}


def _names_currencies(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=True):
            if (
                isinstance(key, ast.Constant)
                and isinstance(key.value, str)
                and key.value.upper() == "COP"
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                return True
    return False


def test_no_other_module_keeps_a_currency_name_table() -> None:
    found = {
        path.relative_to(ROOT).as_posix()
        for folder in ("Qualify", "packages/api/src")
        for path in (ROOT / folder).rglob("*.py")
        if not path.name.startswith("test_")
        and _names_currencies(ast.parse(path.read_text(encoding="utf-8")))
    }
    assert found - _OWN_TABLE_ALLOWED == set(), "use qualify_shared.money.CURRENCIES"
