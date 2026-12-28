"""/catalog — «Galería», the brand's products and media (plan-mvp-plantillas-remotion.md §2.1 #1).

The screen where the founder puts the real products of a brand with their real photos
and short clips — the one input the template engine cannot invent. Three blocks on one
page, design-system §9.1 (`app_shell(page_header, page_body)`):

1. **Agregar producto** — a drawer in three steps (m-24842974): the photo first (the
   phone's camera or gallery), then the name and an optional price (category and
   description behind «Más detalles»), then «Listo» with the two next moves. Opens from
   the header's one solid action; on a phone the drawer is the whole screen.
2. **The editor** of the selected product — a drawer too (m-24842976): the whole
   screen on a phone, with its own address (`/catalog?producto=<id>`, N5) so the phone's
   «atrás» closes it and leaves the list where it was. Its fields, and its media: an
   upload zone that takes photos AND short videos (both normalized at upload by the
   service), the tiles with a «Principal» badge and the words «Principal» and «Quitar»
   (m-24842977: 44 px, «Quitar» asks «¿Quitar esta foto?» first). Leaving
   with unsaved changes asks «¿Salir sin guardar?» first.
3. **The grid** of products as cards: primary photo, name, category, counts — each card
   a real button that says «Editar» in words (never only on hover).

Media keys render through `rx.get_upload_url`, like every upload the generator makes:
the catalog writes to the same store (`catalog_provider`).
"""

from __future__ import annotations

import reflex as rx
from qualify_api.catalog.service import MAX_VIDEO_BYTES

from .catalog_choose_page import can_choose, choose_button, choose_view
from .catalog_choose_state import CatalogChooseState
from .catalog_choose_vm import CHOOSE_BUTTON
from .catalog_cut_state import CatalogCutState
from .catalog_cutout_page import (
    card_cutout_badge,
    cutout_drawer,
    cutout_suggestion,
    done_step_cutout,
    remove_label,
    tile_cutout,
)
from .catalog_cutout_state import CatalogCutoutState
from .catalog_gallery_page import (
    gallery_dialogs,
    gallery_section,
    picked_files,
    style_images_group,
)
from .catalog_gallery_state import CatalogGalleryState
from .catalog_gallery_vm import GALLERY_TITLE
from .catalog_group_page import group_drawer
from .catalog_group_state import CatalogGroupState
from .catalog_group_vm import GROUP_BUTTON, ONLY_OTROS_BUTTON, ONLY_OTROS_TEXT
from .catalog_order_state import CatalogOrderState
from .catalog_order_vm import (
    BACK_TO_GALLERY,
    BACK_TO_WHATSAPP,
    CATEGORIES_FIRST_HELP,
    FIRST_PAGE_CUT,
    FIRST_PAGE_CUT_CATEGORIES,
    MOVE_DOWN,
    MOVE_FIRST,
    MOVE_LAST,
    MOVE_TO,
    MOVE_UP,
    ORDER_BUTTON,
    ORDER_DONE,
    ORDER_EMPTY,
    ORDER_HELP,
    ORDER_ONLY_ONE,
    ORDER_TITLE,
    TAB_CATEGORIES,
    TAB_CATEGORIES_VALUE,
    TAB_PRODUCTS,
    TAB_PRODUCTS_VALUE,
    OrderCategoryVM,
    OrderProductVM,
)
from .catalog_state import MEDIA_UPLOAD_ID, NEW_MEDIA_UPLOAD_ID, CatalogState
from .catalog_vm import (
    ADD_PRODUCT_LABEL,
    GALLERY_SECTION_ID,
    GO_TO_MEDIA,
    GO_TO_WHATSAPP,
    LEAVE_DISCARD,
    LEAVE_SAVE,
    LEAVE_STAY,
    LEAVE_TITLE,
    MAIN_CURRENCIES,
    MAKE_PRIMARY,
    MEDIA_ACCEPT,
    MISSING_PHOTO,
    MORE_OPTIONS,
    NEEDS_PHOTO_REASON,
    NEW_PRODUCT_STEP_ICONS,
    NEW_PRODUCT_STEPS,
    NO_CURRENCY,
    OTHER_CURRENCIES,
    OTHER_CURRENCY_GROUP,
    PRODUCTS_ID,
    REMOVE_CONFIRM,
    REMOVE_MEDIA,
    REMOVE_STAY,
    RETIRED_FILTER_ID,
    RETURN_HINT,
    RETURN_LABEL,
    RETURN_WITHOUT_LABEL,
    SAVING_PHOTOS_REASON,
    STEP_DONE,
    STEP_NAME,
    STEP_PHOTO,
    WHATSAPP_BLOCK_ID,
    WHATSAPP_REGION_LABEL,
    ProductMediaVM,
    ProductVM,
    can_create_with_product,
)
from .catalog_whatsapp_page import (
    attention_block,
    bulk_block,
    bulk_shown,
    card_badge,
    card_label,
    confirm_dialog,
    delete_note,
    editor_block,
    lost_access_block,
    problems_filter,
    problems_shown,
)
from .catalog_whatsapp_state import CatalogWhatsAppState
from .media_in_use import discard_dialog, in_use_panel
from .pinterest_ui import pinterest_section
from .ui import (
    DragCard,
    NavState,
    app_shell,
    asset_script,
    assistant_panel,
    assistant_toggle,
    button_link,
    callout,
    card,
    card_grid,
    drawer,
    dropzone,
    empty_state,
    form_field,
    media_thumb,
    menu_item,
    more_menu,
    more_options,
    page_body,
    page_header,
    progress_panel,
    section,
    skeleton_card,
    skeleton_rows,
    sort_handle,
    stepper,
    suggestion_card,
    tag,
    tone_badge,
    unsaved_dialog,
)
from .ui import tokens as T
from .ui.flow_history import flow_sync
from .ui.route_history import route_history
from .ui.steps import step_progress


def _currency_select(currency: rx.Var[str], on_currency: object) -> rx.Component:
    """m-24842974: the currency reads by its name («Pesos colombianos (COP)»), starts on
    the business's own, and the four of our markets come first; the rest sit under
    «Otra moneda». «Sin moneda» stays a real choice (the price prints bare)."""
    return rx.select.root(
        rx.select.trigger(aria_label="Moneda", min_height=T.TAP, width="100%"),
        rx.select.content(
            rx.select.group(
                *[rx.select.item(name, value=code) for code, name in MAIN_CURRENCIES],
                rx.select.item(NO_CURRENCY, value=NO_CURRENCY),
            ),
            rx.select.separator(),
            rx.select.group(
                rx.select.label(OTHER_CURRENCY_GROUP),
                *[rx.select.item(name, value=code) for code, name in OTHER_CURRENCIES],
            ),
        ),
        value=rx.cond(currency == "", NO_CURRENCY, currency),
        on_change=on_currency,
        size="3",
    )


def _price_field(
    amount: rx.Var[str],
    on_amount: object,
    currency: rx.Var[str],
    on_currency: object,
) -> rx.Component:
    """The optional price (m-24803289). It is what «Variaciones» prints on the piece,
    so the help text says both halves out loud: leaving it empty is a valid answer, and
    what is written here is what the piece shows, exactly."""
    return form_field(
        "Precio",
        rx.hstack(
            rx.input(
                value=amount,
                on_change=on_amount,
                placeholder="Ej.: 89990",
                input_mode="decimal",
                size="3",
                aria_label="Precio",
                min_height=T.TAP,
                flex="1 1 8rem",
                min_width="0",
            ),
            _currency_select(currency, on_currency),
            spacing="2",
            width="100%",
            max_width="30rem",  # a price is a short number: not a field across the page
            align="center",
            wrap="wrap",
        ),
        "Opcional. Si lo dejas vacío, la publicación no muestra precio. Si lo escribes, "
        "sale tal cual.",
    )


