"""Design tokens for the Qualify CRM UI.

The single place a screen may take a colour, radius, gutter or duration from. Colours
resolve to Radix Themes scales (so light/dark is free and every step has a defined
contrast role); layout, shape and motion resolve to the ``--q-*`` CSS variables declared
in ``assets/qualify.css`` so a page reads the same value the stylesheet does.

Naming rule: tokens are named by **role**, never by value or by hue. A screen asks for
``TONE_ERROR``, not for ``"tomato"``, so that the mapping can move once and everywhere.

Reference: docs/design-system.md §3.
"""

from __future__ import annotations

from typing import Literal

import reflex as rx

# ---------------------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------------------

PAGE_X = "var(--q-page-x)"
"""Horizontal gutter inside a page panel (2rem desktop, 1rem below 900px)."""

SCROLL_MARGIN_TOP = "var(--q-sticky-header-height, 8rem)"
"""Measured sticky header height of the nearest page or drawer; safe before JS loads."""

MAP_HEIGHT = f"clamp(24rem, calc(100vh - {SCROLL_MARGIN_TOP} - 13.5rem), 52rem)"
"""The menu map: what is left of the window under the header, the title and the fixed line, so
the zoom buttons at its foot are in sight without scrolling."""

MAP_HEIGHT_NO_HELP = f"clamp(24rem, calc(100vh - {SCROLL_MARGIN_TOP} - 10.25rem), 52rem)"
"""The same without the paragraph over the fixed line."""

SIDE_PANEL_MAX_HEIGHT = f"calc(100vh - {SCROLL_MARGIN_TOP} - 8rem)"
"""A panel pinned under the header, below its own row of tabs, that scrolls by itself."""


def pinned_header_js(root: str) -> str:
    """A JS expression: the part of the page header in ``root`` (a JS expression for an
    element, may be null) that stays pinned while the panel scrolls — the whole
    `.q-page-header` sheet, or on a phone only its bar (m-25142793: the sheet has no box
    there, so its rect is empty). Null when ``root`` has no page header."""
    return (
        "((h) => h && h.getClientRects && !h.getClientRects().length"
        " ? h.querySelector('.q-page-head-bar') : h)"
        f"({root}?.querySelector('.q-page-header'))"
    )


GAP = "var(--q-gap)"
"""Air between the floating blocks — sidebar islands, main panel, page edge."""

SIDEBAR_W = "var(--q-sidebar-w)"
SIDEBAR_ZEN_W = "var(--q-sidebar-zen-w)"
CONTENT_MAX = "var(--q-content-max)"
#: §11.3: a form or a wizard step never reads wider than this, however wide the panel.
READ_MAX = "var(--q-read-max)"
#: Widest a short confirmation (`rx.alert_dialog`) gets; a phone narrows it on its own.
DIALOG_MAX = "28rem"

PAD_HEADER = f"1.5rem {PAGE_X} 1rem {PAGE_X}"
"""Page header block: title row + subtitle."""

PAD_BODY = f"1.25rem {PAGE_X} 2rem {PAGE_X}"
"""Everything below the header shares this gutter and bottom breathing room. The top
1.25rem (QUA-146, 2026-10-09; it was 0) keeps the first block off the header's hairline
(`.q-page-header`'s bottom edge) — with 0 every page's first card touched that line."""

PAD_EMPTY = f"4rem {PAGE_X}"
"""Empty states sit lower and centred; the extra top space is deliberate."""

TAP = "var(--q-tap)"
"""The smallest target a thumb can hit (44 px, N12 / WCAG 2.5.5): ``min_height=T.TAP``
on a button or row a phone taps. The one value the screens' old ``_TAP``/``TAP_MIN``/
``_TOUCH_MIN`` copies held (m-25249765)."""

ASSIST_W = "var(--q-assist-w)"
"""Width of the «Qualify te sugiere» column on a wide desktop (360 px, §11.1)."""

ASSIST_PEEK_H = "var(--q-assist-peek-h)"
"""Height of the folded suggestions sheet — the strip that opens it (52 px, §11.4)."""

# ---------------------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------------------

TEXT_READ = "var(--q-text-read)"
"""Font size of text the owner reads through (messages, suggestions, a piece's copy):
14 px on a desktop, 16 px on a phone (docs/design-system.md §11.9)."""

