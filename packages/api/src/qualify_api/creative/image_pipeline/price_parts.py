"""A catalog price in the parts the brand templates draw: symbol, amount and code."""

from __future__ import annotations

import re

_PRICE = re.compile(r"^\s*(?P<symbol>\D*?)\s*(?P<amount>\d[\d.,]*)\s*(?P<code>[A-Za-z]*)\s*$")


def price_value(label: str, currency_code: str) -> dict[str, str]:
    """The catalog's label in the parts the template draws; whole when it does not split."""
    match = _PRICE.match(label)
    if match is None:
        return {"amount": label.strip()}
    out = {"amount": match["amount"], "symbol": match["symbol"]}
    code = match["code"] or currency_code
    out["code"] = "" if code.lower() == match["symbol"].strip(". ").lower() else code
    return {k: v for k, v in out.items() if v}