def _product_fields(
    *,
    name: rx.Var[str],
    on_name: object,
    category: rx.Var[str],
    on_category: object,
    description: rx.Var[str],
    on_description: object,
    price: rx.Var[str],
    on_price: object,
    currency: rx.Var[str],
    on_currency: object,
    stock: rx.Var[str],
    on_stock: object,
    stock_error: rx.Var[str],
    name_autofocus: bool = False,
) -> rx.Component:
    """The same fields for creating and for editing a product."""
    return rx.vstack(
        # name and category share a row from `md` (request 2026-10-22: the form read as
        # a plain stack of full-width fields); the description keeps the whole width
        rx.grid(
            form_field(
                "Nombre",
                rx.input(
                    value=name,
                    on_change=on_name,
                    placeholder="Ej.: Shawarma mixto",
                    width="100%",
                    auto_focus=name_autofocus,
                ),
                "Es lo único obligatorio.",
            ),
            form_field(
                "Categoría",
                rx.input(
                    value=category,
                    on_change=on_category,
                    placeholder="Ej.: shawarmas, helados, combos",
                    width="100%",
                ),
                "Agrupa productos parecidos.",
            ),
            columns=rx.breakpoints(initial="1", md="2"),
            spacing="3",
            width="100%",
        ),
        form_field(
            "Descripción",
            rx.text_area(
                value=description,
                on_change=on_description,
                placeholder="Qué lleva, para quién es, qué lo hace distinto.",
                rows="3",
                width="100%",
            ),
            "Nos ayuda a escribir el texto de la publicación. No se copia tal cual.",
        ),
        _price_field(price, on_price, currency, on_currency),
        form_field(
            "Disponibles",
            rx.input(
                id="edit-stock",
                value=stock,
                on_change=on_stock,
                placeholder="Ej.: 12",
                input_mode="numeric",
                size="3",
                min_height=T.TAP,
                width="100%",
                max_width="12rem",
            ),
            "Opcional. Anota cuántas unidades te quedan. Si no llevas la cuenta, déjalo vacío.",
            html_for="edit-stock",
            error=stock_error,
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


# -- Agregar producto --------------------------------------------------------------------


def _photo_step() -> rx.Component:
    """① La foto: one big tap target that opens the phone's camera or gallery. No
    «arrastra», no «haz clic», no formats — those only appear when a file is refused."""
    return rx.vstack(
        dropzone(
            rx.vstack(
                rx.icon("camera", size=T.ICON_LG, color=T.TEXT_MUTED),
                rx.text(
                    "Toca para tomar una foto o elegirla de tu galería",
                    size="3",
                    weight="medium",
                    text_align="center",
                ),
                rx.text(
                    "Fotos o videos cortos (hasta 15 segundos).",
                    size="2",
                    text_align="center",
                    color=T.TEXT_MUTED,
                ),
                rx.text("Fotos hasta 25 MB; videos hasta 100 MB.", size="1", color=T.TEXT_MUTED),
                align="center",
                spacing="2",
                padding_y="1.5rem",
            ),
            upload_id=NEW_MEDIA_UPLOAD_ID,
            accept=MEDIA_ACCEPT,
            multiple=True,
            max_files=12,
            max_size=MAX_VIDEO_BYTES,
            on_drop=[
                # the whole drop must fit in one request (Caddy's 520 MB) — checked first
                CatalogState.check_upload_size(picked_files(), NEW_MEDIA_UPLOAD_ID),
                CatalogState.handle_new_media(rx.upload_files(upload_id=NEW_MEDIA_UPLOAD_ID)),
            ],
            on_drop_rejected=CatalogState.new_media_rejected,
        ),
        rx.cond(
            CatalogState.new_media_error != "",
            rx.vstack(
                callout(CatalogState.new_media_error, "error"),
                rx.button("Cerrar aviso", on_click=CatalogState.dismiss_new_media_error, size="1"),
                align="start",
                width="100%",
            ),
        ),
        rx.cond(
            CatalogState.new_previews.length() > 0,
            rx.box(
                rx.foreach(CatalogState.new_previews, _new_file_tile),
                display="grid",
                grid_template_columns="repeat(auto-fill, minmax(8.5rem, 1fr))",
                gap="0.6rem",
                width="100%",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _name_step() -> rx.Component:
    """② ¿Cómo se llama?: the name (the only must) and the price; category and
    description wait behind «Más detalles». Every field keeps what was typed when the
    owner goes back to the photo (N6)."""
    return rx.vstack(
        form_field(
            "Nombre",
            rx.input(
                value=CatalogState.new_name,
                on_change=CatalogState.set_new_name,
                placeholder="Ej.: Shawarma mixto",
                size="3",
                min_height=T.TAP,
                width="100%",
                auto_focus=True,
            ),
            "Es lo único obligatorio.",
        ),
        _price_field(
            CatalogState.new_price,
            CatalogState.set_new_price,
            CatalogState.new_currency,
            CatalogState.set_new_currency,
        ),
        more_options(
            form_field(
                "Categoría",
                rx.input(
                    value=CatalogState.new_category,
                    on_change=CatalogState.set_new_category,
                    placeholder="Ej.: shawarmas, helados, combos",
                    size="3",
                    min_height=T.TAP,
                    width="100%",
                ),
                "Agrupa productos parecidos.",
            ),
            form_field(
                "Descripción",
                rx.text_area(
                    value=CatalogState.new_description,
                    on_change=CatalogState.set_new_description,
                    placeholder="Qué lleva, para quién es, qué lo hace distinto.",
                    rows="3",
                    size="3",
                    width="100%",
                ),
                "Nos ayuda a escribir el texto de la publicación. No se copia tal cual.",
            ),
            label="Más detalles",
            is_open=CatalogState.new_details_open,
            on_toggle=CatalogState.toggle_new_details,
        ),
        rx.cond(
            CatalogState.form_error != "",
            rx.text(CatalogState.form_error, size="2", color=T.tone_color("error", 11)),
        ),
        spacing="4",
        width="100%",
        align_items="start",
    )


def _done_step() -> rx.Component:
    """③ Listo: what happened, what is still missing, and the two next moves."""
    return rx.vstack(
        callout(
            "«" + CatalogState.created_name + "» ya está en tus productos.",
            "ok",
        ),
        rx.cond(
            ~CatalogState.created_has_media,
            rx.hstack(
                tone_badge(MISSING_PHOTO, "warn", icon="camera"),
                rx.text(
                    "Súbele una foto para poder usarlo en tus publicaciones.",
                    size="2",
                    color=T.TEXT_MUTED,
                ),
                spacing="2",
                align="center",
                wrap="wrap",
            ),
        ),
        rx.cond(CatalogState.uploading, _upload_progress()),
        rx.cond(
            CatalogState.created_has_media & (CatalogState.upload_error != ""),
            callout(CatalogState.upload_error, "error"),
        ),
        done_step_cutout(),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _photo_step_next(big: dict[str, str]) -> rx.Component:
    """① Foto's verb: «Siguiente» with photos, «Sin foto por ahora» without."""
    return rx.cond(
        CatalogState.new_previews.length() > 0,
        rx.button(
            "Siguiente",
            rx.icon("arrow-right", size=T.ICON_SM),
            type="button",
            on_click=CatalogState.next_new_step,
            **big,
        ),
        rx.button(
            "Sin foto por ahora",
            rx.icon("arrow-right", size=T.ICON_SM),
            variant="soft",
            color_scheme="gray",
            type="button",
            on_click=CatalogState.next_new_step,
            **big,
        ),
    )


def _new_product_footer() -> rx.Component:
    """One column of full-width buttons on a phone, the verb last (§7)."""
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    return rx.box(
        rx.match(
            CatalogState.new_step,
            (
                STEP_PHOTO,
                rx.fragment(
                    # Coming from a publication (m-24842973, N4): the soft way back,
                    # naming its destination, before the verb (§7).
                    rx.cond(
                        CatalogState.returning,
                        button_link(
                            rx.icon("arrow-left", size=T.ICON_SM),
                            RETURN_WITHOUT_LABEL,
                            variant="soft",
                            color_scheme="gray",
                            **big,
                            href=CatalogState.return_to,
                        ),
                    ),
                    _photo_step_next(big),
                ),
            ),
            (
                STEP_NAME,
                rx.fragment(
                    rx.button(
                        rx.icon("arrow-left", size=T.ICON_SM),
                        "Atrás",
                        variant="soft",
                        color_scheme="gray",
                        type="button",
                        on_click=CatalogState.back_new_step,
                        **big,
                    ),
                    rx.button(
                        rx.icon("check", size=T.ICON_SM),
                        "Guardar producto",
                        type="button",
                        on_click=CatalogState.submit_new_product,
                        loading=CatalogState.saving,
                        disabled=CatalogState.new_name.strip() == "",
                        **big,
                    ),
                ),
            ),
            (
                STEP_DONE,
                rx.fragment(
                    rx.button(
                        rx.icon("plus", size=T.ICON_SM),
                        "Agregar otro producto",
                        variant="soft",
                        type="button",
                        on_click=CatalogState.add_another_product,
                        **big,
                    ),
                    # Live only once the photos are in; while they upload it says so;
                    # with no photo (or a failed upload) it leads straight to adding one.
                    rx.cond(
                        CatalogState.created_ready,
                        button_link(
                            rx.icon(
                                rx.cond(CatalogState.returning, "arrow-left", "sparkles"),
                                size=T.ICON_SM,
                            ),
                            # m-24842973 (N4): back to the publication the owner left,
                            # with this product chosen and their step as they left it
                            rx.cond(CatalogState.returning, RETURN_LABEL, "Crear publicación"),
                            **big,
                            href=CatalogState.created_href,
                        ),
                        rx.cond(
                            CatalogState.created_preparing,
                            rx.button(
                                rx.icon("hourglass", size=T.ICON_SM),
                                "Preparando tu foto…",
                                type="button",
                                disabled=True,
                                **big,
                            ),
                            rx.button(
                                rx.icon("camera", size=T.ICON_SM),
                                "Subirle una foto",
                                type="button",
                                on_click=CatalogState.upload_photo_for_created,
                                **big,
                            ),
                        ),
                    ),
                ),
            ),
        ),
        display="grid",
        grid_template_columns=rx.breakpoints(initial="minmax(0, 1fr)", sm="repeat(2, 1fr)"),
        gap="0.75rem",
        width="100%",
    )


def _new_product_drawer() -> rx.Component:
    """«Agregar producto» in three steps (m-24842974), in the system's drawer: the whole
    screen on a phone, a panel on the right on a computer. The stepper only shows where
    the owner is; «Atrás» and «Siguiente» are the targets (≥ 44 px, N12)."""
    return drawer(
        rx.vstack(
            flow_sync("producto", CatalogState.new_step + 1, ready=CatalogState.flow_ready),
            rx.box(
                stepper(
                    list(NEW_PRODUCT_STEPS),
                    current=CatalogState.new_step,
                    completed=CatalogState.new_steps_done,
                    icons=list(NEW_PRODUCT_STEP_ICONS),
                ),
                class_name="q-stepper-wrap",
                # On a phone «Paso N de 3» and the heading say where the owner is: the
                # bar would push the tap area below the fold.
                display=rx.breakpoints(initial="none", sm="block"),
            ),
            # m-24842973 (N4): saving takes the owner back to the publication they left
            rx.cond(
                CatalogState.returning & (CatalogState.new_step != STEP_DONE),
                callout(RETURN_HINT, "info", icon="arrow-left"),
            ),
            rx.match(
                CatalogState.new_step,
                (STEP_PHOTO, _photo_step()),
                (STEP_NAME, _name_step()),
                (STEP_DONE, _done_step()),
                _photo_step(),
            ),
            spacing="4",
            width="100%",
        ),
        open=CatalogState.form_open,
        on_open_change=CatalogState.set_form_open,
        title="Agregar producto",
        step=rx.vstack(
            step_progress(CatalogState.new_step + 1, len(NEW_PRODUCT_STEPS)),
            rx.text(CatalogState.new_step_title, size="2", weight="medium"),
            spacing="1",
            width="100%",
        ),
        description="La foto, el nombre y listo. Lo demás lo puedes completar después.",
        footer=_new_product_footer(),
        width="34rem",
        icon="package-plus",
    )


def _new_file_tile(row: rx.Var[dict[str, str]], index: rx.Var[int]) -> rx.Component:
    """One file waiting in the form, as the editor will show it (request 2026-10-22: the
    picture, not its name): the thumbnail — or the kit's frame with a clip / file glyph —
    and under it «Quitar», which takes it out before anything is uploaded. The phone's
    file name is never shown (it means nothing to the owner); it stays for screen readers."""
    return rx.box(
        media_thumb(
            rx.get_upload_url(row["key"]),
            has=row["kind"] == "image",
            size=None,
            width="100%",
            height="6.5rem",
            alt=row["name"],
            icon=rx.cond(row["kind"] == "video", "film", "file-image"),
        ),
        rx.hstack(
            rx.spacer(),
            rx.button(
                rx.icon("x", size=T.ICON_SM),
                rx.text("Quitar", size="1"),
                variant="ghost",
                color_scheme="gray",
                size="3",
                type="button",
                min_width=T.TAP,
                min_height=T.TAP,
                on_click=CatalogState.remove_new_file(index),
                aria_label="Quitar " + row["name"],
            ),
            class_name="q-catalog-tile-foot",
            align="center",
            spacing="1",
            width="100%",
        ),
        class_name="q-catalog-tile",
        key=row["key"] + row["name"],
        width="100%",
    )


# -- the editor -----------------------------------------------------------------------------


#: The ranking's pointer script (`ui.asset_script`), run when the editor mounts; it
#: guards against running twice, so the head copy in Qualify.py never stacks listeners.
_RANK_DRAG_JS = asset_script("rank-drag.js")
_ORDER_HINT = (
    "Mantén pulsada la imagen de una foto y arrástrala para cambiar el orden: "
    "la primera es la principal."
)


def _media_tile(item: rx.Var[ProductMediaVM]) -> rx.Component:
    """One picture or clip: the image fills the tile, «Principal» sits in its corner,
    and under it the format and the two actions in words, «Principal» and «Quitar»
    (m-24842977); «Quitar» asks first."""
    src = rx.get_upload_url(item.key)
    return DragCard.create(
        rx.box(
            rx.cond(
                item.media_type == "video",
                rx.box(
                    rx.video(src=src, controls=True, muted=True, width="100%", height="100%"),
                    class_name="q-catalog-video",
                ),
                media_thumb(
                    src,
                    size=None,
                    width="100%",
                    height="var(--q-catalog-thumb-h, 8rem)",
                    alt=item.filename,
                ),
            ),
            rx.cond(
                item.is_primary,
                rx.box(
                    tone_badge("Principal", "accent", icon="star"),
                    position="absolute",
                    top="0.45rem",
                    left="0.45rem",
                ),
            ),
            position="relative",
            width="100%",
        ),
        # Under the picture, on a solid surface (request 2026-10-22: over a dark photo the
        # words vanished): the format, then the two actions as words, each its own
        # full-width row of 44 px with a gap between them, so a thumb on a phone never
        # hits «Quitar» when it meant «Principal» (m-24842977).
        rx.vstack(
            rx.text(
                rx.cond(item.media_type == "video", "Video", "Foto"),
                rx.cond(item.meta_label != "", rx.text.span(" · ", item.meta_label), ""),
                size="1",
                color=T.TEXT_MUTED,
                class_name="q-nums",
            ),
            rx.cond(item.media_type == "image", tile_cutout(item.media_id)),
            rx.cond(
                (item.media_type == "image") & ~item.is_primary,
                rx.button(
                    rx.icon("star", size=T.ICON_SM),
                    MAKE_PRIMARY,
                    variant="soft",
                    size="2",
                    type="button",
                    min_height=T.TAP,
                    width="100%",
                    # «Hacer principal» may wrap to two lines on a narrow tile at 360 px.
                    white_space="normal",
                    line_height="1.2",
                    on_click=CatalogState.make_primary(item.media_id),
                    disabled=CatalogState.media_busy,
                    aria_label="Hacer principal " + item.filename,
                ),
            ),
            rx.button(
                rx.icon("trash-2", size=T.ICON_SM),
                remove_label(item.media_type, REMOVE_MEDIA),
                variant="soft",
                size="2",
                type="button",
                min_height=T.TAP,
                width="100%",
                on_click=CatalogState.ask_remove_media(item.media_id),
                disabled=CatalogState.media_busy,
                aria_label=remove_label(item.media_type, REMOVE_MEDIA) + " " + item.filename,
                **T.tone_scheme("error"),
            ),
            class_name="q-catalog-tile-foot",
            spacing="2",
            width="100%",
            align_items="stretch",
        ),
        # `.q-rank-card` is what the drag script moves; `.q-catalog-tile` its look here
        class_name="q-rank-card q-catalog-tile",
        custom_attrs={
            "data-rank-group": "catalog-media",
            "data-rank-key": item.media_id,
            "role": "listitem",
            "aria-label": item.filename,
        },
        on_drag_start=CatalogState.media_pick(item.media_id),
        on_drop=CatalogState.media_drop(item.media_id),
        key=item.media_id,
        width="100%",
    )


def _upload_zone() -> rx.Component:
    return dropzone(
        rx.vstack(
            rx.icon("image-up", size=T.ICON_MD, color=T.TEXT_FAINT),
            rx.text(
                "Toca para tomar una foto o elegirla de tu galería",
                size="1",
                text_align="center",
                color=T.TEXT_MUTED,
            ),
            rx.text(
                "Fotos o videos cortos (hasta 15 segundos).",
                size="1",
                text_align="center",
                color=T.TEXT_MUTED,
            ),
            rx.text("Fotos hasta 25 MB; videos hasta 100 MB.", size="1", color=T.TEXT_MUTED),
            align="center",
            spacing="1",
        ),
        upload_id=MEDIA_UPLOAD_ID,
        accept=MEDIA_ACCEPT,
        multiple=True,
        max_files=12,
        max_size=MAX_VIDEO_BYTES,
        on_drop=[
            CatalogState.check_upload_size(picked_files(), MEDIA_UPLOAD_ID),
            CatalogState.handle_media_upload(rx.upload_files(upload_id=MEDIA_UPLOAD_ID)),
        ],
        on_drop_rejected=CatalogState.media_rejected,
        variant="compact",
    )


def _upload_progress() -> rx.Component:
    """The running ingest: in the editor's media block while a product is open, and at
    page level when the files dropped in the «Agregar producto» form follow a product
    whose editor is not open."""
    return rx.vstack(
        progress_panel(
            CatalogState.upload_label,
            "Acomodando cada foto para que se vea bien. Puedes seguir usando la pantalla.",
            value=CatalogState.upload_progress,
        ),
        rx.text(
            CatalogState.upload_current,
            size="1",
            color=T.TEXT_MUTED,
            text_align="center",
            class_name="q-mono",
        ),
        spacing="1",
        width="100%",
        align="center",
    )


def _media_block() -> rx.Component:
    product = CatalogState.selected
    return rx.vstack(
        rx.hstack(
            rx.icon("images", size=T.ICON_SM, color=T.TEXT_MUTED),
            rx.text("Fotos y videos", size="2", weight="medium"),
            rx.text(product.counts_label, size="1", color=T.TEXT_MUTED),
            rx.spacer(),
            rx.text("Puedes subir hasta 12", size="1", color=T.TEXT_MUTED),
            width="100%",
            align="center",
            spacing="2",
        ),
        rx.cond(CatalogState.uploading, _upload_progress(), _upload_zone()),
        rx.cond(
            CatalogState.upload_error != "",
            rx.vstack(
                rx.text(CatalogState.upload_error, size="1", color=T.tone_color("error", 11)),
                in_use_panel(
                    CatalogState.in_use_shown,
                    CatalogState.ask_discard_holder,
                    label=CatalogState.discard_label_text,
                ),
                rx.button("Cerrar aviso", on_click=CatalogState.dismiss_upload_error, size="1"),
                align="start",
            ),
        ),
        discard_dialog(
            CatalogState.discard_open,
            CatalogState.discard_text,
            CatalogState.set_discard_open,
            CatalogState.confirm_discard_holder,
            label=CatalogState.discard_label_text,
        ),
        rx.cond(
            product.media.length() > 0,
            # as many small tiles as fit: each one a thumbnail, never a quarter of the
            # screen (request 2026-10-22)
            rx.vstack(
                rx.box(
                    rx.foreach(product.media, _media_tile),
                    display="grid",
                    grid_template_columns="repeat(auto-fill, minmax(8.5rem, 1fr))",
                    gap="0.6rem",
                    width="100%",
                    role="list",
                ),
                rx.text(_ORDER_HINT, size="1", color=T.TEXT_MUTED),
                rx.box(display="none", on_mount=rx.call_script(_RANK_DRAG_JS)),
                spacing="2",
                width="100%",
                align_items="start",
            ),
            rx.text(
                "Todavía no tiene fotos. La primera que subas queda como principal.",
                size="1",
                color=T.TEXT_MUTED,
            ),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _create_with_product_button(product: rx.Var[ProductVM]) -> rx.Component:
    """The editor's «Crear publicación con este producto» (m-24842972): soft, in the
    editor's footer above «Guardar cambios», a real link to `/create?producto=<id>` so
    the generator opens with this product chosen. Off with its reason said under it
    («Primero súbele una foto», never hover-only, N12) while the product has no photo.
    When the owner came from a publication (`?volver=`, m-24842973) it says «Volver a tu
    publicación» and goes back there with this product chosen (N4)."""
    label = rx.cond(CatalogState.returning, RETURN_LABEL, "Crear publicación con este producto")
    icon = rx.icon(rx.cond(CatalogState.returning, "arrow-left", "sparkles"), size=T.ICON_SM)
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    return rx.vstack(
        rx.cond(
            can_create_with_product(product.photo_count),
            button_link(
                icon,
                label,
                variant="soft",
                **big,
                href=CatalogState.selected_create_href,
            ),
            rx.button(
                icon,
                label,
                variant="soft",
                type="button",
                disabled=True,
                **big,
            ),
        ),
        rx.cond(
            product.photo_count == 0,
            rx.text(
                rx.cond(CatalogState.uploading, SAVING_PHOTOS_REASON, NEEDS_PHOTO_REASON),
                size="1",
                color=T.TEXT_MUTED,
                width="100%",
                text_align="center",
            ),
        ),
        spacing="1",
        width="100%",
        grid_column="1 / -1",
    )


def _editor_body() -> rx.Component:
    """The selected product in its drawer: what it carries (price, photos), then the
    fields, then its media — one column, so it reads the same at 360 px and on a
    computer."""
    product = CatalogState.selected
    return rx.vstack(
        rx.hstack(
            media_thumb(
                rx.get_upload_url(product.primary_photo_key),
                has=product.primary_photo_key != "",
                size="3.25rem",
                alt=product.name,
                icon="package",
            ),
            rx.hstack(
                rx.cond(
                    product.price_label != "",
                    tone_badge(product.price_label, "ok", icon="tag"),
                ),
                rx.cond(
                    product.photo_count == 0,
                    tone_badge(MISSING_PHOTO, "warn", icon="camera"),
                    tone_badge(product.counts_label, "neutral"),
                ),
                spacing="2",
                align="center",
                wrap="wrap",
                min_width="0",
            ),
            width="100%",
            align="center",
            spacing="3",
        ),
        # m-25017357: «En WhatsApp» — only with a catalog connected
        editor_block(),
        rx.vstack(
            rx.hstack(
                rx.icon("pencil-line", size=T.ICON_SM, color=T.TEXT_MUTED),
                rx.text("Datos del producto", size="2", weight="medium"),
                spacing="2",
                align="center",
            ),
            _product_fields(
                name=CatalogState.edit_name,
                on_name=CatalogState.set_edit_name,
                category=CatalogState.edit_category,
                on_category=CatalogState.set_edit_category,
                description=CatalogState.edit_description,
                on_description=CatalogState.set_edit_description,
                price=CatalogState.edit_price,
                on_price=CatalogState.set_edit_price,
                currency=CatalogState.edit_currency,
                on_currency=CatalogState.set_edit_currency,
                stock=CatalogState.edit_stock,
                on_stock=CatalogState.set_edit_stock,
                stock_error=CatalogState.edit_stock_error,
            ),
            rx.cond(
                CatalogState.edit_error != "",
                callout(CatalogState.edit_error, "error"),
            ),
            spacing="3",
            width="100%",
            align_items="start",
            class_name="q-catalog-panel",
        ),
        rx.vstack(_media_block(), class_name="q-catalog-panel", width="100%"),
        spacing="4",
        width="100%",
        align_items="start",
        key=CatalogState.selected_id,
    )


def _editor_footer() -> rx.Component:
    """«Crear publicación con este producto» across the top (m-24842972), then
    «Dejar de ofrecer» first and the verb last (§7); one full-width column on a phone (N12)."""
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    return rx.box(
        rx.cond(
            CatalogState.editor_open,
            _create_with_product_button(CatalogState.selected),
        ),
        # m-25420210: retiring deletes nothing (a dialog first: it leaves every list)
        rx.button(
            rx.icon("eye-off", size=T.ICON_SM),
            "Dejar de ofrecer",
            variant="soft",
            type="button",
            on_click=CatalogState.ask_retire_product,
            disabled=CatalogState.edit_saving,
            color_scheme=T.tone_scale("neutral"),
            **big,
        ),
        rx.button(
            rx.icon("save", size=T.ICON_SM),
            "Guardar cambios",
            type="button",
            on_click=CatalogState.save_product,
            loading=CatalogState.edit_saving,
            **big,
        ),
        display="grid",
        grid_template_columns=rx.breakpoints(initial="minmax(0, 1fr)", sm="repeat(2, 1fr)"),
        gap="0.75rem",
        width="100%",
    )


def _editor_drawer() -> rx.Component:
    """m-24842976: the product opens in the system's drawer — the whole screen on a
    phone, a panel on the right on a computer. Its ×, Esc and the backdrop all go
    through `request_close`, which asks before dropping unsaved changes."""
    return drawer(
        rx.cond(CatalogState.editor_open, _editor_body()),
        open=CatalogState.editor_open,
        on_open_change=CatalogState.set_editor_open,
        title=CatalogState.edit_title,
        description="Los cambios se guardan al tocar «Guardar cambios». Las fotos, al subirlas.",
        footer=_editor_footer(),
        width="40rem",
        icon="package",
    )


def _leave_dialog() -> rx.Component:
    """«¿Salir sin guardar?» (DS §6.2, m-24842976): the safe answer («Volver») first
    and on Esc, «Guardar y salir» as the verb, and leaving without the changes as the
    destructive one (`ui.unsaved_dialog`)."""
    return unsaved_dialog(
        LEAVE_TITLE,
        CatalogState.leave_text,
        stay=LEAVE_STAY,
        discard=LEAVE_DISCARD,
        save=LEAVE_SAVE,
        open=CatalogState.leave_open,
        on_open_change=CatalogState.set_leave_open,
        on_discard=CatalogState.discard_and_leave,
        on_save=CatalogState.save_and_leave,
    )


def _retire_product_dialog() -> rx.Component:
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title("¿Dejar de ofrecer este producto?"),
            rx.alert_dialog.description(
                "«" + CatalogState.retire_product_name + "» ya no saldrá en tu Galería, al "
                "crear publicaciones ni en el menú que responde en tus chats de WhatsApp. "
                "Guardamos sus fotos y sus datos: puedes volver a ofrecerlo cuando quieras "
                "desde «Ya no se ofrecen», en Galería. Las publicaciones que ya hiciste con "
                "él no cambian.",
                size="2",
            ),
            rx.cond(
                CatalogState.edit_dirty,
                rx.text(
                    "Tienes cambios sin guardar en este producto: se van a perder. Para "
                    "conservarlos, toca «Volver» y guárdalos primero.",
                    size="2",
                    weight="medium",
                    margin_top="0.5rem",
                ),
            ),
            delete_note(),
            rx.box(
                rx.alert_dialog.cancel(
                    rx.button(
                        rx.icon("arrow-left", size=T.ICON_SM),
                        "Volver",
                        variant="soft",
                        color_scheme="gray",
                        type="button",
                        size="3",
                        min_height=T.TAP,
                        width="100%",
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        rx.icon("eye-off", size=T.ICON_SM),
                        "Sí, dejar de ofrecer",
                        type="button",
                        size="3",
                        min_height=T.TAP,
                        width="100%",
                        on_click=CatalogState.confirm_retire_product,
                    ),
                ),
                display="grid",
                grid_template_columns=rx.breakpoints(
                    initial="minmax(0, 1fr)", sm="repeat(2, minmax(0, 1fr))"
                ),
                gap="0.75rem",
                margin_top="1.25rem",
                width="100%",
            ),
            max_width="28rem",
        ),
        open=CatalogState.retire_product_name != "",
        on_open_change=CatalogState.set_retire_product_open,
    )


def _remove_media_dialog() -> rx.Component:
    """«¿Quitar esta foto?» (m-24842977): «Volver» first and on Esc, «Sí, quitar» as
    the destructive verb. Stacked full-width on a phone (N12)."""
    big = {"size": "3", "min_height": T.TAP, "width": "100%"}
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(CatalogState.remove_media_title_text),
            rx.alert_dialog.description(CatalogState.remove_media_text, size="2"),
            rx.box(
                rx.alert_dialog.cancel(
                    rx.button(
                        rx.icon("arrow-left", size=T.ICON_SM),
                        REMOVE_STAY,
                        variant="soft",
                        color_scheme="gray",
                        type="button",
                        **big,
                    ),
                ),
                rx.alert_dialog.action(
                    rx.button(
                        rx.icon("trash-2", size=T.ICON_SM),
                        REMOVE_CONFIRM,
                        type="button",
                        on_click=CatalogState.confirm_remove_media,
                        **T.tone_scheme("error"),
                        **big,
                    ),
                ),
                display="grid",
                grid_template_columns=rx.breakpoints(
                    initial="minmax(0, 1fr)", sm="repeat(2, minmax(0, 1fr))"
                ),
                gap="0.75rem",
                margin_top="1.25rem",
                width="100%",
            ),
            max_width="28rem",
        ),
        open=CatalogState.remove_media_open,
        on_open_change=CatalogState.set_remove_media_open,
    )


# -- the grid -------------------------------------------------------------------------------


def _thumb(product: rx.Var[ProductVM]) -> rx.Component:
    return media_thumb(
        rx.get_upload_url(product.primary_photo_key),
        has=product.primary_photo_key != "",
        size=None,
        width="100%",
        height="var(--q-catalog-thumb-h, 9.5rem)",
        alt=product.name,
        icon="image-off",
        icon_size=T.ICON_LG,
    )


def _product_card(product: rx.Var[ProductVM]) -> rx.Component:
    """m-24842976: the card is a real ``<button>`` on the system's choice-card material
    (the same `.q-choice-card` look as `ui.choice_card`, without its radio role: a tap
    here opens, it does not choose), announced as «Editar {producto}», with «Editar»
    written on it — nothing depends on hovering."""
    selected = CatalogState.selected_id == product.product_id
    return rx.el.button(
        rx.vstack(
            _thumb(product),
            rx.text(
                product.name,
                size="3",
                weight="medium",
                overflow="hidden",
                text_overflow="ellipsis",
                white_space="nowrap",
                min_width="0",
                width="100%",
            ),
            rx.hstack(
                rx.cond(product.category != "", tag(product.category)),
                # m-24803289: the price the pieces of this product will print, so the
                # operator sees at a glance which products carry one
                rx.cond(
                    product.price_label != "",
                    tone_badge(product.price_label, "ok", icon="tag"),
                ),
                # m-25017357: at most one WhatsApp badge (none for «not there yet»)
                card_badge(product),
                card_cutout_badge(product.product_id),
                rx.spacer(),
                rx.cond(
                    product.photo_count == 0,
                    tone_badge(MISSING_PHOTO, "warn", icon="camera"),
                    rx.text(
                        product.counts_label,
                        size="1",
                        color=T.TEXT_MUTED,
                        class_name="q-nums",
                        white_space="nowrap",
                    ),
                ),
                # m-24803289: the row wraps instead of pushing past the card's edge
                # when tag + price + counts are wider than the grid's column.
                wrap="wrap",
                width="100%",
                min_width="0",
                align="center",
                row_gap="0.35rem",
            ),
            rx.hstack(
                rx.icon("pencil", size=T.ICON_SM),
                rx.text("Editar", size="2", weight="medium"),
                spacing="1",
                align="center",
                color=T.tone_color("accent", 11),
                aria_hidden="true",
            ),
            spacing="2",
            width="100%",
            min_width="0",
            align_items="start",
        ),
        type="button",
        aria_label=card_label(product),
        aria_current=rx.cond(selected, "true", "false"),
        on_click=CatalogState.select_product(product.product_id),
        class_name=rx.cond(selected, "q-choice-card q-choice-card--on", "q-choice-card"),
        padding="0.75rem",
        min_width="0",
        # a stretched <button> centres its content: top-aligned so the photos of a row line up
        display="flex",
        align_items="flex-start",
        key=product.product_id,
    )


def _grid() -> rx.Component:
    # The work area is narrower with the panel open: columns by width, not by viewport.
    return card_grid(rx.foreach(CatalogState.visible_products, _product_card), min_col="12rem")


def _missing_photo_filter() -> rx.Component:
    """«Ver todos los productos» (m-24842977), only while the missing-photo filter is on:
    the way back stays in the work even with the suggestions panel closed. Turning it on
    is the «Fotos que faltan» card (`catalog_assistant`). 44 px, full width on a phone."""
    return rx.cond(
        CatalogState.missing_filter_on,
        rx.button(
            rx.icon("list", size=T.ICON_SM),
            CatalogState.missing_filter_label,
            variant="soft",
            size="2",
            type="button",
            min_height=T.TAP,
            width=rx.breakpoints(initial="100%", sm="auto"),
            on_click=CatalogState.toggle_missing_photo,
            color_scheme=T.tone_scale("neutral"),
        ),
    )


def _retired_card(product: rx.Var[ProductVM]) -> rx.Component:
    """A product no longer offered: it does not open the editor, it only comes back."""
    return card(
        rx.vstack(
            _thumb(product),
            rx.text(product.name, size="3", weight="medium", width="100%"),
            rx.hstack(
                rx.cond(product.category != "", tag(product.category)),
                rx.cond(
                    product.price_label != "",
                    tone_badge(product.price_label, "ok", icon="tag"),
                ),
                wrap="wrap",
                width="100%",
                min_width="0",
                row_gap="0.35rem",
            ),
            rx.button(
                rx.icon("eye", size=T.ICON_SM),
                "Volver a ofrecer",
                type="button",
                variant="soft",
                size="3",
                min_height=T.TAP,
                width="100%",
                margin_top="auto",
                aria_label="Volver a ofrecer " + product.name,
                loading=CatalogState.restoring_id == product.product_id,
                disabled=CatalogState.restoring_id != "",
                on_click=CatalogState.offer_again(product.product_id),
            ),
            spacing="2",
            width="100%",
            height="100%",
            min_width="0",
            align_items="start",
        ),
        padding="0.75rem",
        min_width="0",
        key=product.product_id,
    )


def _retired_filter() -> rx.Component:
    """«Ver todos los productos», the way back from «Ya no se ofrecen»; the way in is in
    «Más opciones» (m-25418627)."""
    return rx.cond(
        CatalogState.retired_on,
        rx.button(
            rx.icon("list", size=T.ICON_SM),
            CatalogState.retired_filter_label,
            id=RETIRED_FILTER_ID,
            variant="soft",
            size="2",
            type="button",
            min_height=T.TAP,
            width=rx.breakpoints(initial="100%", sm="auto"),
            on_click=CatalogState.toggle_retired,
            color_scheme=T.tone_scale("neutral"),
        ),
    )


def _media_shown() -> rx.Var[bool]:
    """«Fotos y videos de tu negocio» is drawn and read."""
    return CatalogGalleryState.loaded & CatalogGalleryState.available


def _more_options() -> rx.Component:
    """«Más opciones» of «Productos» (m-25418627): what is used seldom, so the first row
    of products stays on the phone's first screen. Never drawn empty."""
    order = ~CatalogState.retired_on & CatalogState.has_products
    retired = CatalogState.has_retired & ~CatalogState.retired_on
    return rx.cond(
        can_choose() | order | retired | _media_shown() | bulk_shown(),
        more_menu(
            rx.cond(
                can_choose(),
                menu_item(CHOOSE_BUTTON, "list-checks", on_click=CatalogChooseState.start),
            ),
            rx.cond(order, menu_item(ORDER_BUTTON, "arrow-up-down", on_click=_O.open_order)),
            rx.cond(
                retired,
                menu_item(
                    CatalogState.retired_filter_label,
                    "eye-off",
                    on_click=CatalogState.toggle_retired,
                ),
            ),
            rx.cond(
                _media_shown(),
                menu_item(
                    GO_TO_MEDIA,
                    "images",
                    on_click=rx.call_script(_scroll_to(GALLERY_SECTION_ID, focus=True)),
                ),
            ),
            rx.cond(
                bulk_shown(),
                menu_item(
                    GO_TO_WHATSAPP,
                    "message-circle",
                    on_click=rx.call_script(_scroll_to(WHATSAPP_BLOCK_ID, focus=True)),
                ),
            ),
            label=MORE_OPTIONS,
            words=True,
        ),
    )


def _products_section() -> rx.Component:
    return rx.box(
        section(
            "Productos",
            lost_access_block(),
            attention_block(),
            # only while one of them shows: an empty row would leave a gap
            rx.cond(
                CatalogState.missing_filter_on
                | (~CatalogState.retired_on & problems_shown())
                | CatalogState.retired_on,
                rx.flex(
                    _missing_photo_filter(),
                    rx.cond(~CatalogState.retired_on, problems_filter()),
                    _retired_filter(),
                    spacing="2",
                    wrap="wrap",
                    width="100%",
                ),
            ),
            rx.cond(
                CatalogState.retired_on,
                card_grid(
                    rx.foreach(CatalogState.retired_products, _retired_card), min_col="12rem"
                ),
                rx.cond(
                    CatalogState.has_products,
                    _grid(),
                    empty_state(
                        "eye-off",
                        "Ahora no estás ofreciendo ningún producto",
                        "Vuelve a ofrecer uno de los que guardamos o agrega uno nuevo.",
                        rx.button(
                            rx.icon("eye-off", size=T.ICON_SM),
                            "Ver los que ya no se ofrecen",
                            type="button",
                            variant="soft",
                            size="3",
                            min_height=T.TAP,
                            on_click=CatalogState.toggle_retired,
                        ),
                        card=True,
                    ),
                ),
            ),
            rx.cond(
                bulk_shown(),
                rx.box(
                    bulk_block(),
                    id=WHATSAPP_BLOCK_ID,
                    role="region",
                    aria_label=WHATSAPP_REGION_LABEL,
                    width="100%",
                    scroll_margin_top=_UNDER_HEADER,
                ),
            ),
            actions=[_more_options()],
            description=rx.cond(
                CatalogState.retired_on,
                "Ya no se ofrecen. Guardamos sus fotos y sus datos.",
                rx.cond(CatalogState.has_products, "Toca uno para editarlo y subirle fotos.", ""),
            ),
        ),
        id=PRODUCTS_ID,
        width="100%",
        scroll_margin_top=_UNDER_HEADER,
    )


def _empty() -> rx.Component:
    return empty_state(
        "package",
        "Aún no tienes productos",
        "Sube tu primer producto con dos o más fotos reales: con eso ya puedes crear "
        "publicaciones e historias que se ven como lo que vendes.",
        rx.button(
            rx.icon("plus", size=T.ICON_SM),
            "Agregar producto",
            variant="soft",  # the page header already shows the solid one (§12.5)
            size="3",
            min_height=T.TAP,
            on_click=CatalogState.open_form,
        ),
        card=True,
    )


def _loading() -> rx.Component:
    return card_grid(*[skeleton_card(3) for _ in range(4)], min_col="12rem", aria_busy="true")


# -- «Ordenar tu menú» (m-24955643, docs/ux-orden-de-productos.md) -------------------------
#
# Built from what the design system already has — `DragCard` + `assets/rank-drag.js` (the
# photos above, the referentes ranking) — and Radix's menu: no new component. A row is a
# `DragCard`: a long press anywhere on it (or a press on its 44 px handle) lifts it and the
# rows of its `data-rank-group` make room; only one category's products trade places. The
# «⋯» menu (Primero · Subir uno · Bajar uno · Último · Mover a la posición…) is always there
# (N12: never only dragging); the handle (`ui.sort_handle`, founder 2026-11-06) also
# takes the keyboard: Espacio lifts and drops, ↑/↓ move, Escape puts it back.

_O = CatalogOrderState


def _order_menu(
    label: rx.Var[str],
    position: rx.Var[int],
    total: rx.Var[int],
    targets: tuple[rx.Var[int], rx.Var[int], rx.Var[int]],
    positions: rx.Var[list[int]],
    place: object,
    rank_key: rx.Var[str],
) -> rx.Component:
    """«⋯»: the moves in words, for a finger, a mouse, the keyboard or a screen reader.
    `place(to)` builds the event that moves the row to 0-based `to`."""
    up_to, down_to, last_to = targets
    at_top = position == 1
    at_end = position == total
    return rx.menu.root(
        rx.menu.trigger(
            rx.icon_button(
                rx.icon("ellipsis", size=T.ICON_MD),
                variant="ghost",
                size="3",
                type="button",
                aria_label=label,
                min_width=T.TAP,
                min_height=T.TAP,
                # where the focus comes back after a move (`focus_more_script`)
                custom_attrs={"data-order-more": rank_key},
                **T.tone_scheme("neutral"),
            ),
        ),
        rx.menu.content(
            rx.menu.item(MOVE_FIRST, on_click=place(0), disabled=at_top),  # type: ignore[operator]
            rx.menu.item(MOVE_UP, on_click=place(up_to), disabled=at_top),  # type: ignore[operator]
            rx.menu.item(MOVE_DOWN, on_click=place(down_to), disabled=at_end),  # type: ignore[operator]
            rx.menu.item(MOVE_LAST, on_click=place(last_to), disabled=at_end),  # type: ignore[operator]
            rx.menu.separator(),
            rx.menu.sub(
                rx.menu.sub_trigger(MOVE_TO),
                rx.menu.sub_content(
                    rx.foreach(
                        positions,
                        lambda p: rx.menu.item(
                            p.to_string(),
                            on_click=place(p - 1),  # type: ignore[operator]
                            disabled=p == position,
                        ),
                    ),
                    # 15+ places: it scrolls instead of opening off a 375 px screen
                    max_height="min(60vh, 20rem)",
                    overflow_y="auto",
                ),
            ),
            align="end",
        ),
    )


def _order_row(
    *,
    rank_group: str | rx.Var[str],
    rank_key: rx.Var[str],
    movable: rx.Var[bool],
    place_label: rx.Var[str],
    handle: rx.Component,
    menu: rx.Component,
    body: rx.Component,
    on_pick: object,
    on_drop: object,
) -> rx.Component:
    return DragCard.create(
        rx.hstack(
            rx.cond(movable, handle, rx.box(width="0.75rem", flex_shrink="0")),
            body,
            rx.cond(movable, menu, rx.fragment()),
            align="center",
            spacing="1",
            width="100%",
            min_height=T.TAP,
        ),
        class_name="q-rank-card q-order-row",
        custom_attrs={
            "data-rank-group": rank_group,
            "data-rank-key": rank_key,
            "role": "listitem",
            "aria-label": place_label,
        },
        on_drag_start=on_pick,
        on_drop=on_drop,
        key=rank_key,
        width="100%",
    )


def _category_order_row(row: rx.Var[OrderCategoryVM]) -> rx.Component:
    return rx.fragment(
        _category_order_card(row),
        rx.cond(row.after_cut, _first_page_cut(FIRST_PAGE_CUT_CATEGORIES)),
    )


def _category_order_card(row: rx.Var[OrderCategoryVM]) -> rx.Component:
    return _order_row(
        rank_group="order-categories",
        rank_key=row.rank_key,
        movable=row.movable,
        place_label=row.place_label,
        handle=sort_handle(
            row.handle_label,
            lambda key: _O.category_handle_key(row.name, key),
            key=row.rank_key,
            lifted=_O.lifted == row.rank_key,
        ),
        menu=_order_menu(
            row.more_label,
            row.position,
            row.total,
            (row.up_to, row.down_to, row.last_to),
            row.positions,
            lambda to: _O.place_category(row.name, to),
            row.rank_key,
        ),
        body=rx.hstack(
            rx.text(row.label, size="3", weight="medium", min_width="0", truncate=True),
            rx.spacer(),
            rx.text(row.count_label, size="2", color=T.TEXT_MUTED, class_name="q-nums"),
            align="center",
            flex="1",
            min_width="0",
            padding_right="0.25rem",
        ),
        on_pick=_O.pick(row.rank_key),
        on_drop=_O.drop_category(row.name),
    )


def _first_page_cut(text: str = FIRST_PAGE_CUT) -> rx.Component:
    """Where WhatsApp's first screen ends: what the customer sees without «Ver más»."""
    return rx.hstack(
        rx.divider(size="4", border_style="dashed", flex="1"),
        rx.text(text, size="1", color=T.TEXT_MUTED, text_align="center"),
        rx.divider(size="4", border_style="dashed", flex="1"),
        align="center",
        spacing="2",
        width="100%",
        role="separator",
        padding_y="0.25rem",
    )


def _product_order_row(row: rx.Var[OrderProductVM]) -> rx.Component:
    return rx.fragment(
        _order_row(
            rank_group=row.rank_group,
            rank_key=row.product_id,
            movable=row.movable,
            place_label=row.place_label,
            handle=sort_handle(
                row.handle_label,
                lambda key: _O.product_handle_key(row.product_id, key),
                key=row.product_id,
                lifted=_O.lifted == row.product_id,
            ),
            menu=_order_menu(
                row.more_label,
                row.position,
                row.total,
                (row.up_to, row.down_to, row.last_to),
                row.positions,
                lambda to: _O.place_product(row.product_id, to),
                row.product_id,
            ),
            body=rx.hstack(
                rx.text(row.name, size="2", weight="medium", min_width="0", truncate=True),
                rx.spacer(),
                rx.text(row.price_label, size="2", color=T.TEXT_MUTED, class_name="q-nums"),
                align="center",
                flex="1",
                min_width="0",
                padding_right="0.25rem",
            ),
            on_pick=_O.pick(row.product_id),
            on_drop=_O.drop_product(row.product_id),
        ),
        rx.cond(row.after_cut, _first_page_cut()),
    )


def _product_order_group(group: rx.Var[OrderCategoryVM]) -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.text(group.label, size="2", weight="bold"),
            rx.text(group.count_label, size="1", color=T.TEXT_MUTED, class_name="q-nums"),
            align="baseline",
            spacing="2",
        ),
        rx.vstack(
            rx.foreach(group.products, _product_order_row),
            spacing="2",
            width="100%",
            role="list",
            aria_label=group.label,
        ),
        spacing="2",
        width="100%",
        align_items="start",
        key=group.rank_key,
    )


def _order_only_one() -> rx.Component:
    return rx.text(ORDER_ONLY_ONE, size="2", color=T.TEXT_MUTED)


def _category_list() -> rx.Component:
    return rx.vstack(
        rx.foreach(_O.categories, _category_order_row),
        spacing="2",
        width="100%",
        role="list",
        aria_label=TAB_CATEGORIES,
    )


def _order_lists() -> rx.Component:
    categories = rx.cond(
        # only «Otros», and the backend's notice rule (and the session's dismissal) agree
        _O.only_otros & (CatalogState.group_notice_count > 0),
        # m-24955838 (N4): never an empty list with no way out
        rx.vstack(
            rx.text(ONLY_OTROS_TEXT, size="2", color=T.TEXT_MUTED),
            rx.button(
                rx.icon("layers", size=T.ICON_SM),
                ONLY_OTROS_BUTTON,
                variant="soft",
                size="3",
                min_height=T.TAP,
                type="button",
                on_click=CatalogGroupState.open_flow,
            ),
            spacing="2",
            width="100%",
            align_items="start",
        ),
        rx.cond(_O.single_category, _order_only_one(), _category_list()),
    )
    products = rx.vstack(
        rx.cond(_O.single_product, _order_only_one()),
        rx.foreach(_O.categories, _product_order_group),
        spacing="4",
        width="100%",
    )
    return rx.vstack(
        rx.segmented_control.root(
            rx.segmented_control.item(TAB_CATEGORIES, value=TAB_CATEGORIES_VALUE),
            rx.segmented_control.item(TAB_PRODUCTS, value=TAB_PRODUCTS_VALUE),
            value=_O.tab,
            on_change=_O.set_tab,
            size="3",
            aria_label="Qué quieres ordenar",
            width=rx.breakpoints(initial="100%", sm="auto"),
        ),
        rx.cond(_O.tab == TAB_PRODUCTS_VALUE, products, categories),
        spacing="3",
        width="100%",
    )


def _order_back() -> rx.Component:
    """«‹ Tu menú de WhatsApp» when the owner came from there (N7), else
    «‹ Galería»."""
    look = {
        "variant": "ghost",
        "size": "2",
        "min_height": T.TAP,
        **T.tone_scheme("neutral"),
    }
    return rx.cond(
        _O.returning,
        button_link(
            rx.icon("chevron-left", size=T.ICON_SM),
            BACK_TO_WHATSAPP,
            **look,
            href=_O.return_to,
        ),
        rx.button(
            rx.icon("chevron-left", size=T.ICON_SM),
            BACK_TO_GALLERY,
            on_click=_O.finish_order,
            type="button",
            **look,
        ),
    )


def _order_panel() -> rx.Component:
    return card(
        rx.vstack(
            _order_back(),
            rx.heading(ORDER_TITLE, size="5", as_="h2"),
            rx.text(ORDER_HELP, size="2", color=T.TEXT_MUTED),
            rx.cond(_O.by_category, rx.text(CATEGORIES_FIRST_HELP, size="2", color=T.TEXT_MUTED)),
            rx.cond(_O.order_error != "", callout(_O.order_error, "error")),
            rx.cond(
                _O.loading_order,
                skeleton_rows(rows=5, height="2.75rem"),
                rx.cond(
                    _O.has_order_products,
                    _order_lists(),
                    empty_state(
                        "package",
                        "Aún no tienes productos",
                        ORDER_EMPTY,
                        rx.button(
                            rx.icon("plus", size=T.ICON_SM),
                            ADD_PRODUCT_LABEL,
                            variant="soft",  # the page header already shows the filled one
                            size="3",
                            min_height=T.TAP,
                            on_click=[_O.close_order, CatalogState.open_form],
                        ),
                    ),
                ),
            ),
            # what just moved, for a screen reader (the toast is not always read)
            rx.text(_O.announce, class_name="q-order-live", role="status", aria_live="polite"),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    ORDER_DONE,
                    on_click=_O.finish_order,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    type="button",
                ),
                width="100%",
            ),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding=rx.breakpoints(initial="0.75rem", sm="1rem 1.25rem"),
    )


#: «Qualify te sugiere» (m-25249767, docs/design-system.md §11.12-f).
_UNDER_HEADER = "calc(var(--q-sticky-header-height, 0px) + 1rem)"


def _scroll_to(element_id: str, *, focus: bool = False) -> str:
    """Scroll to ``element_id``. With ``focus`` it also takes the focus there, after a
    delay: a menu that closes hands the focus back to its trigger first."""
    move = (
        f"const el = document.getElementById('{element_id}'); if (!el) return;"
        " const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
        " el.scrollIntoView({behavior: calm ? 'auto' : 'smooth', block: 'start'});"
    )
    if not focus:
        return f"(() => {{ {move} }})()"
    take = "el.tabIndex = -1; el.focus({preventScroll: true});"
    return f"setTimeout(() => {{ {move} {take} }}, 350)"


_SCROLL_TO_PRODUCTS = _scroll_to(PRODUCTS_ID)
_ASSIST = {"count": CatalogState.assist_count, "idle": CatalogState.assist_idle}


def _assist_shown() -> rx.Var[bool]:
    """The panel and its toggle are drawn only where the screen has help to give: not while
    ordering or choosing, nor with an empty catalog (§11.4)."""
    return (
        (CatalogState.loading | CatalogState.has_products)
        & ~CatalogOrderState.ordering
        & ~CatalogChooseState.choosing
    )


def catalog_assistant() -> rx.Component:
    """«Qualify te sugiere» on Galería (§11.12-f): the products without a photo and the
    menu waiting to be grouped — data the screen already reads, no new call. Neither is a
    proposal of the AI, so no ✦. Idle (column starts closed) when neither is there."""
    missing = ("Fotos que faltan", rx.text(CatalogState.missing_photo_text))
    return assistant_panel(
        rx.vstack(
            cutout_suggestion(NavState.fold_assist_sheet),
            rx.cond(
                CatalogState.show_missing_filter,
                suggestion_card(
                    *missing,
                    use_label=CatalogState.missing_filter_label,
                    on_use=[
                        NavState.fold_assist_sheet,
                        CatalogState.toggle_missing_photo,
                        rx.call_script(_SCROLL_TO_PRODUCTS),
                    ],
                    ai=False,
                ),
                # all without photo, or the WhatsApp filter in charge: narrowing would mean
                # nothing, so the button only goes to the products
                rx.cond(
                    CatalogState.missing_photo_count > 0,
                    suggestion_card(
                        *missing,
                        use_label="Ir a mis productos",
                        on_use=[
                            NavState.fold_assist_sheet,
                            CatalogState.show_offered,
                            rx.call_script(_SCROLL_TO_PRODUCTS),
                        ],
                        ai=False,
                    ),
                ),
            ),
            rx.cond(
                CatalogState.group_notice_count > 0,
                suggestion_card(
                    "Agrupar tus productos",
                    rx.text(CatalogState.group_notice_text),
                    use_label=GROUP_BUTTON,
                    on_use=[NavState.fold_assist_sheet, CatalogGroupState.open_flow],
                    ai=False,
                ),
            ),
            # Nothing while the first load runs or after a failed one: «al día» would be
            # a claim the page cannot back yet.
            rx.cond(
                CatalogState.assist_idle & (CatalogState.error == ""),
                empty_state(
                    "package-check",
                    "Tu galería está al día",
                    "Aquí te avisamos cuando a un producto le falte la foto o convenga "
                    "agrupar tus productos.",
                    button_link(
                        "Crear una publicación",
                        size="2",
                        variant="soft",
                        min_height=T.TAP,
                        href="/create",
                    ),
                    compact=True,
                ),
            ),
            spacing="3",
            width="100%",
        ),
        **_ASSIST,
    )


def catalog_index() -> rx.Component:
    return app_shell(
        route_history(
            CatalogState.enter_history,
            ack=CatalogState.history_ack,
            on_leave=CatalogState.leave_flow,
        ),
        page_header(
            "Galería",
            "Tus productos y tu local en fotos y videos, listos para tus publicaciones.",
            # not while choosing for a publication: a tap there would lose the choice
            rx.cond(
                ~CatalogChooseState.choosing,
                rx.button(
                    rx.icon("plus", size=T.ICON_MD),
                    "Agregar producto",
                    size="3",
                    min_height=T.TAP,
                    on_click=CatalogState.open_form,
                ),
            ),
            rx.cond(_assist_shown(), assistant_toggle(**_ASSIST)),
            badge=rx.cond(
                CatalogState.has_products,
                tone_badge(CatalogState.product_count_label, "neutral"),
                rx.fragment(),
            ),
        ),
        page_body(
            rx.cond(CatalogState.error != "", callout(CatalogState.error, "error")),
            # No brand yet: the error names the step, this is the way to it (m-24842971).
            rx.cond(
                CatalogState.needs_brand,
                button_link(
                    rx.icon("palette", size=T.ICON_SM),
                    "Completar mi marca",
                    size="2",
                    variant="soft",
                    href="/brand",
                ),
            ),
            # The ingest of the files dropped in the form runs with no editor open:
            # its progress and its failures show here, not in a panel nobody sees.
            rx.cond(
                CatalogState.uploading & (CatalogState.selected_id == ""),
                card(_upload_progress(), padding="1rem 1.25rem"),
            ),
            rx.cond(
                (CatalogState.upload_error != "") & (CatalogState.selected_id == ""),
                callout(CatalogState.upload_error, "error"),
            ),
            # m-24842973 (N4): came from a publication and closed the form — one soft
            # way back that names its destination (N7)
            rx.cond(
                # (not while ordering: that view names its own way back)
                CatalogState.returning & ~CatalogState.form_open & ~CatalogOrderState.ordering,
                button_link(
                    rx.icon("arrow-left", size=T.ICON_SM),
                    RETURN_LABEL,
                    variant="soft",
                    color_scheme=T.tone_scale("neutral"),
                    size="3",
                    min_height=T.TAP,
                    href=CatalogState.return_to,
                ),
            ),
            _new_product_drawer(),
            _editor_drawer(),
            cutout_drawer(),
            group_drawer(),
            _leave_dialog(),
            _retire_product_dialog(),
            _remove_media_dialog(),
            confirm_dialog(),
            # `?ordenar=1` (WhatsApp step 3's «Cambiar el orden») opens the ordering;
            # the drag script is the photos' own (it guards against running twice)
            rx.box(
                display="none",
                on_mount=[
                    CatalogOrderState.arrive,
                    CatalogGroupState.arrive,
                    # CM-2: «Fotos y videos de tu negocio» reads its media and jobs
                    CatalogGalleryState.arrive,
                    # m-25017357: the products' state in the WhatsApp catalog
                    CatalogWhatsAppState.arrive,
                    rx.call_script(_RANK_DRAG_JS),
                ],
                on_unmount=[
                    CatalogGalleryState.leave,
                    CatalogWhatsAppState.leave,
                    CatalogCutState.page_left,
                    CatalogChooseState.page_left,
                    CatalogCutoutState.page_left,
                ],
            ),
            gallery_dialogs(),
            rx.cond(
                CatalogOrderState.ordering,
                _order_panel(),
                rx.cond(
                    # CM-5 (m-24955926): «Elegir para una publicación» takes the page
                    CatalogChooseState.choosing,
                    choose_view(),
                    rx.fragment(
                        # m-25418627: the products first
                        rx.cond(
                            CatalogState.loading,
                            _loading(),
                            rx.cond(
                                CatalogState.has_products | CatalogState.has_retired,
                                _products_section(),
                                # no products, so no «Más opciones» to hold «Elegir»
                                rx.fragment(_empty(), choose_button()),
                            ),
                        ),
                        # CM-2 (m-24955919): the business's own photos and videos, below
                        # the products since m-25418627
                        rx.cond(
                            ~CatalogGalleryState.loaded | CatalogGalleryState.available,
                            rx.box(
                                gallery_section(),
                                id=GALLERY_SECTION_ID,
                                role="region",
                                aria_label=GALLERY_TITLE,
                                width="100%",
                                scroll_margin_top=_UNDER_HEADER,
                            ),
                        ),
                        style_images_group(),
                        pinterest_section(),
                    ),
                ),
            ),
        ),
        assistant=rx.cond(_assist_shown(), catalog_assistant()),
    )
