---
name: qualify-ui
description: The catalog of Qualify's UI components (`Qualify/ui/`) by need, and the rules to choose one, port one from the Liquid Glass kit and report it in the PR. Use before writing or reviewing any screen, component or raw Reflex layout under `Qualify/`, or when asked whether a component already exists.
---

# Qualify — UI components

Look here before writing raw Reflex. Import from `Qualify/ui` (`from .ui import …`; tokens as
`T`); a few pieces live in a submodule (`ui.clip_player`, `ui.timeline`, …).
`Qualify/test_ui_catalog_guard.py` fails if a public component is missing here or in
[references/internal.md](references/internal.md) (shell internals and one-screen pieces).

## How to choose

1. Look for the need in «Ready» (and in `references/internal.md`).
2. Use a `ready` one. Read its docstring for the arguments.
3. If a kit component in «Kit: pending to port» fits better, say so in the PR. Do not port it
   without the founder's approved batch.
4. Never invent a component that is neither in the kit nor in our screens. A new primitive needs
   an approved kit batch and a real screen, or a recipe at least two of our screens repeat (§9.1-8).

Buttons, inputs, selects, tables, dialogs and toasts are Radix directly (`rx.button`,
`rx.input`, …): the CSS skin gives them the material, so do not wrap them (§5.5–5.8). A switch or
a checkbox **with its words** is the exception: `switch_row` and `check_row` (§5.9) hold the row's
layout, tap area and accessibility. Screens that still build that row by hand are migrated in
parts.

## Rules

Details in `docs/design-system.md` (long: read only the section you need).

- **Palette and type are ours:** colour by role through `T.*`, IBM Plex; no kit colours or
  Inter (§3.1, §3.2, §10.8, §10.11).
- **Radix gives the behaviour, the kit the material** (§10.9); look changes go in the skin (§9.2).
- **Blur:** never in grids, at most 8 `backdrop-filter` surfaces per screen (§3.4).
- **Never load `liquidos.css` or `liquidos.js` whole** (§3.4, §10.9), and **never edit the kit**
  (`reference/liquid-glass/`, §9.2).
- **CI guards** (`Qualify/test_*_guard.py`): no `rx.skeleton`, `rx.spinner`, `rx.upload`,
  `rx.color`, hex, shadows or blur in pages; hand-made sizes only go down (§9.1.1).
- New screen: checklist §9.1; page layout §11; one recipe per header, back, filters, tabs,
  empty and error notice §12.

## Done criteria for a ported component

It lives in `Qualify/ui/`, has a sample on `/design`, is in this catalog, is used in at least
one flow, and looks right in light, dark and at 375 px.

## PR note

Say which components the PR used, and which kit one would have fitted better (or «ninguno»).

## Ready

