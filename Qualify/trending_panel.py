"""The "Tendencias e inspiración" panel (QUA-113, Fase 1) — moved out of
`stories_page.py` unchanged in look and behavior, bound to `TrendingState`
(`trending_state.py`) instead of `StoriesState`, so any publish flow can show it.

Reference only: Meta's trending audio (`GET /ig_audio`, needs the active flow's
account — `TrendingState.audio_connection_id`) and QUA-107's TikTok/Instagram trending
content (ScrapeCreators, no account needed). Nothing here is ever fetched on screen
load, and nothing here ever reaches a publish call.
"""

from __future__ import annotations

import reflex as rx

from .stories_vm import TrendAudioOptionVM, TrendingVideoVM
from .trending_state import TrendingState
from .ui import callout, card, media_thumb, removable_pill, section
from .ui import tokens as T

# ---------------------------------------------------------------------------
# Meta trending-audio reference (`GET /ig_audio`) — informational only.


def _trend_option(option: TrendAudioOptionVM) -> rx.Component:
    """One row of the compact Meta audio list — title first (primary), artist and
    duration secondary, the whole row clickable. Deliberately a plain list row, not
    a card: no border box, no thumbnail (Meta's `ig_audio` never carries cover art).

    The play button is a SIBLING of the selection button, never nested inside it —
    a `<button>` cannot contain another `<button>` per the HTML5 spec."""
    selected = TrendingState.selected_trend_audio_id == option.audio_id
    is_playing_this = (
        TrendingState.playing_audio_id == option.audio_id
    ) & TrendingState.is_audio_playing
    return rx.hstack(
        rx.box(
            rx.cond(
                option.has_preview,
                rx.icon_button(
                    rx.cond(
                        is_playing_this,
                        rx.icon("pause", size=T.ICON_MD),
                        rx.icon("play", size=T.ICON_MD),
                    ),
                    variant="ghost",
                    size="1",
                    aria_label=rx.cond(is_playing_this, "Pausar", "Escuchar"),
                    class_name=rx.cond(
                        is_playing_this, "q-trend-play q-trend-play--on", "q-trend-play"
                    ),
                    on_click=TrendingState.toggle_audio_preview(
                        option.audio_id, option.preview_url
                    ),
                ),
            ),
            width="1.75rem",
            flex_shrink="0",
        ),
        rx.button(
            rx.hstack(
                rx.cond(
                    selected,
                    rx.icon(
                        "circle-check", size=14, color=T.tone_color("accent", 9), flex_shrink="0"
                    ),
                    rx.icon("music", size=14, color=T.TEXT_FAINT, flex_shrink="0"),
                ),
                rx.vstack(
                    rx.text(option.title, size="2", weight="medium"),
                    rx.cond(
                        option.artist_or_creator != "",
                        rx.text(option.artist_or_creator, size="1", color=T.TEXT_MUTED),
                    ),
                    align_items="start",
                    spacing="0",
                ),
                rx.spacer(),
                rx.cond(
                    option.duration_label != "",
                    rx.text(option.duration_label, size="1", color=T.TEXT_MUTED, flex_shrink="0"),
                ),
                align="center",
                spacing="3",
                width="100%",
                padding_right="0.5rem",
            ),
            variant="ghost",
            color_scheme=T.tone_scale("neutral"),
            # The chosen row is washed in the accent (`.q-trend-row[data-selected]`).
            class_name="q-trend-row",
            data_selected=rx.cond(selected, "true", "false"),
            aria_pressed=rx.cond(selected, "true", "false"),
            size="2",
            width="100%",
            on_click=TrendingState.select_trend_audio(option.audio_id, option.title),
        ),
        align="center",
        spacing="0",
        width="100%",
        padding_right="0.5rem",
        class_name="q-trend-row-wrap",
    )


