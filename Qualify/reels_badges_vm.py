"""The reel badges on the cards of «Ideas para tus reels» — RF-09 UI (m-25119466, epic
m-24872324; backend `qualify_api.referentes.reel_badges`, formula `rb-1` over `cm-1`).
Pure — no database, no network — so every word and figure is tested offline
(`Qualify/test_reels_badges_vm.py`).

What a card says about how a reel does:

- «En ascenso» (`Badge.key == "rising"`) and its figure, «x2,4 vistas», in ONE pill over
  the picture. The figure is the badge's own lift (`provenance.value`: views over the median
  of the account's measurable reels of 90 days), never the run's ~30-day median the card
  used before RF-09 — two medians made «x2,4 sobre su media» and «En ascenso» disagree.
  So a card shows a figure only when the reel is «En ascenso» (lift ≥ 2,0), and the
  pill and the figure can never contradict each other. «Detalles» says the figure in
  full: «Vistas sobre su media: x2,4».
- «Top 10 % de tu rubro» (`"top_rubro"`): its own pill, under the first one. Only for an
  account of the brand's rubro (`brand_rubros`): a brand whose Brand Kit has no rubro of
  the catalog gets none (the backend's rule: an empty collection means «no known
  rubro»).

The card keys written here (all strings, "" = nothing to paint): `rising`, `lift_figure`,
`lift_views` (the pill's figure, «x2,4 vistas»), `lift` (the full words, the pill's
tooltip), `lift_tone` (always ""), `top_rubro` and `cover_label` (the cover button's
accessible name, badges included).
They are reset on every card, so a card never keeps a figure measured some other way.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from qualify_api.referentes.reel_badges import (
    BADGE_RISING,
    BADGE_TOP_RUBRO,
    LABEL_RISING,
    LABEL_TOP_RUBRO,
    Badge,
)
from qualify_api.referentes.reviewed_reels import NicheOption

#: «Detalles»: the label of the figure row (the value is `lift_figure`).
LIFT_DETAIL = "Vistas sobre su media"
#: The cover button's accessible name (it plays the reel in its place).
COVER_LABEL = "Ver el reel aquí"

Key = tuple[str, str]


def brand_rubros(niche: NicheOption) -> frozenset[str]:
    """The rubro keys «Top 10 % de tu rubro» may be given in: the Brand Kit's catalog key,
    or none at all when it has only the owner's own words or nothing — «tu rubro» must
    be true, so an unknown rubro gives no «Top 10 %» (never «every rubro»)."""
    key = niche.key.strip()
    return frozenset({key}) if key else frozenset()


def lift_figure(value: float) -> str:
    """«x2,4» (one decimal, Spanish comma, «x3» for 3,0), «x25» from 10 on."""
    if value >= 10:
        return f"x{round(value)}"
    figure = f"{value:.1f}".replace(".", ",")
    return f"x{figure.removesuffix(',0')}"


def lift_views(figure: str) -> str:
    """«x2,4 vistas» — the figure as the pill says it (Deivid, 2026-11-27)."""
    return f"{figure} vistas" if figure else ""


def lift_words(figure: str) -> str:
    """«x2,4 sobre su media» — the figure in full words."""
    return f"{figure} sobre su media" if figure else ""


def badge_fields(badges: Sequence[Badge]) -> dict[str, str]:
    """The card keys one reel's badges paint (every key present; "" when not earned)."""
    by_key = {badge.key: badge for badge in badges}
    rising = by_key.get(BADGE_RISING)
    top = by_key.get(BADGE_TOP_RUBRO)
    figure = lift_figure(rising.provenance.value) if rising is not None else ""
    spoken = [COVER_LABEL + "."]
    if rising is not None:
        times = figure.removeprefix("x")
        spoken.append(f"{LABEL_RISING}: {times} veces su media.")
    if top is not None:
        spoken.append(f"{LABEL_TOP_RUBRO}.")
    return {
        "rising": LABEL_RISING if rising is not None else "",
        "lift_figure": figure,
        "lift_views": lift_views(figure),
        "lift": lift_words(figure),
        # `reels.reel_card`'s tone of the old figure: nothing paints it any more
        "lift_tone": "",
        "top_rubro": LABEL_TOP_RUBRO if top is not None else "",
        # the cover is a button whose `aria-label` replaces what is painted on it: the
        # badges are said here, or a screen reader never hears them
        "cover_label": " ".join(spoken) if len(spoken) > 1 else COVER_LABEL,
    }


#: Every badge key «empty» — what a card carries until its badges are read.
NO_BADGES: dict[str, str] = badge_fields(())


def with_reel_badges(
    cards: Sequence[dict[str, str]], badges: Mapping[Key, Sequence[Badge]]
) -> list[dict[str, str]]:
    """The cards with their badges, by `(network, id)`. A card the badges do not name
    gets none — and loses any figure it carried, so the only «sobre su media» a card
    shows is the badge's. Never drops or reorders a card (no sorting by badge: the
    epic's decision)."""
    return [
        {**card, **badge_fields(badges.get((card.get("network", ""), card.get("id", "")), ()))}
        for card in cards
    ]


__all__ = [
    "COVER_LABEL",
    "LIFT_DETAIL",
    "NO_BADGES",
    "badge_fields",
    "brand_rubros",
    "lift_figure",
    "lift_views",
    "lift_words",
    "with_reel_badges",
]