| Need | Components | State |
|---|---|---|
| Page shell and title row | `app_shell`, `page_header`, `page_body`, `section` | ready |
| Way back | `back_link` | ready |
| Link that looks like a button | `button_link` | ready |
| Surface and grid of cards | `card`, `card_grid` | ready |
| Brand mark and wordmark | `qualify_mark`, `brand_mark` | ready |
| One figure with its label | `stat_card` | ready |
| One datum to check and change | `summary_row`, `change_button` | ready |
| Label/value side by side, identifiers and handles | `kv`, `mono` | ready |
| Datum to read, label above and value below («Sin datos» when empty) | `fact` | ready |
| State with a lifecycle (dot or soft badge) | `signal_pill`, `status_dot`, `tone_badge` | ready |
| Platform, category, «Pronto», AI mode badges | `platform_badge`, `tag`, `soon_badge`, `ai_mode_tag` | ready |
| Sentiment, with its «no fiable» notice | `sentiment_badge`, `tone_notice` | ready |
| Values the owner curates (hashtags, words, files) | `removable_pill`, `pill_editor` | ready |
| Text cut with «Ver más» | `expandable_text` | ready |
| List that is a table on a computer and one card per row on a phone | `table_or_cards`, `card_line` | ready |
| Copy a text the owner takes elsewhere, with its notice | `copy_button` | ready |
| «?» with a short explanation of a figure | `help_popover` | ready |
| Persistent notice (its tone may come from the state), load error with retry, demo band | `callout`, `retry_callout`, `demo_notice` | ready |
| Read the screen again | `refresh_button` | ready |
| Nothing to show yet | `empty_state` | ready |
| Content loading | `skeleton_card`, `skeleton_rows`, `skeleton_grid` | ready |
| Work in progress (ring; blocking wait with bar) | `loading_spinner`, `progress_panel`, `progress_step_row` | ready |
| How far along a total is, while the screen stays usable | `progress_total` | ready |
| Field with label, help and error | `form_field`, `field_error` | ready |
| Small whole quantity with a clear limit (− N +) | `quantity_stepper` | ready |
| Value on a scale (range slider) | `slider` | ready |
| Optional fields or section folded | `more_options`, `fold` | ready |
| Upload or drop files | `dropzone` | ready |
| Choose a card (selected, check, order number) | `choice_card`, `choice_card_check`, `choice_card_number` | ready |
| Content of a choice card: title, detail, check | `choice_card_body` | ready |
| Radio choice cards: one tab stop, arrows move and choose. Never where choosing saves, pays, sends, navigates or overwrites text | `choice_group` | ready |
| On/off setting as a row (text left, switch right, help or reason why it is off) | `switch_row` | ready |
| Checkbox with its words (44 px, whole row) | `check_row` | ready |
| Pick a product | `product_tile` | ready |
| Picture or video in a frame or tile | `media_thumb`, `media_tile` | ready |
| Filters of a list | `filter_row`, `choice_chip`, `filter_select`, `filters_button`, `clear_filters_button` | ready |
| Sister lists of one screen | `tab_strip` | ready |
| Seldom-used actions («⋯») | `more_menu`, `menu_item` | ready |
| «+» that opens options that start a flow | `orbit_menu`, `OrbitItem` | ready |
| Reorder by drag and keyboard | `DragCard`, `SortHandle`, `sort_handle` | ready |
| Confirm, or leave without saving | `confirm_dialog`, `unsaved_dialog` | ready |
| Side panel for a long task | `drawer` | ready |
| Chat message | `chat_bubble` | ready |
| «Qualify te sugiere» (AI suggestions) | `assistant_panel`, `assistant_toggle`, `suggestion_card` | ready |
| Steps of a flow, as a list | `stepper` | ready |
| Step-by-step wizard (full page) | `step_frame`, `step_head`, `step_foot` | ready |
| Wizard pieces: counter in a drawer, «Atrás», reason the button is off | `step_progress`, `step_back_button`, `reason_region` | ready |
| Keep the wizard's address and focus in step | `step_sync`, `go_to_step`, `settle_step` | ready |
| Foot of a screen that asks one decision | `decision_foot` | ready |
| Light/dark switch (already in `page_header` and `step_head`) | `theme_toggle` | ready |

## Kit: pending to port

Each one waits for a batch the founder approves. State of every kit component, with our
equivalent or the reason it was discarded: [references/kit.md](references/kit.md).

| Need | Kit component | State → screen that would use it |
|---|---|---|
| Card that leans to the pointer | `lq-tilt` | pending, low value → `brand_style_choice_page.py` |
| Radio | `lq-radio` | pending (skin; only the fill colour is ours) → `content_generator.py` |
| Listen to an audio | audio controls | pending → `whatsapp_tab_chats.py`, `conversations_page.py`, `voice_lab.py` |

## Kit: discarded

No screen of ours needs these, so they are not ported; the reason for each is in
[references/kit.md](references/kit.md): dial, press ripple, appear on scroll, card that turns
over, right-click menu, button with a second action, one-time code, accent colour picker,
code display, line and area chart, donut, rating, follow, profile, friends, activity feed, pricing
table, clock, counter, countdown, weather, typed text, etched type and icons, quote card, dynamic
island, call state, keyboard, QR-style marker, moving background, marketing site, Glass Lab,
effects playground, trading, drone, gaming, smart home, calculator, file vault, creative studio,
video intro.