def _trend_audio_section() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.button(
                rx.icon("sparkles", size=14),
                "Sugerir audio en tendencia",
                variant="soft",
                size="2",
                loading=TrendingState.is_loading_trend,
                disabled=TrendingState.audio_connection_id == "",
                on_click=TrendingState.suggest_audio,
            ),
            # The chosen audio is a value the product proposed and the operator keeps or
            # drops — `removable_pill(suggested=True)`, with a real ✕ button.
            rx.cond(
                TrendingState.selected_trend_audio_id != "",
                removable_pill(
                    TrendingState.selected_trend_audio_title,
                    TrendingState.clear_trend_audio,
                    icon="music",
                    suggested=True,
                    remove_label="Quitar el audio elegido",
                ),
            ),
            align="center",
            spacing="2",
            wrap="wrap",
        ),
        rx.hstack(
            rx.input(
                rx.input.slot(rx.icon("search", size=14)),
                placeholder="Buscar audio por nombre o artista…",
                value=TrendingState.audio_search_query,
                on_change=TrendingState.set_audio_search_query,
                disabled=TrendingState.audio_connection_id == "",
                size="2",
                width="100%",
            ),
            rx.button(
                "Buscar",
                variant="soft",
                size="2",
                loading=TrendingState.is_loading_trend,
                disabled=TrendingState.audio_connection_id == "",
                on_click=TrendingState.search_audio,
            ),
            align="center",
            spacing="2",
            width="100%",
        ),
        rx.text(
            "Solo una referencia para ti — no se adjunta a la publicación.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            TrendingState.trend_expanded & (TrendingState.trend_options.length() > 0),
            rx.vstack(
                rx.hstack(
                    rx.text("Resultados", size="1", weight="medium", color=T.TEXT_MUTED),
                    rx.spacer(),
                    rx.button(
                        rx.icon("x", size=12),
                        "Ocultar",
                        variant="soft",
                        color_scheme=T.tone_scale("neutral"),
                        size="1",
                        on_click=TrendingState.close_trend_audio,
                    ),
                    align="center",
                    width="100%",
                    padding_bottom="0.25rem",
                ),
                rx.foreach(TrendingState.trend_options, _trend_option),
                spacing="0",
                width="100%",
            ),
        ),
        width="100%",
        spacing="2",
        align_items="start",
    )


# ---------------------------------------------------------------------------
# QUA-107: ScrapeCreators trending discovery — TikTok + Instagram, reference only.
# Independent of the connection selector above: these buttons are never disabled by
# `audio_connection_id`, unlike `_trend_audio_section`'s Meta-backed suggestion.


def _trending_error(message: rx.Var[str]) -> rx.Component:
    """A trending read that could not run (vendor down, or its metered gate refused —
    ADR 42 R2): said in words, never an empty list."""
    return callout(message, "warn")


def _trending_thumbnail(candidate: TrendingVideoVM) -> rx.Component:
    return media_thumb(
        candidate.thumbnail_url, has=candidate.has_thumbnail, size="56px", icon="film", icon_size=20
    )


def _song_detail_panel() -> rx.Component:
    """Renders `TrendingState.song_detail` — only mounted once it is non-`None` (see
    `_trending_video_card`'s guard), so no field here needs its own None-check
    besides `user_count`/`recommend_status`, which the vendor may omit."""
    detail = TrendingState.song_detail
    is_playing_this = (
        TrendingState.playing_audio_id == detail.audio_id
    ) & TrendingState.is_audio_playing
    return rx.vstack(
        rx.text(detail.display_label, size="2", weight="medium"),
        rx.cond(
            detail.has_preview,
            rx.hstack(
                rx.icon_button(
                    rx.cond(
                        is_playing_this,
                        rx.icon("pause", size=T.ICON_MD),
                        rx.icon("play", size=T.ICON_MD),
                    ),
                    variant="soft",
                    color_scheme=T.tone_scale("neutral"),
                    size="1",
                    aria_label=rx.cond(is_playing_this, "Pausar", "Escuchar"),
                    class_name=rx.cond(
                        is_playing_this, "q-trend-play q-trend-play--on", "q-trend-play"
                    ),
                    on_click=TrendingState.toggle_audio_preview(
                        detail.audio_id, detail.preview_url
                    ),
                ),
                rx.text("Escuchar", size="1", color=T.TEXT_MUTED),
                spacing="2",
                align="center",
            ),
        ),
        rx.cond(
            detail.has_user_count,
            rx.hstack(
                rx.icon("users", size=12, color=T.TEXT_FAINT),
                rx.text(detail.user_count, " videos la usan", size="1", color=T.TEXT_MUTED),
                spacing="1",
            ),
        ),
        rx.hstack(
            rx.button(
                "Usar esta canción",
                size="1",
                variant="soft",
                on_click=TrendingState.select_trend_audio(detail.audio_id, detail.title),
            ),
            rx.button(
                rx.icon("search", size=12),
                "Buscar en Instagram",
                size="1",
                variant="soft",
                color_scheme=T.tone_scale("neutral"),
                disabled=TrendingState.audio_connection_id == "",
                loading=TrendingState.is_loading_trend,
                on_click=TrendingState.search_song_on_meta(detail.title),
            ),
            spacing="2",
            wrap="wrap",
        ),
        spacing="2",
        align_items="start",
        class_name="q-trend-detail",
    )


