"""A link to preparation, never a claim that the source is eligible or a paid action."""

from __future__ import annotations

import reflex as rx

from .promotion_vm import (
    STORY_COVER_PENDING,
    STORY_CREATE_ANOTHER,
    STORY_FORMAT,
    STORY_HAS_AD,
    STORY_PROMOTE,
)
from .ui import button_link
from .ui import tokens as T


def promotion_event_query(query: rx.Var[str], event_id: rx.Var[str]) -> rx.Var[str]:
    """Keep a published calendar source bound while preserving the week return address."""
    return query + "&evento=" + event_id


def promotion_link(
    piece_id: rx.Var[str],
    *,
    query: rx.Var[str] | str = "",
    label: rx.Var[str] | str = "Promocionar",
    full_width: bool = False,
) -> rx.Component:
    """Always a secondary action: soft gray. `full_width`: as wide as the card's buttons."""
    return button_link(
        rx.icon("megaphone", size=16),
        label,
        variant="soft",
        color_scheme="gray",
        size="2",
        min_height="44px",
        # a column that stretches its children must not widen it, unless asked to
        **({"width": "100%"} if full_width else {"align_self": "flex-start"}),
        href="/drafts/" + piece_id + "/promote" + query,
    )


def card_promotion_link(post: rx.Var, *, full_width: bool = False) -> rx.Component:
    """The gallery card's and «Sin programar»'s promote link (HIS-1, m-25130281): a
    historia opens the story-only ad (`?formato=historia`) only when it has a source
    (`story_ad_ready`, never an empty wizard); any other POST, once it went out, the
    wizard as before."""
    return rx.cond(
        post.is_story,
        rx.fragment(
            # N3 (m-25142902): the card says the historia already has a story ad.
            rx.cond(
                post.story_ad_exists,
                rx.text(STORY_HAS_AD, size="2", color=T.TEXT_MUTED),
            ),
            story_promotion_offer(
                post.post_id,
                post.story_ad_ready,
                post.story_cover_pending,
                post.story_ad_exists,
                full_width=full_width,
            ),
        ),
        rx.cond(post.used_count > 0, promotion_link(post.post_id, full_width=full_width)),
    )


def story_promotion_offer(
    piece_id: rx.Var[str],
    ready: rx.Var[bool],
    cover_pending: rx.Var[bool],
    exists: rx.Var[bool] | bool = False,
    *,
    full_width: bool = False,
) -> rx.Component:
    """A historia's «Promocionar como anuncio» (cards and its own page, m-25188222): the
    link when the story-only ad has a source; while N1's cover of its video is being made,
    a line saying so instead of nothing; else nothing."""
    return rx.cond(
        ready,
        promotion_link(
            piece_id,
            query="?formato=" + STORY_FORMAT,
            label=rx.cond(exists, STORY_CREATE_ANOTHER, STORY_PROMOTE),
            full_width=full_width,
        ),
        rx.cond(cover_pending, rx.text(STORY_COVER_PENDING, size="2", color=T.TEXT_MUTED)),
    )
