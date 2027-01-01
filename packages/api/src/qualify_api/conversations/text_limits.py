"""Instagram's limit for one text message, and the one way Qualify measures it.

`send-message.md` («Limitations»): 1000 **UTF-8 bytes**, not characters — an accented
letter or «ñ» takes two, an emoji four or more (m-25460582). The service, the follow-ups,
both senders and the screens measure with `utf8_len`. No imports from the package: every
module in it can use this one.
"""

from __future__ import annotations

import unicodedata
from typing import Final

MAX_REPLY_BYTES: Final = 1000

_ZWNJ, _ZWJ = "\u200c", "\u200d"


def utf8_len(text: str) -> int:
    """The size of `text` as Instagram counts it."""
    return len(text.encode("utf-8"))


def _is_regional_indicator(char: str) -> bool:
    return "\U0001f1e6" <= char <= "\U0001f1ff"


def can_cut(text: str, index: int) -> bool:
    """False when cutting `text` before `text[index]` would break what a person sees as one
    character: combining accents, variation selectors and keycaps, ZWJ sequences, skin
    tones, subdivision-flag tags and two-letter flags."""
    if not 0 < index < len(text):
        return True
    before, after = text[index - 1], text[index]
    if before == _ZWJ or after in (_ZWNJ, _ZWJ):
        return False
    if unicodedata.category(after).startswith("M"):
        return False
    if "\U0001f3fb" <= after <= "\U0001f3ff" or "\U000e0020" <= after <= "\U000e007f":
        return False
    if _is_regional_indicator(after):
        # Flags pair up from the start of the run: an odd count before means mid-flag.
        start = index
        while start > 0 and _is_regional_indicator(text[start - 1]):
            start -= 1
        return (index - start) % 2 == 0
    return True