def _trending_video_card(candidate: TrendingVideoVM) -> rx.Component:
    is_expanded = TrendingState.expanded_song_id == candidate.music_id
    return card(
        rx.hstack(
            _trending_thumbnail(candidate),
            rx.vstack(
                rx.text(
                    rx.cond(candidate.caption != "", candidate.caption, "(sin descripción)"),
                    size="2",
                    weight="medium",
                    max_width="360px",
                    overflow="hidden",
                    text_overflow="ellipsis",
                    white_space="nowrap",
                ),
                rx.text(candidate.author_label, size="1", color=T.TEXT_MUTED),
                rx.hstack(
                    rx.text("♥ ", candidate.likes_label, size="1", color=T.TEXT_MUTED),
                    rx.text("💬 ", candidate.comments_label, size="1", color=T.TEXT_MUTED),
                    rx.cond(
                        candidate.plays_label != "",
                        rx.text("▶ ", candidate.plays_label, size="1", color=T.TEXT_MUTED),
                    ),
                    spacing="3",
                ),
                rx.cond(
                    candidate.permalink != "",
                    rx.link("Ver original", href=candidate.permalink, target="_blank", size="1"),
                ),
                align_items="start",
                spacing="1",
            ),
            align_items="start",
            spacing="3",
            width="100%",
        ),
        rx.box(
            rx.cond(
                candidate.has_music,
                rx.vstack(
                    rx.button(
                        "Ver detalle de la canción",
                        variant="ghost",
                        size="1",
                        loading=is_expanded & TrendingState.is_loading_song_detail,
                        on_click=TrendingState.expand_song(
                            candidate.music_id, candidate.music_title
                        ),
                    ),
                    rx.cond(
                        is_expanded,
                        rx.cond(
                            TrendingState.song_detail,
                            _song_detail_panel(),
                            rx.cond(
                                TrendingState.song_detail_error != "",
                                _trending_error(TrendingState.song_detail_error),
                            ),
                        ),
                    ),
                    spacing="1",
                    width="100%",
                ),
            ),
            min_height="2.25rem",
            margin_top="0.5rem",
            width="100%",
        ),
        padding="0.75rem",
    )


