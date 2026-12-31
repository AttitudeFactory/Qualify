"""Audience choices use resolved Meta options and separate people from ad positions."""

from __future__ import annotations

import reflex as rx

from .ad_custom_audiences_ui import custom_audiences
from .promotion_audience_vm import (
    CITY_RADIUS_EMPTY_HINT,
    CITY_RADIUS_WRONG_HINT,
    GENDER_LABELS,
    LOCATE_BUTTON_ID,
    NEAR_HOUSING,
    PLACEMENT_LABELS,
    POINT_CAPTURED,
    POINT_DISTANCES,
    POINT_FROM_SAVED,
    POINT_LOADING,
)
from .promotion_state import PromotionState as S
from .ui import callout, card, choice_card, choice_card_check, fold, loading_spinner, tone_badge
from .ui import tokens as T


def _select(label: str, name: str, value: rx.Var[str], options: dict[str, str]) -> rx.Component:
    field_id = "audience-" + name
    return rx.vstack(
        rx.el.label(label, html_for=field_id, font_weight="500"),
        rx.select.root(
            rx.select.trigger(id=field_id, min_height="44px", width="100%"),
            rx.select.content(*[rx.select.item(text, value=key) for key, text in options.items()]),
            value=value,
            on_change=lambda selected: S.audience_edit(name, selected),
            disabled=S.busy,
            size="3",
        ),
        spacing="2",
        width="100%",
    )


def _number(label: str, name: str, value: rx.Var[str]) -> rx.Component:
    field_id = "audience-" + name
    return rx.vstack(
        rx.el.label(label, html_for=field_id, font_weight="500"),
        rx.input(
            id=field_id,
            value=value,
            on_change=lambda text: S.edit(name, text),
            type="number",
            min="17" if name == "radius_km" else "18",
            max="80" if name == "radius_km" else "65",
            disabled=S.busy,
            min_height="44px",
            size="3",
            width="100%",
        ),
        spacing="2",
        width="100%",
    )


def _place(place: rx.Var) -> rx.Component:
    return rx.button(
        rx.vstack(
            rx.text(
                place.label,
                rx.cond(
                    place.kind_label != "",
                    rx.el.span(" " + place.kind_label, color=T.TEXT_MUTED, font_weight="400"),
                ),
                weight="medium",
                overflow_wrap="anywhere",
            ),
            rx.text(place.region + " · " + place.country, size="1", color=T.TEXT_MUTED),
            spacing="1",
            align_items="start",
            width="100%",
        ),
        on_click=S.choose_place(place.key, place.kind),
        disabled=S.busy,
        variant="outline",
        min_height="44px",
        height="auto",
        white_space="normal",
        text_align="left",
        width="100%",
    )


def _interest(interest: rx.Var) -> rx.Component:
    return rx.button(
        interest.label,
        on_click=S.choose_interest(interest.id),
        disabled=S.busy,
        variant="outline",
        min_height="44px",
        white_space="normal",
        height="auto",
        width="100%",
    )


def _selected_interest(interest: rx.Var) -> rx.Component:
    return rx.vstack(
        rx.flex(
            rx.text(interest.label, overflow_wrap="anywhere", flex="1"),
            rx.button(
                "Quitar",
                aria_label="Quitar interés: " + interest.label,
                on_click=S.remove_interest(interest.id),
                variant="ghost",
                disabled=S.busy,
                min_height="44px",
            ),
            align="center",
            wrap="wrap",
            width="100%",
        ),
        rx.cond(
            interest.notice != "active",
            rx.text(
                rx.match(
                    interest.notice,
                    ("retiring", "Meta va a retirar este interés. Quítalo y elige otro."),
                    ("unavailable", "Este interés ya no está disponible. Quítalo y elige otro."),
                    "Meta debe confirmar que este interés sigue disponible "
                    "antes de crear el anuncio.",
                ),
                size="2",
                color=T.TEXT_MUTED,
            ),
        ),
        width="100%",
        spacing="1",
    )


