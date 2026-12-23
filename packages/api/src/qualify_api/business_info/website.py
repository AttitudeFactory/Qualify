"""The business's website as it is kept and printed (m-25396352). Pure: no network call, ever."""

from __future__ import annotations

import re
import unicodedata

from qualify_api.business_info.errors import (
    WebsiteEmpty,
    WebsiteInvalid,
    WebsiteIsFacebook,
    WebsiteIsInstagram,
    WebsiteIsWhatsApp,
    WebsiteTooLong,
)

MAX_WEBSITE_CHARS = 60

_SCHEME = re.compile(r"https?://", re.IGNORECASE)
_AFTER_HOST = re.compile(r"[/?#]")
#: A part of the host: ASCII and the accented Latin letters (ñ, é, ü), digits and hyphens.
_LETTER = "a-zß-öø-ÿ"
_LABEL = re.compile(rf"(?!-)[{_LETTER}0-9-]+(?<!-)")
_TOP_LEVEL = re.compile(rf"[{_LETTER}]{{2,}}")
#: Blank or invisible characters that Unicode does not class as space or control.
_UNSEEN = re.compile(
    "[\u034f\u115f\u1160\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0"
    "\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)
_NOT_A_WEBSITE = (
    (("instagram.com", "instagr.am", "ig.me"), WebsiteIsInstagram),
    (("wa.me", "wa.link", "whatsapp.com"), WebsiteIsWhatsApp),
    (("facebook.com", "fb.com", "fb.me", "m.me", "fb.watch"), WebsiteIsFacebook),
)


def clean_website(value: str) -> str:
    """`value` as people write it → host in lower case, no scheme and no trailing slash; what
    follows the host stays as typed. Raises the `BusinessInfoError` that says why not."""
    text = unicodedata.normalize("NFC", (value or "").strip())
    if not text:
        raise WebsiteEmpty()
    if _UNSEEN.search(text) or any(
        c.isspace() or unicodedata.category(c).startswith("C") for c in text
    ):
        raise WebsiteInvalid()
    scheme = _SCHEME.match(text)
    if scheme:
        text = text[scheme.end() :]
    cut = _AFTER_HOST.search(text)
    end = cut.start() if cut else len(text)
    # A port, another scheme, an e-mail or a user:password fails here: «:» and «@» are no part
    # of a host.
    host, rest = text[:end].lower(), text[end:]
    *labels, top = host.split(".")
    if (
        not labels
        or not all(_LABEL.fullmatch(label) for label in labels)
        or not _TOP_LEVEL.fullmatch(top)
    ):
        raise WebsiteInvalid()
    for domains, refusal in _NOT_A_WEBSITE:
        if any(host == d or host.endswith(f".{d}") for d in domains):
            raise refusal()
    cleaned = (host + rest).rstrip("/")
    if len(cleaned) > MAX_WEBSITE_CHARS:
        raise WebsiteTooLong()
    return cleaned