ONE_LINE: dict[str, str] = {
    "overflow": "hidden",
    "text_overflow": "ellipsis",
    "white_space": "nowrap",
}
"""Style props that cut a text to one line with «…». Spread it: ``**T.ONE_LINE``."""

CLAMP_2: dict[str, str] = {
    "display": "-webkit-box",
    "-webkit-line-clamp": "2",
    "-webkit-box-orient": "vertical",
    "overflow": "hidden",
}
"""Style props that cut a text to two lines with «…». Spread it: ``**T.CLAMP_2``."""

# ---------------------------------------------------------------------------------------
# Shape and elevation
# ---------------------------------------------------------------------------------------

RADIUS_ISLAND = "var(--q-radius-island)"
"""Floating surfaces: sidebar islands, the main page panel."""

RADIUS_CARD = "var(--q-radius-card)"
RADIUS_CONTROL = "var(--q-radius-control)"

ELEV_ISLAND = "var(--q-elev-island)"
"""Resting elevation of any surface that floats on the app ground."""

ELEV_LIFT = "var(--q-elev-lift)"
"""Hover elevation — only for surfaces that actually do something when clicked."""

ELEV_OVERLAY = "var(--q-elev-overlay)"
"""Dialogs, popovers, the zen fly-out: things that sit above the page."""

# ---------------------------------------------------------------------------------------
# Motion. Two curves only: `EASE` for opacity/colour, `SPRING` for size and shape.
# ---------------------------------------------------------------------------------------

EASE = "var(--q-ease)"
SPRING = "var(--q-spring)"
DUR_FAST = "var(--q-dur-fast)"
DUR = "var(--q-dur)"
DUR_SLOW = "var(--q-dur-slow)"

# ---------------------------------------------------------------------------------------
# Surfaces and text
# ---------------------------------------------------------------------------------------

GROUND = "var(--color-background)"
"""The app ground the islands float on — Radix's own page background."""

SURFACE_BG = "var(--color-panel-solid)"
"""An island's fill. Radix pairs it with GROUND in both themes, so it reads as
'above the page' in light *and* dark without a per-theme override."""

CARD_BG = rx.color("gray", 2)
"""A card's fill *inside* a page panel. One step off the panel so the card reads as a
block on it — in light the card is slightly grey on white, in dark slightly lighter
than the panel. Do not use SURFACE_BG here: it would match the panel exactly."""

SURFACE_BG_RAISED = rx.color("gray", 3)

BORDER = f"1px solid {rx.color('gray', 5)}"
BORDER_STRONG = f"1px solid {rx.color('gray', 7)}"

TEXT_MUTED = rx.color("gray", 11)
"""Secondary copy: subtitles, helper text, table meta. Step 11 is Radix's first text step:
4.5:1 or more on gray 1-3 and on the solid panel, light and dark."""

TEXT_FAINT = rx.color("gray", 8)
"""Decorative icons only — NOT for text that must be read."""

TEXT_STRONG = rx.color("gray", 12)

# ---------------------------------------------------------------------------------------
# Tones (semantic colour roles) → Radix scale names
# ---------------------------------------------------------------------------------------

Tone = Literal["accent", "ok", "warn", "error", "info", "neutral"]

TONE_SCALE: dict[str, str] = {
    "accent": "accent",  # the brand action colour (teal via rxconfig)
    "ok": "grass",  # healthy, positive, delivered
    "warn": "amber",  # needs attention, degraded, demo/beta
    "error": "tomato",  # failed, revoked, negative
    "info": "blue",  # informational, in progress
    "neutral": "gray",  # unknown, pending, neutral sentiment
}


def tone_scale(tone: str) -> str:
    """Radix scale name for a tone (valid for ``rx.color``). Unknown tones fall back to
    neutral on purpose: an unmapped state must never render as accent or as an alarm."""
    return TONE_SCALE.get(tone, "gray")


def tone_scheme(tone: str) -> dict[str, str]:
    """``color_scheme`` kwargs for a Radix component. Radix components take no
    ``"accent"`` literal — omitting the prop *is* accent — so this returns ``{}`` for
    the accent tone and ``{"color_scheme": <scale>}`` otherwise. Spread it:
    ``**T.tone_scheme(tone)``."""
    scale = tone_scale(tone)
    return {} if scale == "accent" else {"color_scheme": scale}