def _people() -> rx.Component:
    return rx.vstack(
        rx.checkbox(
            "Es un anuncio de vivienda",
            checked=S.form.housing,
            on_change=lambda checked: S.option("housing", checked),
            disabled=S.busy,
            min_height="44px",
            class_name="q-check-tall",
        ),
        rx.cond(
            S.form.housing,
            callout(
                "En vivienda no elegimos edades, género ni intereses. Las reglas del lugar "
                "deben comprobarse con Meta antes de crear el anuncio.",
                "info",
            ),
            fold(
                "Más opciones de público",
                rx.vstack(
                    _number("Edad mínima", "age_min", S.form.age_min),
                    _number("Edad máxima (65 significa 65 o más)", "age_max", S.form.age_max),
                    _select("Personas", "gender", S.form.gender, GENDER_LABELS),
                    rx.el.label("Intereses (opcional)", html_for="audience-interest-query"),
                    rx.input(
                        id="audience-interest-query",
                        value=S.interest_query,
                        on_change=lambda value: S.audience_edit("interest_query", value),
                        placeholder="Ejemplo: café",
                        disabled=S.busy,
                        min_height="44px",
                        width="100%",
                        size="3",
                    ),
                    rx.button(
                        "Buscar intereses",
                        on_click=S.search_interests,
                        disabled=S.busy | (S.interest_query.length() < 2),
                        variant="outline",
                        min_height="44px",
                    ),
                    rx.foreach(S.interest_results, _interest),
                    rx.foreach(S.form.interests, _selected_interest),
                    rx.cond(
                        S.form.interests.length() > 0,
                        rx.button(
                            "Ver intereses relacionados",
                            on_click=S.suggest_interests,
                            disabled=S.busy,
                            variant="outline",
                            min_height="44px",
                        ),
                    ),
                    spacing="3",
                    width="100%",
                    align_items="stretch",
                ),
            ),
        ),
        rx.checkbox(
            "Permitir que Meta amplíe el público",
            checked=S.form.advantage_audience,
            on_change=lambda checked: S.option("advantage_audience", checked),
            disabled=S.busy,
            min_height="44px",
            class_name="q-check-tall",
        ),
        spacing="3",
        width="100%",
    )


def _placements() -> rx.Component:
    return fold(
        "Dónde aparece el anuncio",
        rx.vstack(
            rx.text(
                "Esto elige espacios en las redes; el lugar de las personas se elige arriba.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            _select(
                "Espacios en Facebook e Instagram",
                "placement_mode",
                S.form.placement_mode,
                {"automatic": "Que Meta elija", "manual": "Elegir espacios"},
            ),
            rx.cond(
                S.form.placement_mode == "manual",
                rx.vstack(
                    *[
                        rx.checkbox(
                            label,
                            checked=S.form.placements.contains(key),
                            on_change=lambda checked, placement=key: S.placement(
                                placement, checked
                            ),
                            disabled=S.busy,
                            min_height="44px",
                            class_name="q-check-tall",
                        )
                        for key, label in PLACEMENT_LABELS.items()
                    ],
                    width="100%",
                    spacing="2",
                ),
                rx.text(
                    "Meta elige dónde mostrarlo en Facebook e Instagram.",
                    size="2",
                    color=T.TEXT_MUTED,
                ),
            ),
            spacing="3",
            width="100%",
        ),
    )


def _area(
    title: str,
    detail: str | rx.Var[str],
    area: str,
    selected: rx.Var[bool],
    disabled: rx.Var[bool] | bool = False,
) -> rx.Component:
    return choice_card(
        rx.flex(
            rx.vstack(
                rx.text(title, weight="medium"),
                rx.text(detail, size="2", color=T.TEXT_MUTED),
                spacing="1",
                align="start",
                flex="1",
            ),
            rx.cond(selected, choice_card_check()),
            align="start",
            gap="2",
            width="100%",
        ),
        selected=selected,
        on_select=S.choose_area(area),
        disabled=S.busy | disabled,
        min_height="44px",
        width="100%",
        text_align="left",
    )


def _areas() -> rx.Component:
    return rx.vstack(
        rx.text("¿Dónde están tus clientes?", weight="medium", id="audience-area-title"),
        rx.vstack(
            _area(
                "Cerca de mi negocio",
                rx.cond(
                    S.form.housing, NEAR_HOUSING, "Personas que viven o pasan cerca de tu local."
                ),
                "near",
                S.form.near,
                disabled=S.form.housing,
            ),
            _area(
                "En una ciudad o región",
                "Busca tu ciudad, estado o departamento.",
                "city",
                ~S.form.near & (S.form.location_kind != "country"),
            ),
            _area(
                "En todo un país",
                "Para vender o enviar a todo el país.",
                "country",
                ~S.form.near & (S.form.location_kind == "country"),
            ),
            role="radiogroup",
            aria_labelledby="audience-area-title",
            spacing="2",
            width="100%",
        ),
        spacing="2",
        width="100%",
    )


