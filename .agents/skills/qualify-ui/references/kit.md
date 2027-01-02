# LiquidOS Studio 3.0 — state of every kit component

Kit: `reference/liquid-glass/LiquidOS-Studio-v3.0/` (`liquidos.css`, `liquidos.js`,
`docs/FEATURE-MAP.md`, 17 demos). Reviewed 2026-12-31 by reading code. «Skin» is the Radix skin in
`assets/qualify.css`; screens are under `Qualify/`. Pending ones are in [SKILL.md](../SKILL.md).

## Ready: we already have it

| Need | Kit component | Ours |
|---|---|---|
| Button, icon action | `lq-button*`, `lq-icon-button` | `rx.button`, `rx.icon_button` + skin; `button_link` |
| Small whole quantity | quantity stepper (`data-qty`) | `quantity_stepper` |
| Text field, select, text area | `lq-field`, `lq-field-wrap`, `lq-label`, `lq-select`, `lq-textarea` | Radix + skin; `form_field` |
| On/off | `lq-switch` | `rx.switch` + skin; `switch_row` for the row with its words |
| Checkbox | `lq-check` | `rx.checkbox` + skin; `check_row` for the row with its words. The kit has no task list |
| Folded sections | accordion | `fold` + skin; several items in one group: `rx.accordion` with `.q-acc` |
| Value on a scale | `lq-range` | `slider` + skin |
| One of a few | `lq-segmented` | `rx.segmented_control` + skin |
| Tabs | tabs (`liquidos.js`), `code-tabs`, `order-tabs` | `tab_strip` |
| State, tag, tag cloud | `lq-badge*`, `lq-tag` | `signal_pill`, `tone_badge`, `tag`, `removable_pill` |
| Surface | `lq-glass*`, `lq-panel`, `sample-box` | `card`, shell islands, floating layers in the skin |
| Lens refraction | Glass Lab filter, `real-liquid-glass-os-effect.html` | `#q-refraction` (shell only) |
| Pointer light | sheen (`liquidos.js`) | `assets/glass-nav.js` |
| Dialog, glass overlay | `lq-dialog`, `study-overlay` | `rx.dialog` + skin; `confirm_dialog`, `drawer` |
| Short notice | `lq-toast*`, notifications | `rx.toast` + skin; `callout` if it must stay |
| Hint | `lq-tooltip` | `rx.tooltip` + skin |
| Dropdown, glass menu | dropdown, `liquid-menu`, `glass_menu` | `more_menu`, `menu_item` |
| Menu around a «+» | `orbit-menu` | `orbit_menu` |
| Bottom navigation, app shell | bottom nav, `app-*`, `studio-topbar` | `app_shell` |
| Way back | breadcrumb | `back_link` |
| Progress, tracker | `lq-progress`, animated progress | `progress_total`; `progress_panel` if it blocks; `rx.progress` + skin |
| Loading | `lq-spinner`, `lq-skeleton` | `loading_spinner`, `skeleton_*` |
| Table | `lq-table*` | `rx.table` + skin, inside `table_or_cards` |
| Avatar, avatar stack | `lq-avatar*` | `rx.avatar` + skin; `.q-avatar-stack` |
| Choose a card | `choice-card`, `choice-grid` | `choice_card`, `product_tile` |
| Drop files | drop zone | `dropzone` |
| Figure | `metric-card`, `demo-metric` | `stat_card` |
| Bar chart | `mini-chart`, `demo-chart` (bars) | `_bar` in `whatsapp_metrics_block.py` (one screen) |
| Chat | `chat-window`, `chat-message`, `chat-compose` | `chat_bubble`, reply box |
| Picture gallery with arrows | `gallery*` | `media_carousel.py` |
| Search and filters | `demo-search`, `demo-filter*` | `rx.input` + skin; `filter_row`, `choice_chip` |
| Calendar | `calendar-grid` | `planner_page.py` week view |
| Steps with a running summary | `quote-*` | `stepper`, `step_frame`, `summary_row` |
| Sign in | `auth-*`, secure login | `auth_pages.py` |
| Light/dark | theme controls | `theme_toggle` |
| Icons, screen-reader text | `lq-icon`, `lq-sr-only` | `rx.icon` (Lucide), `aria_label` |

## Discarded: not ported

| Need | Kit component | Why |
|---|---|---|
| Dial | `knob` | no screen; hard on touch; the slider does it |
| Press ripple | `lq-ripple` | decoration; buttons already react to a press |
| Appear on scroll | `lq-reveal` | design-system §3.3.1 «No aplica» |
| Card that turns over | `flip-card` | hides content; no screen |
| Right-click menu | `context-menu`, `context-zone` | none on touch; `more_menu` |
| Button with a second action | split button | no screen |
| One-time code | `otp-group`, passcode | we send no codes |
| Accent colour picker | accent selection | our palette is fixed; brand colours use the native picker |
| Copy, code display | `code-panel`, `code-output`, syntax highlight, Tailwind adapter | for developers; copying uses `rx.set_clipboard` |
| Line and area chart, donut | `demo-chart-line`, `demo-chart-area`, `donut` | no such chart in any screen |
| Rating, follow, profile, friends | rating stars, follow state, profile, `friends-list` | no screen |
| Activity feed | `activity-*` | no screen |
| Pricing table | pricing | no pricing screen in the app |
| Clock, counter, countdown, weather | `analog-clock`, counter, countdown, weather | decoration; our dates are text |
| Typed text, etched type and icons, quote card | animated text, etched | decoration; our typography stays |
| Dynamic island, call state | `island*` | phone-system imitation |
| Keyboard | `keyboard-mini` | the phone has its own |
| QR-style marker | QR marker | not a real code; WhatsApp shows real ones |
| Moving background | `studio-aurora`, ambient canvas, `organic-*` | decoration, battery cost |
| Marketing site | `hero-*`, `feature-card`, `docs-*`, `component-*`, `section-heading`, `studio-footer` | the kit's own site |
| Glass Lab, effects playground | `builder-*`, `token-*`, `effects-grid`, `ease_of_use` | design tool, not a client need |
| Trading, drone, gaming | `finance-*`, `order-*`, `drone-*`, `command-*`, `game*`, `telemetry-*` | no use here |
| Smart home, calculator | `home-*`, `light-*`, `scene-*`, `temp*`, `calculator*` | no use here |
| File vault, creative studio, video intro | `vault-*`, `file-*`, `studio-app` and tools, `layer-row`, `property-group`, `intro-*` | demo apps; Galería and our editors cover the real need |