def _trending_platform_section(
    *,
    label: str,
    icon: str,
    items: rx.Var[list[TrendingVideoVM]],
    expanded: rx.Var[bool],
    is_loading: rx.Var[bool],
    on_toggle: rx.event.EventHandler,
    on_refresh: rx.event.EventHandler,
    error: rx.Var[str],
) -> rx.Component:
    """One platform's trending block, full width — stacked with its sibling below
    (never a side-by-side column) precisely because a TikTok card can expand a song
    detail panel inline and an Instagram one never does (Reels carry no music), so
    two columns of these next to each other drift out of alignment the moment one
    expands. Stacking removes the "must match height" problem structurally instead
    of bounding it with a fixed/scrollable height.

    The main button drives fetch AND collapse/expand (follow-up: "cómo cierro
    esto") — `on_toggle` never re-fetches once `items` is already cached, only the
    very first click per platform does. The separate refresh icon (follow-up: "cómo
    actualizo") ALWAYS re-fetches, bypassing that cache — it only appears once there
    is something to refresh."""
    return rx.vstack(
        rx.hstack(
            rx.button(
                rx.icon(icon, size=14),
                label,
                rx.cond(
                    items.length() > 0,
                    rx.icon(rx.cond(expanded, "chevron-up", "chevron-down"), size=14),
                    rx.fragment(),
                ),
                variant="soft",
                size="2",
                loading=is_loading,
                on_click=on_toggle,
            ),
            rx.cond(
                items.length() > 0,
                rx.icon_button(
                    rx.icon("refresh-cw", size=14),
                    variant="ghost",
                    color_scheme=T.tone_scale("neutral"),
                    size="2",
                    loading=is_loading,
                    title="Actualizar con contenido nuevo",
                    aria_label="Actualizar con contenido nuevo",
                    on_click=on_refresh,
                ),
                rx.fragment(),
            ),
            align="center",
            spacing="2",
        ),
        rx.cond(error != "", _trending_error(error)),
        rx.cond(
            expanded & (items.length() > 0),
            rx.vstack(rx.foreach(items, _trending_video_card), spacing="2", width="100%"),
        ),
        width="100%",
        spacing="2",
        align_items="start",
    )


def _trending_discovery_section() -> rx.Component:
    """QUA-107: TikTok + Instagram trending, shown for reference only. Explicit,
    operator-triggered per platform — never fetched on screen load."""
    return rx.vstack(
        rx.text(
            "Contenido y audios en tendencia, de forma general — no representa "
            "exclusivamente una región ni tu país. Solo referencia visual: nada se "
            "descarga ni se adjunta automáticamente a la historia.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        _trending_platform_section(
            label="Tendencia en TikTok",
            icon="music",
            items=TrendingState.tiktok_trending,
            expanded=TrendingState.tiktok_trending_expanded,
            is_loading=TrendingState.is_loading_tiktok_trending,
            on_toggle=TrendingState.toggle_tiktok_trending,
            on_refresh=TrendingState.discover_tiktok_trending,
            error=TrendingState.tiktok_trending_error,
        ),
        rx.divider(),
        _trending_platform_section(
            label="Tendencia en Instagram",
            icon="film",
            items=TrendingState.instagram_trending,
            expanded=TrendingState.instagram_trending_expanded,
            is_loading=TrendingState.is_loading_instagram_trending,
            on_toggle=TrendingState.toggle_instagram_trending,
            on_refresh=TrendingState.discover_instagram_trending,
            error=TrendingState.instagram_trending_error,
        ),
        width="100%",
        spacing="3",
    )


def _audio_preview_player() -> rx.Component:
    """The ONE shared player behind every play/pause button on this screen (Meta's
    audio list and the TikTok song-detail panel) — driven entirely by
    `playing_audio_url`/`is_audio_playing`, so only one preview is ever sounding at
    a time."""
    return rx.box(
        rx.audio(
            src=TrendingState.playing_audio_url,
            playing=TrendingState.is_audio_playing,
            controls=False,
            on_ended=TrendingState.audio_preview_stopped,
            on_error=TrendingState.audio_preview_stopped,
        ),
        display="none",
    )


def trending_card() -> rx.Component:
    return card(
        rx.vstack(
            _audio_preview_player(),
            rx.hstack(
                rx.icon("sparkles", size=T.ICON_MD, color=T.tone_color("info", 9)),
                rx.heading("Tendencias e inspiración", size="3", as_="h2"),
                spacing="2",
                align="center",
            ),
            rx.divider(),
            section("Audio en tendencia", _trend_audio_section()),
            rx.divider(),
            section("Contenido en tendencia", _trending_discovery_section()),
            spacing="4",
            align_items="stretch",
            width="100%",
        ),
        padding="1.5rem",
    )