def _distance_chip(km: str) -> rx.Component:
    chosen = S.form.radius_km == km
    return rx.button(
        km + " km",
        on_click=S.edit("radius_km", km),
        disabled=S.busy,
        variant=rx.cond(chosen, "solid", "outline"),
        aria_pressed=rx.cond(chosen, "true", "false"),
        min_height="44px",
        min_width="64px",
        size="3",
    )


def _near_business() -> rx.Component:
    has_point = S.form.point_latitude != ""
    from_saved = S.point_origin == "saved"
    asking = ~has_point & ~S.point_loading
    return rx.vstack(
        rx.text("¿Dónde está tu negocio?", weight="medium"),
        rx.cond(
            has_point,
            rx.flex(
                rx.flex(
                    rx.icon("map-pin", size=18, color=T.tone_color("ok", 11)),
                    rx.text(rx.cond(from_saved, POINT_FROM_SAVED, POINT_CAPTURED), weight="medium"),
                    align="center",
                    gap="2",
                ),
                rx.button(
                    rx.cond(
                        from_saved,
                        "Estoy en el negocio: actualizarla",
                        "Volver a tomar la ubicación",
                    ),
                    on_click=S.locate,
                    loading=S.locating,
                    disabled=S.busy | S.point_saving,
                    variant=rx.cond(from_saved, "outline", "ghost"),
                    min_height="44px",
                    height="auto",
                    white_space="normal",
                ),
                align="center",
                justify="between",
                wrap="wrap",
                gap="2",
                width="100%",
            ),
            rx.cond(
                S.point_loading,
                rx.flex(
                    loading_spinner("sm"),
                    rx.text(POINT_LOADING, size="2", color=T.TEXT_MUTED),
                    align="center",
                    gap="2",
                    min_height="44px",
                    role="status",
                    id=LOCATE_BUTTON_ID,  # «Siguiente» while reading still scrolls here
                ),
                rx.button(
                    rx.icon("locate-fixed", size=18),
                    "Estoy en el negocio: usar mi ubicación",
                    id=LOCATE_BUTTON_ID,
                    on_click=S.locate,
                    loading=S.locating,
                    disabled=S.busy,
                    min_height="44px",
                    height="auto",
                    white_space="normal",
                    size="3",
                    width="100%",
                ),
            ),
        ),
        rx.cond(
            asking & ~from_saved,
            rx.text(
                "Tócalo cuando estés en tu local. Guardamos esa ubicación para la próxima vez. "
                "¿No estás allí ahora? Elige «En una ciudad o región» o vuelve cuando estés.",
                size="2",
                color=T.TEXT_MUTED,
            ),
        ),
        rx.cond(
            asking & (S.location_error == ""),
            rx.text(
                "Tu teléfono te va a preguntar si permites usar tu ubicación: toca «Permitir».",
                size="2",
                color=T.TEXT_MUTED,
                role="status",
            ),
        ),
        rx.cond(S.location_error != "", callout(S.location_error, "error")),
        # «Siguiente» before the location: said here, by the button (the top banner is off).
        rx.cond(S.error_by_locate, callout(S.error, "error")),
        # The reading was saved as the business location (or why not); never blocking.
        rx.box(
            rx.cond(
                has_point & (S.point_save_notice != ""),
                rx.text(S.point_save_notice, size="2", color=T.tone_color("ok", 11)),
            ),
            rx.cond(
                has_point & (S.point_save_error != ""),
                rx.text(S.point_save_error, size="2", color=T.TEXT_MUTED),
            ),
            role="status",
            aria_live="polite",
            width="100%",
        ),
        rx.cond(
            has_point,
            rx.vstack(
                rx.text("¿Hasta qué distancia?", weight="medium"),
                rx.flex(
                    *[_distance_chip(km) for km in POINT_DISTANCES],
                    gap="2",
                    wrap="wrap",
                    role="group",
                    aria_label="Distancia desde tu negocio",
                ),
                rx.el.label("Otra distancia (km)", html_for="audience-near-km"),
                rx.input(
                    id="audience-near-km",
                    value=S.form.radius_km,
                    on_change=lambda text: S.edit("radius_km", text),
                    type="number",
                    min="1",
                    max="80",
                    input_mode="numeric",
                    disabled=S.busy,
                    min_height="44px",
                    size="3",
                    width="8rem",
                ),
                rx.text(
                    S.near_distance_hint,
                    size="2",
                    aria_live="polite",
                    color=rx.cond(
                        S.near_distance_hint.startswith("Escribe"),
                        T.tone_color("error", 11),
                        T.TEXT_MUTED,
                    ),
                ),
                spacing="2",
                width="100%",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _place_search() -> rx.Component:
    """«En una ciudad o región» (both kinds in one search) / «En todo un país»."""
    country = S.form.location_kind == "country"
    return rx.vstack(
        rx.el.label(
            rx.cond(country, "¿En qué país?", "¿En qué ciudad o región?"),
            html_for="audience-place-query",
        ),
        rx.input(
            id="audience-place-query",
            value=S.place_query,
            on_change=lambda value: S.audience_edit("place_query", value),
            placeholder=rx.cond(country, "Ejemplo: Colombia", "Ejemplo: Cúcuta o Táchira"),
            disabled=S.busy,
            min_height="44px",
            width="100%",
            size="3",
        ),
        rx.button(
            "Buscar",
            on_click=S.search_places,
            disabled=S.busy | (S.place_query.length() < 2),
            variant="outline",
            min_height="44px",
        ),
        rx.foreach(S.place_results, _place),
        rx.cond(
            S.form.location_key != "",
            rx.text("Lugar elegido: " + S.form.city_name, weight="medium"),
        ),
        rx.cond(
            (S.form.location_kind == "city") & (S.form.location_key != "") & ~S.form.housing,
            fold(
                "Añadir distancia alrededor (opcional)",
                rx.vstack(
                    _number(
                        "Distancia en km (deja vacío para usar la ciudad)",
                        "radius_km",
                        S.form.radius_km,
                    ),
                    # Empty: what empty means. Out of 17-80 km: the fix. Valid: nothing.
                    rx.cond(
                        S.form.radius_km == "",
                        rx.text(CITY_RADIUS_EMPTY_HINT, size="2", color=T.TEXT_MUTED),
                    ),
                    rx.cond(
                        S.radius_out_of_range,
                        rx.text(
                            CITY_RADIUS_WRONG_HINT,
                            size="2",
                            color=T.tone_color("error", 11),
                            aria_live="polite",
                        ),
                    ),
                    spacing="4",
                    width="100%",
                    align_items="stretch",
                ),
                # Open whenever a distance exists, so a saved one outside 17-80 km shows.
                # Read at mount only, hence the key: restoring a saved audience remounts it.
                default_open=S.form.radius_km != "",
                key=S.audience_working,
            ),
        ),
        spacing="4",
        width="100%",
        align_items="stretch",
    )


def promotion_audience() -> rx.Component:
    return card(
        rx.vstack(
            _areas(),
            rx.cond(S.form.near, _near_business(), _place_search()),
            _people(),
            custom_audiences(),
            _placements(),
            rx.cond(
                S.audience_working != "",
                rx.hstack(loading_spinner(), rx.text(S.audience_working, size="2"), role="status"),
            ),
            rx.cond(S.audience_error != "", callout(S.audience_error, "error")),
            rx.cond(S.audience_notice != "", callout(S.audience_notice, "info")),
            rx.vstack(
                rx.text("Cuántas personas podrían verlo", weight="medium"),
                rx.cond(
                    S.reach_loading,
                    rx.hstack(
                        loading_spinner(), rx.text("Consultando la estimación…"), role="status"
                    ),
                    rx.text(S.audience_reach.label, aria_live="polite"),
                ),
                # m-25091388: the market class, neutral (a size is neither good nor bad).
                rx.cond(
                    ~S.reach_loading & (S.audience_reach.size_label != ""),
                    rx.vstack(
                        tone_badge(S.audience_reach.size_label, "neutral"),
                        rx.text(S.audience_reach.size_hint, size="2", color=T.TEXT_MUTED),
                        spacing="1",
                        width="100%",
                    ),
                ),
                rx.text(S.audience_reach.notice, size="2", color=T.TEXT_MUTED),
                rx.button(
                    "Volver a consultar la estimación",
                    on_click=S.refresh_reach,
                    disabled=S.busy | S.reach_loading | (S.form.location_key == ""),
                    min_height="44px",
                    variant="ghost",
                    white_space="normal",
                    height="auto",
                ),
                spacing="2",
                width="100%",
            ),
            rx.button(
                "Guardar público para después",
                on_click=S.save_audience,
                disabled=S.busy | (S.form.location_key == ""),
                variant="outline",
                min_height="44px",
            ),
            rx.button(
                "Volver al público guardado",
                on_click=S.restore_audience,
                disabled=S.busy,
                variant="ghost",
                min_height="44px",
            ),
            rx.text(
                "Se guarda como preparación en Qualify. No crea ni activa un anuncio.",
                size="2",
                color=T.TEXT_MUTED,
            ),
            spacing="4",
            width="100%",
            align_items="stretch",
        ),
        width="100%",
    )
