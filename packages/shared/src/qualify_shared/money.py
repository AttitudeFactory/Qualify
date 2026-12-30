"""Currencies: one table, one number format, one price as a client reads it in a chat.

A price carries its code («$45.000 COP», «$9,99 USD») because pesos and dollars must never
both read just «$» (Bianki, 2026-11-30). Other formats live elsewhere on purpose: pieces
(`catalog.read.price_label`), Meta's catalog and forms, campaigns and metrics screens.

Pure and stdlib only: nothing is converted, and amounts in different currencies are never
added together.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Final

#: Joins amount and code, so a phone never splits «$9,99 / USD».
NBSP: Final = "\u00a0"


@dataclass(frozen=True)
class Currency:
    code: str
    #: Written before the number («$», «Bs.» + `NBSP`); "" writes the code after it instead.
    symbol: str
    #: A shared symbol («$») needs the code after the amount.
    code_after: bool
    one: str  # «peso colombiano»
    many: str  # «pesos colombianos»
    short: str  # «pesos»


CURRENCIES: Final[dict[str, Currency]] = {
    c.code: c
    for c in (
        Currency("COP", "$", True, "peso colombiano", "pesos colombianos", "pesos"),
        Currency("USD", "$", True, "dólar", "dólares", "dólares"),
        Currency("VES", f"Bs.{NBSP}", False, "bolívar", "bolívares", "bolívares"),
        Currency("UYU", "$", True, "peso uruguayo", "pesos uruguayos", "pesos"),
        Currency("USDT", "", False, "USDT", "USDT", "USDT"),
        Currency("EUR", "€", False, "euro", "euros", "euros"),
        Currency("CLP", "$", True, "peso chileno", "pesos chilenos", "pesos"),
        Currency("ARS", "$", True, "peso argentino", "pesos argentinos", "pesos"),
        Currency("MXN", "$", True, "peso mexicano", "pesos mexicanos", "pesos"),
        Currency("PEN", "", False, "sol", "soles", "soles"),
    )
}


def clean_code(code: str | None) -> str:
    return (code or "").strip().upper()


def currency_name(code: str | None) -> str:
    """«Pesos colombianos (COP)», as a picker lists it; an unknown code as-is; none → ""."""
    clean = clean_code(code)
    known = CURRENCIES.get(clean)
    if known is None or known.many == clean:
        return clean
    return f"{known.many[0].upper()}{known.many[1:]} ({clean})"


def currency_words(code: str | None) -> str:
    """«pesos», «bolívares», as in «en pesos»; an unknown code as-is; none → ""."""
    clean = clean_code(code)
    known = CURRENCIES.get(clean)
    return known.short if known else clean


def format_number(amount: Decimal) -> str:
    """«12.500» / «9,99»: thousands with `.`, decimals with `,` only when the amount has
    cents. An amount too large to round (beyond 28 digits) is written as is rather than
    raising (m-25018684)."""
    try:
        q = amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        return str(amount)
    if q == q.to_integral_value():
        return f"{int(q):,}".replace(",", ".")
    return f"{q:,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def format_price(amount: Decimal, currency: str | None) -> str:
    """«$45.000 COP», «Bs. 1.500,50», «€10,50», «18 USDT»; with no currency just the number
    (one is never invented). The spaces shown are no-break (`NBSP`)."""
    code = clean_code(currency)
    number = format_number(amount)
    if not code:
        return number
    sign = "-" if number.startswith("-") else ""
    number = number.removeprefix("-")
    known = CURRENCIES.get(code)
    if known is None or not known.symbol:
        return f"{sign}{number}{NBSP}{code}"
    text = f"{sign}{known.symbol}{number}"
    return f"{text}{NBSP}{code}" if known.code_after else text


def add_by_currency(pairs: Iterable[tuple[str | None, Decimal]]) -> dict[str, Decimal]:
    """One total per currency (`""` = none), currencies sorted."""
    totals: dict[str, Decimal] = {}
    for currency, amount in pairs:
        code = clean_code(currency)
        totals[code] = totals.get(code, Decimal("0")) + amount
    return dict(sorted(totals.items()))


def format_totals(totals: Mapping[str, Decimal]) -> str:
    """«$58.000 COP + $7 USD», in the mapping's order; «0» when there is nothing."""
    if not totals:
        return "0"
    return " + ".join(format_price(amount, code) for code, amount in totals.items())