def tone_color(tone: str, step: int = 9) -> rx.Var:
    """A Radix step of a tone's scale (``9`` = solid, ``11`` = text, ``2/3`` = surface).

    Step 11 of ``ok``/``warn``/``info`` is the scale's ink: step 12 in light, 11 in dark and
    on icons (``assets/qualify.css``, §10.20-6). ``accent`` gets the same from the CSS."""
    scale = tone_scale(tone)
    if step == 11 and tone in ("ok", "warn", "info"):
        return rx.Var.create(f"var(--{scale}-ink)")
    return rx.color(scale, step)


def figure_color(tone: str) -> rx.Var:
    """The colour of a big figure (§10.20-6). Accent, green and amber: step 12 in light; in
    dark step 11 for accent and green and step 10 for amber. Red and blue: step 11, since step
    10 reads under 4.5:1. Gray: step 12, or it would be fainter than the figure's own label."""
    scale = tone_scale(tone)
    if scale == "gray":
        return rx.color(scale, 12)
    if tone not in ("accent", "ok", "warn"):
        return rx.color(scale, 11)
    return rx.Var.create(f"var(--q-figure-{scale}, var(--{scale}-10))")


# ---------------------------------------------------------------------------------------
# Navigation zones. The sidebar groups modules by what the operator is doing, and the
# tint is a *surface*, never a state: it stays at the faint end of the scale so it can
# never be mistaken for a status colour (docs/design-system.md §4.2). Since the menu is
# liquid glass (assets/qualify.css, "Liquid glass menu") the tint is an alpha wash UNDER
# the glass material rather than an opaque fill — an opaque step would hide the ground
# the glass is meant to refract.
# ---------------------------------------------------------------------------------------

ZONE_SCALE: dict[str, str] = {
    "listen": "accent",  # inbound — what the market says
    "publish": "iris",  # outbound — what the business says
    "business": "gray",  # sales metrics, outside the two planes
}


def zone_tint(zone: str) -> rx.Var:
    """Island wash for a zone (alpha step 3 — a surface, not a signal)."""
    return rx.color(ZONE_SCALE.get(zone, "gray"), 3, alpha=True)


def zone_line(zone: str) -> rx.Var:
    """The zone's hairline colour (alpha step 6), drawn by the island's own border."""
    return rx.color(ZONE_SCALE.get(zone, "gray"), 6, alpha=True)


def zone_ink(zone: str) -> rx.Var:
    """The zone's eyebrow label — step 12: on the light glass with its own tint, teal
    step 11 measured 4.1:1, under the 4.5:1 a 12 px label needs (m-25249766)."""
    return rx.color(ZONE_SCALE.get(zone, "gray"), 12)


# ---------------------------------------------------------------------------------------
# Role «hecho con IA» (m-25026602, docs/design-system.md §5.10.1, signed by Deivid on
# 2026-11-26): what the AI makes on the timeline wears the iris scale — the one the
# «publish» zone already loads, so no new colour. A role like a zone, not a state: the
# state of an AI part keeps its tone (`ok`/`warn`/`error`/`info`/`neutral`). The CSS side
# is `--q-ai-*` in assets/qualify.css. Never alone: always the ✦ icon and a word.
# ---------------------------------------------------------------------------------------

AI_SCALE = "iris"
"""Radix scale of the role «hecho con IA» (``color_scheme=T.AI_SCALE`` on a badge)."""

AI_ICON = "sparkles"
"""The ✦ that marks anything made with AI (lucide ``sparkles``)."""


# ---------------------------------------------------------------------------------------
# Platform identity → Radix scale names (always used with the ``outline`` badge variant,
# so identity never looks like a status — see docs/design-system.md §5.3)
# ---------------------------------------------------------------------------------------

PLATFORM_SCALE: dict[str, str] = {
    "instagram": "pink",
    "tiktok": "purple",
    "facebook": "blue",
    "whatsapp": "green",
}

PLATFORM_LABEL: dict[str, str] = {
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "facebook": "Facebook",
    "whatsapp": "WhatsApp",
}


def platform_scale(platform: str) -> str:
    return PLATFORM_SCALE.get(platform, "gray")


# ---------------------------------------------------------------------------------------
# Icon sizes (lucide, in px) — three sizes, no in-betweens
# ---------------------------------------------------------------------------------------

ICON_SM = 14  # inside size-1 buttons/badges
ICON_MD = 18  # nav items, size-2 buttons, inline with body text
ICON_LG = 40  # empty-state illustrations
