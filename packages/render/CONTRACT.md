# Render service contract (Remotion) — v1

Decision record: `docs/plan-mvp-plantillas-remotion.md` §2 (founder, 2026-10-05: Remotion
replaces Pillow; Docker from phase 1; option **B** = one long-running Node process in the
container exposing HTTP). This file is the contract both sides build against:
`packages/render/` (Node, Remotion) and `qualify_creative.render` (Python client/adapter).
Change it here first, then both sides.

Principles (copied from ElevenCreative's Templates API, see backlog §7):
typed ports · immutable template versions · several outputs per run · status per output,
run status rolled up · typed failure reasons · assets passed by reference.

The service holds **no business logic**: it receives props, renders, serves files. Python
decides everything else (which template, which texts, which photos, cost, approval).

## 1. Template manifest (`templates/<template_id>/manifest.json`)

One directory per template, one `manifest.json` per **version** is NOT used; instead the
manifest carries `version` and a published version is never edited — bump `version` and
keep the old composition working (compositions are named with the version, see §3).

```json
{
  "id": "promo_producto",
  "version": 1,
  "name": "Promo de producto",
  "niche": ["shawarma", "helado"],
  "serves_angles": ["product", "new_product", "promotion", "price", "sold_out"],
  "inputs": {
    "hook":       {"type": "string", "max": 60},
    "price_line": {"type": "string", "max": 24, "optional": true},
    "cta":        {"type": "string", "max": 40},
    "photos":     {"type": "image[]", "min": 2, "max": 4},
    "brand":      {"type": "brand_kit"}
  },
  "outputs": {
    "reel":  {"kind": "video", "width": 1080, "height": 1920, "composition": "promo-producto-v1--reel"},
    "feed":  {"kind": "still", "width": 1080, "height": 1350, "composition": "promo-producto-v1--feed"},
    "story": {"kind": "still", "width": 1080, "height": 1920, "composition": "promo-producto-v1--story"}
  },
  "duration": {"from": "script", "min_sec": 8, "max_sec": 30},
  "cost_model": {"seconds_per_video_sec": 2.0, "seconds_per_still": 4.0}
}
```

Port types: `string` (with `max`, optional `enum`), `number`, `boolean`, `image`,
`image[]` (with `min`/`max`), `video`, `brand_kit`, `product[]`. `optional` defaults to
false. Python validates a Post against the manifest **before** asking for a render; the
service re-validates and answers `422 invalid_parameters` if props do not match.

Optional `sheet` block (m-24987158, the `sticker` template): `{"cell": 512, "columns": 6,
"frames": 30, "fps": 15}` says that a still output holds every frame of a short loop as a
grid, left to right, top to bottom, on a transparent background — the way to get an
animation WITH ALPHA out of the service (its videos are H.264, which has none). Python
slices the grid and encodes the animation itself (`qualify_creative.seasonal.sticker_c`);
one still output must be exactly `columns × cell` by `ceil(frames / columns) × cell`. A
template meant only for such a caller lists an angle no post has (`"serves_angles":
["seasonal_sticker"]`) so the post recipes never pick it.

`sticker` **v2** (m-25017372, product stickers) adds the «caption» mode: an image motion
(`latido`, `rebote`, `giro`, `brillo`) WITH a `text` draws the art above a 1–2 line message on
its own die-cut, in the brand's heading face, inked `texts.captionInk` over `texts.captionBacking`
(both `#RRGGBB`, chosen by contrast in Python — `qualify_creative.seasonal.backing`). The
geometry (`src/templates/sticker/caption.ts`) keeps every motion inside the 16 px margin and
above the caption; `server/sticker-caption.test.mjs` checks it frame by frame. v1 is kept
(`manifest.v1.json`, `sticker-v1--sheet`) and still ignores the text of an image motion.

Optional `render` block (m-25016848, the `seasonal_video` template): `{"concurrency": 1}`
caps the Chromium tabs of that template's renders (Remotion's `concurrency`), never above
the service's own `REMOTION_CONCURRENCY` — a 720p video on the 1536 MB container renders on
one tab. A video composition may also take its **size** from the props through
`calculateMetadata` (seasonal_video: 720 px wide, `texts.height` 720–1280 tall); the
manifest's `width`/`height` are then the largest frame, and the job reports the size it
actually rendered.

`layer_still` **v1** (m-25017285, ADR 49 §2, catalog `docs/catalogo-disenos-imagen-carrusel.md`)
renders ONE still per job from a `LayerSpec`: ports `feed` (4:5), `square` (1:1), `story`
(9:16), each output carrying its catalog `format`. One port type exists only for it:
`layer_spec` (`props.layer`), the `LayerSpec` v1 of m-25017283 as its pydantic model dumps
it — `format` (must equal the port's), `photo {subject_box, logo_in_photo,
base_has_invented_text}`, `price_ref {product_id}`, `highlight_content {kind, icon_id, word}`,
`info_blocks [{kind, label, value}]` (fixed labels), `photo_strip`, and the carousel place
`carousel {role, index, count}` with a **0-based** `index` below `count` (2–10), the role
following the index (0 = `cover`, last = `closing`), no carousel in 9:16. The counter
`index+1/count` and the logo on the first and last slide come from it. `layer_id` (optional)
is echoed in the report. The manifest's `layer_catalog` block is what the render enforces
(safe zones, font sizes, slot limits per layout and format, info kinds, icon set); the layer
stage keeps its own `qualify_creative/layer_spec/catalog_v1.json` — a test comparing the two
lands with whichever branch merges second. `src/templates/layer_still/spec.mjs` checks a
layer against `layer_catalog` — the server answers `422 invalid_parameters` per requested
port (unknown `layout_id`, unknown field, slot over its character limit, a parameter the
layout does not take, a format other than the port's) and the composition re-checks. Brand
colours are drawn opaque (an `#RRGGBBAA` alpha is dropped). `texts.price_text` (the catalog
price, formatted whole by Python) and `texts.is_food` are the only texts. The checks of
catalog §1.7 (subject box, safe zones, fit at the minimum size, contrast, logo once) and the
fixed fallback chain to `band` run in the composition's `calculateMetadata` (the brand's
fonts — or the fallback after FONT_TIMEOUT, the same face the still is then drawn with —
and canvas measurement; `engine.ts`); the decision is returned on the job output as
`report` (§4.1). A layout whose text does not fit its lines or crosses the safe zone counts
as failed and the chain moves on; when every layout of the chain fails, the output fails
with `invalid_parameters` and a machine-readable `refusal` (§4.1) — never an image with
overflowing text. A carousel is N jobs (ADR 49 §2.2).

**Script title faces** (2026-11-15, catalog `layout_version` 2). A layout with a
`script_title` row (today `plate`, 24 characters) uses it instead of its `title` limit when
`props.brand.fonts.heading` is one of `layer_catalog.script_families`; the 422 check and the
composition both apply it. The caller must send the SAME resolved title face the layer stage
was given (`BrandKit.typeface`: the heading face, else the body one), or Python accepts a
script title the render refuses.

**Band 1:1 height** (2026-11-15, `layout_version` 3, `engine_revision` 3): a 1:1 `band` may take up to 43 % of the height (was 42 %), so a script `plate` that falls to `band` keeps its price line. The fallback chain never drops the price for lack of height; a price line wider than its box (the title's width) is still dropped and reported in `dropped_slots`. **Decided by the founder on 2026-11-16, not built yet:** a price that does not fit its box must make the layer be refused so Claude rewrites the text, and a piece with a price is never published without it (ADR 49 §8.1, D5); it lands with the story that wires `compose_layer` to live generation.

**Price that does not fit** (engine revision 4, founder 2026-11-16, ADR 49 §8.1 D5 — built): a price line wider than the box of a layout, even at the smallest sizes, fails that layout (`price_does_not_fit`) and the fallback chain moves on; when no layout of the chain can draw it the output fails with `invalid_parameters` and `refusal {slot: 'price', reason: 'price_does_not_fit'}`. The price is never dropped: Python asks the layer stage to rewrite the text once, and fails the piece if it still cannot be drawn.

**Engine revision** (`layer_catalog.engine_revision`, today 4). The template version pins the
props contract; the engine revision pins the pixels. It is bumped with ANY change to
`engine.ts`, `LayerStill.tsx`, `icons.tsx` or the font loading that can move a pixel, it is
echoed as `report.engine_revision`, and Python puts it in the compose job id (and therefore in
the object key, which carries the job id): a recompose after an engine change is a new job and a
new object, never «same key, different pixels». Fonts follow the same rule: a brand family the
Google Fonts catalogue knows is measured AND drawn with that face or the job fails (`timeout` /
`dependency_failed`) — it never silently falls back to Noto Sans under the same key; only an
unknown family uses the fallback, deterministically, with a `warnings` entry.

**In live generation** (m-25040499, behind `QUALIFY_IMAGE_LAYER`): Python composes each slide
that has a layer as one `layer_still` job (`qualify_api/creative/image_pipeline/compose_run.py`).
A job that ran and failed (`render_error`, `internal_error`, a completed job without a report,
a job `wait` gave up on) or any other 5xx is resubmitted under a NEW id — `attempt` N>0 is part
of the `uuid5` name, attempt 0 keeps the id it always had — at most 3 attempts per slide. A
refusal (`invalid_parameters`) is never resubmitted: the layer is rewritten once instead; any
other 4xx fails the piece at once. When the service does not answer (a transport error,
502/503/504), the piece waits in the queue up to 10 minutes from its first failure (never reset),
trying at most once every 45 s, then fails; it is never drawn by another compositor instead.
In practice a catalog price never triggers the price refusal: at the minimum title size the
price line takes about 21–26 characters in `band` 1:1 (≈0.6–0.75 em per glyph), and
`price_label` writes «$1.250.000» (10) or «Bs. 1.250.000,50» (16) — the refusal is the safety
net for an unusually wide brand face or an implausible amount.

`video_text` **v1** (EF-05, m-25026573; D1 of ADR 50) draws the owner's text over a video as
ONE transparent PNG (port `overlay`, 1080×1920, format 9:16) that Python lays over every frame
with PyAV (`qualify_creative.video.text_overlay`, called by
`qualify_api.creative.video_pipeline.compose`) — Remotion never encodes the video. Ports:
`texts.text` (string, ≤ 120, the editor's `VIDEO_TEXT_MAX`), `texts.place` (`top` · `middle` ·
`bottom`), `texts.layout_id` (`scrim` only in v1), `texts.layout_version` (must equal
layer_still's `layer_catalog.layout_version`), `brand` (fonts and palette; no logo). It is NOT a
second layer system: the composition (`src/templates/video_text/`) imports layer_still's
catalog, its fonts rule, its canvas measurer (`canvasMeasurer`), its engine (`resolveLayer`)
and its `Scrim` and `TextBlocks` components; a text that fits a 9:16 image's scrim is laid out
with the identical boxes (`server/video-text.test.mjs`). What a video adds, on a COPY of the
catalog (`manifest.video_text`): the title may take `title_lines` lines (an image title 2), the
scrim grows through `cover_steps` when the text is too tall for 45 % (the text still sits over
≥ 60 %), the place is never moved by the image's fallback chain (a fallback is a failure), and
«middle» — which the scrim has not — centres the lines on `middle_center_y` with the scrim
mirrored around them. Every line stays inside the 9:16 safe zone (y 270–1536 — Instagram's
250 px top / 300 px bottom are inside it). A text that cannot be drawn fails with
`invalid_parameters` and a `refusal` whose `slot` is `text` (`word_too_wide`,
`title_does_not_fit`, `outside_safe_zone`). The report (`outputs.overlay.report`) carries
`place`, `lines`, `size`, `cover`, `text_box`, `engine_revision` (layer_still's — the shared
engine) and `overlay_revision` (`manifest.video_text.overlay_revision`, bumped with any change
under `src/templates/video_text/` that moves a pixel); Python puts both revisions AND a digest of the manifest's `video_text` block (title lines, scrim heights, the centre of «middle») in the job id. Because the service hands back a finished job — failed or cancelled too — under its id, Python resubmits a text whose job it gets back already failed or cancelled under a derived id (`uuid5(job_id, "attempt-N")`, at most 5), so a retry renders afresh; a refusal is not retried (the same text is refused again). The attempt is recorded with the piece.
`video_text` **v2** (ED-13, m-25029108; `manifest.json`, v1 kept as `manifest.v1.json` and
still registered, drawing the same pixels) lays v1's SAME text block (same engine, sizes, breaks
and boxes) CENTRED — every line on the canvas' vertical axis, `layout.ts` `centred` (Deivid
2026-11-24, «que siempre esté centrado»; v1 stays left-aligned) — on one of four backgrounds: `texts.layout_id` ∈ `scrim` (v1's) · `band` (a
full-width strip from the text block's top − `band.pad` to its bottom + `band.pad`, in the
FIXED dark neutral `band.color` #111111 with `band.ink` #FFFFFF letters, whatever the brand —
schemas' `VIDEO_TEXT_BAND_COLOR`/`VIDEO_TEXT_BAND_INK`) · `brand_fill` (the block ± `box.pad`, corners `box.radius`, in
`palette.accent`) · `shadow` («Sin fondo»: no background, clean `shadow_ink` white letters —
no text shadow, no outline; Deivid 2026-11-23). On `brand_fill` the ink is engine.ts'
`textColorOn` (≥ 4.5:1); on `band` it is `band.ink` (18.9:1); both ratios are reported in
`contrast.text`. `texts.box_color` (optional, `#RRGGBB` in capitals; anything else is a 422)
is the colour the owner picked for `band` / `brand_fill` (ignored on `scrim` / `shadow`): the
box is that colour, same geometry, and the letters are `video_text.box_ink.light` (#FFFFFF) or
`.dark` (#111111), whichever has the higher contrast (`layout.ts` `boxInk`; the vectors in
`server/box-ink-vectors.json` pin it against the editor preview's mirror). Python sends it only
when there is one, so a text on its default keeps its job id. `texts.text_color` (optional,
`#RRGGBB` in capitals; anything else is a 422; v1 refuses it; ED-13 round 3, Deivid
2026-11-23) is the letters' colour the owner picked for `shadow` («Sin fondo»): the same
clean letters, no text shadow, no outline, in that colour instead of `shadow_ink` (ignored on
the other backgrounds, which choose their letters for contrast); Python sends it only when
there is one, so white keeps its job id. `texts.text_size` (optional, `small` / `medium` / `large`;
anything else is a 422; v1 refuses any but `medium`; ED-13 round 4, Deivid 2026-11-23) sizes
the title from what `medium` chooses for that same text (the catalog's 9:16 range, 112 → 76 px)
by `layout.ts` `SIZE_SCALE` (0.75 / 1 / 1.25, Deivid 2026-11-24 «Siempre más chica»): `small`
is always 75 % of it; `large` exactly 125 % of it (tried over every cover step first), falling no lower than `max(medium's, 95 px)` when
that does not fit; a text `medium` cannot draw gets the size's own scaled range (`sizeRange`).
The same safe zone, width and lines. The scales live in `layout.ts`, not in the manifest's
`video_text` block, so `config_digest` is unchanged; Python sends it only when it is not
`medium`, so «Mediana» is the plain text's job. Python refuses `large` past 40
characters before any job (`text_too_long_for_large`). `brand.fontFiles.heading` (optional, an `asset://` reference to the Brand
Kit's own font file) draws the letters in that file — loaded strictly: a file that does not
load fails the render instead of falling back, and the unknown-family warning is not emitted
for a role drawn from a file. Ports: `overlay` (everything, as v1), `backdrop` (only the
background) and `letters` (only the letters); one job may ask for all three («Letra por
letra»), each the same layout. The report adds `letter_boxes` (every drawn character's box in
reading order, `{x, y, w, h, line}` px; the spaces a line break eats have none) and
`backdrop_box`. Python asks v2 for EVERY text (2026-11-24: only v2 centres, so the plain
«Sombra» text has a new job id and v1's left-aligned PNG is never served for it again) and
checks `/health` lists `video_text` v2 before the job (a service still on v1 answers as a
service down, 503: deploy the render before the app).
**Moved text** (v2 only, v1 refuses it). `texts.position_x` / `texts.position_y`
(optional numbers in [0, 1], both or neither) are the CENTRE of the block of letters as
fractions of the 1080×1920 canvas. The text is laid out exactly as at its `place` (same size,
line breaks and cover) and then the whole block is moved there, held so the box of letters stays
inside the safe zone (a background box may overflow it by its pad, as before); `band` ignores
`position_x` (centred). Containers, `letter_boxes`, `text_box` and `backdrop_box` follow the
moved lines. On `scrim` there are no `scrims`: the resolved layer has `shades: [{rect, blur,
alpha}]`, a black spot (`rect` = the letters' box ± 72 px, `filter: blur(36px)`, the scrim's
`maxAlpha`; `layout.ts` `SHADE_SPREAD` / `SHADE_BLUR`), drawn with the backgrounds (`overlay`,
`backdrop`); ≥ 60 % black stays under every line. The report adds `position: {x, y}`, the one
asked for (Python checks it), while `text_box` is where it was drawn. Without a position the
layer and report are unchanged, and Python sends none, so the job id is too. Because a service
without this ignores the fields, v2 declares `"features": ["position"]` in its manifest, shown
in `/health`, and Python refuses a moved text (503) before any job when it is missing.

`brand_still` **v1** (m-25042547, ADR 52 §2.3–§2.6; ported from the spike m-25042530) draws ONE
recipe of a brand style with the owner's data, ONE still per job. Ports `feed` (4:5), `square`
(1:1), `story` (9:16); the recipe's `format` must equal the port's. It serves the angle
`brand_style` only, so no post recipe ever picks it; `layer_still` is untouched and keeps its
own engine. Props: `system` (port type `brand_visual_system`: the drawable style document,
schema `ported_v0` — a ported style, or `compile_to_v0` of a `v1` proposal with its pinned
library), `recipe` (`recipe_id`: a key of `system.recipes`) and `content` (`slot_data`: the
owner's data by slot — `product.title`, `product.price` = `{amount, symbol?, code?}` with the
catalog price formatted whole by Python, `product.price_ref` = the second price exactly as the
owner wrote it, only when the business has one, `hours.*`, `story.*`, `brand.logo`, `ticker`…).

- **422** (`invalid_parameters`, every problem in `problems`): `system` against
  `templates/brand_still/style_ported_v0.schema.json` — the file Python exports
  (`qualify_creative.brand_system.schema`; a Python test keeps the copy byte-equal) — checked by
  `server/jsonschema.mjs` (the subset of keywords pydantic emits; an unknown keyword throws);
  each face without `src` in the closed list `fonts.v1.json` (pinned copy) with a listed weight;
  a price item reads only a `price`/`price_ref` slot and nothing else reads one; the recipe
  exists and has the port's format; every media reference is `asset://<assetId>` (an
  `http(s):`, `data:`, `file:` value or a bare path is refused). As always, unknown assets are
  checked first.
- **Fonts: only from the image.** `fonts.bundle.json` maps family → weight → a woff2 per subset
  (`latin`, and `latin-ext` where the family has it) under `public/fonts/brand_still/`. The files
  come from the pinned `@fontsource/*` packages: `npm ci` copies the listed ones, and only those,
  with each family's licence (`scripts/brand-still-fonts.mjs`; `--index` rewrites the bundle
  after a change to the list or a package version). A face's own weight must be bundled; the extra
  weights it is drawn with (display 900 for the stamp's figure, body 700/800/900, label 900) take the nearest bundled one. A face that is not bundled
  fails the output with `dependency_failed` («font not bundled in the render image: Family 800»)
  before Chromium opens — never another face under the same job id. A brand's own file
  (`typography.<role>.src`, an `asset://`) is loaded strictly. The ornaments `✦ ✳ ★` of the ticker
  and the sparkle are vector shapes (`ornaments.ts`), the same on every machine. Any other
  character the chosen face does not have is drawn with a font of the image (DejaVu Sans first,
  e.g. `→`; Noto Color Emoji for an emoji) and named in the report's `warnings`.
  `BRAND_STILL_FONT_SOURCE=google` loads `@remotion/google-fonts`
  instead — local authoring only, never in production (network and not deterministic).
- **Report** (`outputs.<port>.report`): `{piece, format, price_drawn, smallest_text_scale,
  engine_revision, font_source, fonts, layout, missing_characters[], warnings[]}`. The composition prints `BRANDSTILL_EVENT
  {json}` console lines (a price drawn or dropped, a text block shrunk to fit its box, the faces
  drawn) and the job folds them (`server/brand-still.mjs`). `price_drawn` is true when at least
  one price item drew and none was dropped; a price that does not fit its box is dropped WHOLE,
  never cut. `smallest_text_scale` is the smallest factor a text block was shrunk by (1 = none).
  The service does not judge: Python's render gate
  (`qualify_creative.brand_system.render_gate`) discards a piece whose data had a price and
  `price_drawn` is false, or whose scale is below `brand_still.min_text_scale` (0.85, the
  library's). A completed output without a report is an `internal_error` for Python.
  `missing_characters` are the ones a face lacks, for the note the owner reads (`owner_notes`).
- **Drawing rules (`system.legibility`, optional): the line between a library style and a ported
  one.** `compile_to_v0` writes them from the recipe library (v2 on); a ported style leaves the
  field out and is drawn exactly as before, never measured, never judged by the limits below. The
  template looks at this field only, never at a name or at `provenance`.
  - `min_text_px`: no text smaller than this at 1080 px wide. A part of a stack (the currency
    code, the second price, the stamp's small line) keeps room for the stack's own shrink.
  - `logo_backing`: each logo of an `info_list` sits on the first colour of the palette (then
    white, then near black) that keeps contrast 2 with 85 % of its pixels; a logo with no
    transparent corner brings its own ground.
  - `contain_cutout`: a tall cut-out fits its box instead of growing over the texts.
    With it, also: a tag too long for its line takes two; a wide element tilts less, so its ends
    do not cover its neighbours; a price too wide puts the currency code (then the symbol too) on a
    row of its own, its second price below, and a circle that would draw its amount under 75 % of its size becomes
    a plain banner; a plain price uses the whole width and, under 60 %, takes the banner too; a stamp widens for a long word, up to 1.75 times; a word wider than its column shrinks.
  - `contain_logo`: the logo fits whole inside its box, whatever its proportions. Without it the
    box gives only the width. A logo 2.5 times wider than tall, or the reverse of 1:2.2, takes the
    box its recipe keeps for that shape (`wide_logo_box`, `tall_logo_box`, also on the texts that
    make room for it), and its badge is a plate instead of a circle.
  - **Spacing (with `min_text_px`).** One rule for every line of a stack, tag, title lines, price
    and note alike: the ink of two texts, accents, tildes, tails and the shape behind them
    included, keeps 12 px of air (`BrandStill.tsx` `spaceLines`, `ink.ts`), so «Ñ» or «Á» never
    loses its sign under a tag and the band of `highlight_second` never cuts a «g». Only what
    would meet moves. A stack that then passes its box gives up title size before its small texts.
  - **Ornaments (`sparkle`)**: one whose box, with its halo, touches a text or the logo is not drawn.
  - `balance_title`: a title that would shrink below 60 %, or leave one line under 40 % of the
    other, breaks into its two most even lines; `body` and `note` are balanced (`text-wrap`).
  - `flat_dark_text`: no shadow under `body` and `note` when the ink is darker than the background.
  - `outline_min_px`, `outline_min_contrast` (library v2: 120 px and 7:1): the second line of an
    `outline_second` title is an outline only from that size (the one drawn, after every shrink)
    and with that contrast against EVERY tone it can have behind (background tones, with and
    without the pattern; any photo under the veil); otherwise `second_color` fills the letters.
    So it does in a face whose letters are built with overlapping pieces, as variable fonts are,
    or run into each other, as handwritten ones do: the seams would show as lines inside. The
    template asks the drawn pixels (`fit.ts` `showsSeams`), so it also answers for a brand's own
    file.
    One threshold for the template and for the gate, set by drawing 70-150 px titles at 3:1, 4.5:1,
    7:1 and 11:1 in a narrow, a round and a wide face and reading them 375 and 165 px wide.
- **`layout`** (only with `legibility`; null when it could not be measured) is read from the page
  once every image is there and every stack settled (`src/templates/brand_still/layout.ts`), not
  from the declared boxes: `logo` and `product` boxes (a photo without `text_over` counts as the
  product), `smallest_text_px`, and per text `{item, box, px, on_logo, on_product, crossed,
  contrast, outline, cut}` = share of the logo and of the product it covers, share of the text that lies on the
  product, and its least contrast over a `text_over` photo for ANY photo (white or black behind
  the veil); `outline` = `{px, contrast}` of a line drawn only with its contour, against the worst
  tone behind it, or null; `cut` = share of its letters outside their own banner or seal (the notch
  of a pennant, the points of a star) or off the canvas: the gate refuses any. `cutout` =
  `{box, hidden}` of a cut-out product: the share of it off the canvas, out of its window or under
  the seal (`layout.hidden_cutout`). `photo.clear` = share of that photo with no text and a veil of 35 % or less. Shapes
  come from the browser's hit test on a 6 px grid (disc, arch, blob, tilt, clipped banner) and a
  cut-out counts only where it is opaque. `overlaps` = every pair of texts whose ink meets
  (`{text, over, px}`; each title line, the seal and the ticker count on their own; a band behind
  its own letters does not) and `ornaments` = the ones drawn, with what they touch: the gate
  refuses any of both. The limits live in `recipe_library.vN.json` (`layout`)
  and Python judges. `scripts/brand-still-layout.mjs` draws every layout of the library in the
  built image (CI, on PRs and manual runs, not on a push to main; `scripts/brand-still-layout.mjs URL 3/20` draws one part) and asserts them, with logos of 2:3, 1:2, 1:3 and 8:1, the longest price and
  stamp in the widest faces, prices of 6 to 16 characters and long hours in every banner shape, tall,
  wide and square cut-outs in every frame, 9:16, 4:5 and 16:9 photos in every frame, a ribbon of one phrase, and accents, tails and an outline in every face, then breaks some on purpose.
- **A cut-out product is seen whole** under `legibility.contain_cutout`: the template places it by its
  own silhouette, as large as it can be inside the window, on the canvas and clear of the seal
  (`src/templates/brand_still/window.ts`). A framed one shows the ground of the piece behind it.
  Under `legibility.whole_photo` (library v3) a photo that is NOT a cut-out is whole too: its frame
  takes the shape of the photo, inside its box and the canvas, whatever the style's (a disc or a
  blob stays behind it as a plate); without it, the photo keeps filling its window and is cut. And a `ticker` repeats its phrases until they
  cross the canvas. A style without `legibility` draws both as before.
- **What a title, a price and a lone product take** (library v3; each rule is off without its field):
  `legibility.title_lines` lets a long title take up to four lines before it shrinks and
  `min_title_px` is its floor: 44 px as drawn, 52 before its stack shrinks; the gate refuses less.
  With three lines or more only the last one is the «second» of `components.headline`.
  `clean_title_shadow` makes the shadow of a title follow its size and leaves letters as dark as
  their shadow without one. A price item's `grow_to` is the size of a short amount: the stack gives
  it back, down to `size`, until amount and texts fit with air. Where the stack would
  still overflow, a price `circle` is drawn as a `badge` before a title shrinks. `no_price_box`,
  `no_text_box` and `alone_box` replace the box of a block when the piece has no price, no `body` text or neither, so
  that the photo takes the room.
- **How large a text reads, and the last touches** (library v3 too, each off without its field).
  `legibility.min_body_px` and `min_code_px` are the least size of a description and of a currency
  code **as they read**: the px of a plain face at 1080 px wide. `fit.ts` (`readsAs`) measures how
  tall and how wide the letters of the face are, so a condensed one (Barlow Condensed reads as 0.86
  of its size) is drawn larger, by the same share as every size the recipe asks for. `layout.reading`
  reports each one (`item` `text` or `code`) and the gate refuses less. `digit_air` is the least air,
  in em, between two figures side by side: the letter spacing of a price opens as much as the face
  needs and no more. `clean_ground` leaves out the light in the middle of the ground when it reads as
  a smudge (`tone.ts`, `smudges`), and `quiet_dots` the dots behind a text. Two marks of a recipe
  block are applied on the page before measuring it (`settle.ts`): `rise` takes a stack of texts up to
  the text over it, and `fill` lets the photo grow, whole, into the height its texts left free (up to
  half as much again; not in a piece with a seal). A stack with `valign: center` under that photo goes
  down to the ribbon, or to the foot of the canvas without one, only as far as the photo grows.
- **Logo, price and frame, tidied** (library v3, each off without its field, m-25042555).
  `legibility.logo_ink` measures the logo by what it draws, without the empty margin of its file (see-through, or the
  flat ground of an opaque one on its badge, which then takes that colour): it fills its box, or 88 % of its round badge, from
  the smallest circle around it (`window.ts`, `logoInkOf`). A logo made of pixels is never drawn at more
  than twice its own size: a tiny one stays smaller, in the middle of its badge. The file itself is never changed, and
  its shape (`wide_logo_box`) is that of its ink. `clean_price` leaves out the dashes of a `ticket`,
  which lay flat under the tilted card and showed as crumbs at its corners, and keeps the amount
  of a `circle` 7 % of the diameter away from its edge: the circle grows for it, and when it cannot
  the price takes its `badge`. `clean_frame` draws no `sparkle` on the frame of a photo.
  `wide_photo_box` replaces the box of a block when the product comes in a photo 1.25 times wider than
  tall, seen whole, with a price or a text: beside its texts it left the foot of the piece empty,
  so the texts go over it and it fills down to the ribbon or the foot. When a stack does not fit over
  it (under `min_text_scale`) or a seal of long words would cover more than a corner of it, the
  piece keeps its own boxes, as with any other photo.
- **What fits** is known before drawing: a price item says `max_chars` / `max_ref_chars` and a
  stamp `max_chars` (big, small), true for every bundled face. The template ignores them;
  `qualify_creative.brand_system.content_fit.content_problems` reads them, and measures title,
  tag, opening hours, note and handle with the letters of the style's faces (`font_widths.v1.json`, written from
  the bundled files by `packages/creative/scripts/build_font_widths.py`; a brand's own font is not
  measured). With `min_title_px` it also adds up the height of the title's stack: a name that would
  need a smaller title is refused there, unpaid. It says nothing of `body` texts either (the description, which a model writes, and the
  address of an hours recipe): those only the render gate judges. `fitting_recipes` says which recipes of the library take the content and, for the
  others, how many characters they do take. **Who has to call it BEFORE paying for anything:**
  m-25042550 (Claude picks the recipe and fills it), m-25042555 (Claude proposes styles, each with
  its recipes) and m-25192166 (the layer draws with the active style). None calls it yet.
- **« · »** in any text of the content: no line begins with the dot. The space before it does not
  break, in a title, a tag or a description, and the dot stays with the word before (revision 5).
- **`engine_revision`** (`manifest.brand_still.engine_revision`, today 5) is bumped with ANY change
  under `src/templates/brand_still/`, or to `fonts.bundle.json` or its files, that can move a
  pixel; Python puts it in the job id (`qualify_creative.render.brand_still`) with the style
  version, the recipe, digests of the document and the data, the port and the attempt.
  `docker-render` (CI) draws an invented business in the built image and compares it with
  `regression/brand_still/*.png` (`scripts/brand-still-regression.mjs`: visible pixels, and the
  mean signed difference over the image and per 16×16 tile, limits in `scripts/png-compare.mjs`;
  it also checks that the report names a character the face lacks); after a change that is
  meant, run it with `--update` against the image (never a Mac: its text edges differ) and commit the images with the bump. The comparison with a real
  brand's published pieces is local only (`packages/creative/scripts/brand_still_compare.py`).

Exporting `Scrim`, `TextBlocks` and `canvasMeasurer` from `LayerStill.tsx` moved no pixel
(layer_still story renders hash-identical before and after), so layer_still's
`engine_revision` stays 3.

Order of the 422 checks (changed with m-25017285): `POST /estimate` and `/render` now check
that every `asset://` exists **before** validating the props against the manifest, because a
layer's limits depend on the requested ports. A request with both problems answers the
unknown-asset 422 first; both are `invalid_parameters`.

`cost_model` is **render time**, not money: the service runs on our own machine (cost 0
beyond the server). Python turns ETA into money only if a paid runtime (Lambda, license)
is configured.

`free_still` **v1** (`docs/plan-diseno-libre.md` §8.2, option A) draws ONE design that Claude wrote
as HTML/CSS, for ports `feed` (4:5) and `story` (9:16). Its three port types exist only for it:

- `free_html` (`props.html`, up to `free_still.max_html_chars`): the document **as Python wrote it
  again** from what it parsed, facts already in place, exactly `<!doctype html><html…><head>` + at
  most one `<style>…</style>` + `</head><body…>…</body></html>`: lower-case tags, every attribute in
  double quotes, values escaped as `html.escape` does. No `<meta>`, `<title>` or `@font-face`: the
  template adds the policy and the fonts. No CSS escapes or comments, no control characters
  other than tab and line feed, no `{{fact}}` left. A photo is `asset:NAME`, in `src`/`href` of `<img>` and
  `<image>` or in a CSS `url()`; any other link is `#id`.
- `image_map` (`props.images`): `{"NAME": "asset://<assetId>"}`, uploaded with `POST /assets` first.
- `font_families` (`props.fonts`): families of `brand_still`'s `fonts.bundle.json`, all their weights,
  normal style. Nothing is downloaded, and a brand's own font file is not supported yet.

Optional, and not a manifest port: `props.measure`, the price exactly as it is written in the
design, or `""` when it has none. The page that holds the frame (never the design) finds it and the
output's `report` says `{engine_revision, measured: {moved, prices, figures, words}}`:

- `prices`: for each time the price is written, one `[x0, y0, x1, y1]` in pixels per character
  (null: not laid out).
- `figures`: every other figure of the design, so that the caller sees one drawn against the price
  or two facts that read as one: `box`; `digit`, the width of its widest digit; `text`, which text
  node it is in, and `line`, the row of that text.
- `words`: each character of a word or a symbol that is laid out in the row of one of those figures,
  in whatever element it is: `box`; `color`, `[r, g, b, a]` as it is painted (null: not a plain
  colour); `starts`, whether it is the first of a word or a unit. Being here does not say that it is
  seen: the caller looks for that colour in the drawing. `figures` and `words` are always there,
  empty when there is nothing to say.

`props.view`, only with a price, draws the same design otherwise, so that the caller can compare:
`without`, the price invisible; `alone`, only the price, black on white, with nothing that cuts or
fades it, plus `turned`: for each price, whether it is drawn in a mirror or upside down.
`moved: true` says that the price changed place in that drawing, so it does not compare. Without
`measure`, `measured` is null.

Three barriers, each enough on its own for what it covers:

1. Python's allow-list (parse, drop, write again).
2. `server/free-still.mjs` answers `422 invalid_parameters` to anything outside that grammar:
   tags not in `free_still.tags`, `on*` and link-carrying attributes, external URLs in any spelling
   (`image-set()`, `src()`, entities), `@import`, `@font-face`, names not in `images`. The CSS of
   an attribute gets the same check as the `<style>`.
3. The frame: `sandbox="allow-same-origin"` **without** `allow-scripts`, and a policy written before
   the design that allows only the exact URLs of its photos and fonts, so the assets of another job
   are blocked too. `allow-same-origin` lets the template see from outside that every font and photo
   loaded; without `allow-scripts` it gives the design nothing. Never add `allow-scripts`.

A design may still be too heavy to draw. `render.timeout_sec` (45; never above the service's
`RENDER_TIMEOUT_SEC`) ends it as `timeout`; one that takes all the memory loses its tab and ends as
`internal_error`: `render.browser_dies_first` starts this template's Chrome with the highest
`oom_score_adj`, so the kernel never picks the service. In both the service goes on to the next job.

A photo or font that does not load fails the output (`dependency_failed`), never draws a fallback.
`free_still.engine_revision` is bumped with ANY change under `src/templates/free_still/`, or to the
bundled fonts, that can move a pixel. `server/free-still-isolation.test.mjs` proves barrier 3 and
the two heavy cases with the image's Chromium; it is skipped where there is no built bundle:
`docker exec <render container> node --test server/free-still-isolation.test.mjs`.

## 2. Props (the JSON a composition receives)

Same shape for every template; a template reads the ports it declares.

```json
{
  "meta":  {"templateId": "promo_producto", "version": 1, "port": "reel",
            "tenantId": "…", "draftId": "…", "locale": "es-VE"},
  "brand": {"name": "Polette", "palette": ["#F4C2C2", "#5A2A27", "#FFFFFF"],
            "fonts": {"heading": "Poppins", "body": "Inter"},
            "logo": "asset://a1b2…", "tone": "cálida"},
  "texts": {"hook": "El yogurt que se come con cuchara", "price_line": "$4", "cta": "Pide el tuyo"},
  "photos": ["asset://c3d4…", "asset://e5f6…"],
  "video": null,
  "products": [{"name": "Fresa", "price": "$4", "photo": "asset://…"}]
}
```

- Media is referenced as `asset://<assetId>`; the service resolves it to its own URL
  (`http://127.0.0.1:<port>/assets/<assetId>`) before handing props to Chromium.
  Compositions never see storage keys or signed R2 URLs.
- Fonts: Google Fonts by family name (loaded with `@remotion/google-fonts`); an unknown
  family falls back to the template default and is reported in the job (`warnings`).
  `brand_still` and `free_still` are the exception: bundled files only (§1).
- `texts` values are already validated against `max`; the composition may still auto-fit.

## 3. Compositions

`src/Root.tsx` registers one `<Composition>` / `<Still>` per output port, id =
`<template-id>-v<version>--<port>` with the template id's underscores turned into hyphens
(Remotion allows only `[A-Za-z0-9-]` in a composition id) — exactly the `composition`
field in the manifest, e.g. `promo-producto-v1--reel`.
Video compositions derive their duration with `calculateMetadata` from the props (number
of photos/scenes and text lengths), bounded by `duration.min_sec`/`max_sec`. Stills pick
a representative frame. Dimensions come from the manifest. **No network, no business
logic, no randomness** inside a composition: same props → same bytes.

## 4. HTTP API (default port `3200`, bind `0.0.0.0` inside the container)

All bodies JSON unless noted. Errors: `{"error": "<code>", "message": "…"}` with the HTTP
status below. `jobId` is **client-supplied** (a UUID) so a retry of `POST /render` with the
same id is idempotent and returns the existing job.

| Method & path | Body → Response | Notes |
|---|---|---|
| `GET /health` | → `200 {"ok": true, "bundleReady": bool, "version": "<pkg version>", "templates": [{"id","version","features"?}]}` | compose healthcheck; `features` only when the manifest declares it |
| `GET /templates` | → `200 {"templates": [<manifest>, …]}` | manifests as on disk |
| `GET /templates/{id}` | → `200 <manifest>` (latest) · `404 not_found` | `?version=N` for a pinned one |
| `POST /assets` | multipart `file` (or raw body + `Content-Type`) → `201 {"assetId", "url", "mimeType", "bytes"}` | stored under `ASSETS_DIR`, TTL 24 h, max 200 MB |
| `GET /assets/{assetId}` | → the file | used by Chromium during render only; `Access-Control-Allow-Origin` echoed for loopback origins only (`http://localhost|127.0.0.1|[::1][:port]`, the bundle's page) so `FontFace` can load an uploaded brand font (m-24993425) |
| `POST /estimate` | `{"templateId","version","props"}` → `200 {"outputs": {"<port>": {"kind","etaSec","durationSec"?}}, "totalEtaSec", "warnings": []}` · `422 invalid_parameters` | no render |
| `POST /render` | `{"jobId","templateId","version","props","outputs"?: ["reel","feed"]}` → `202 <job>` · `200 <job>` if jobId exists · `422 invalid_parameters` · `404 not_found` (template) · `409 busy` never (queue instead) | queued, concurrency `RENDER_CONCURRENCY` (default 1) |
| `GET /jobs/{jobId}` | → `200 <job>` · `404 not_found` | poll "at a modest interval" (Python: 2 s) |
| `GET /jobs/{jobId}/outputs/{port}` | → the rendered file (`video/mp4` / `image/png`) · `409 not_ready` · `404` | Python downloads and stores in its own media store |
| `POST /jobs/{jobId}/cancel` | → `200 <job>` | cancels pending outputs; a running one is aborted |

### 4.1 Job object

```json
{
  "jobId": "…", "templateId": "promo_producto", "version": 1,
  "status": "pending|generating|completed|failed|cancelled",
  "outputs": {
    "reel":  {"kind": "video", "status": "generating", "progress": 0.42},
    "feed":  {"kind": "still", "status": "completed", "progress": 1,
              "mimeType": "image/png", "bytes": 412331, "width": 1080, "height": 1350},
    "story": {"kind": "still", "status": "pending", "progress": 0}
  },
  "durationSec": 14.0,
  "warnings": ["font 'Poppins' unavailable, used 'Inter'"],
  "createdAt": "…", "startedAt": "…", "finishedAt": null
}
```

A failed output adds `"failureReason"` and `"errorMessage"`. A `layer_still` output adds
`"report"` once its composition was selected: `{layer_id, layout_requested, layout_rendered,
anchor, format, fallbacks[], dropped_slots[], sizes{}, contrast{}, logo, counter, overflow[],
fonts{heading, body}, title_metrics{line_height, gap_after}}` — `overflow` is always empty on
a completed output; `fonts` are the families measured and drawn. Python records
`layout_rendered` and `fallbacks` with the piece. A layer the composition refuses fails the
output with `invalid_parameters`; when no layout of the chain could draw it the output also
carries `"refusal": {code: "layer_unrenderable", slot, reason, detail, format,
layout_requested, attempts[]}` — `slot` names what to rewrite (`title`,
`info_blocks[1].value`, `highlight_content.word`…), `reason` is `word_too_wide` ·
`too_many_lines` · `title_does_not_fit` · `no_room_beside_subject` · `too_tall` ·
`outside_safe_zone`. The jobId is deterministic, so a retry returns the same failed job: the
fix is a new layer (new text → new spec → new jobId). Rollup rule (ElevenCreative):
`pending` until an output starts; `generating` while any output is unfinished; `completed`
once every output completed; `failed` once every output finished and at least one failed;
`cancelled` if cancelled before completion.

### 4.1b Error codes (as implemented, 2026-10-05)

`not_found` 404 · `invalid_parameters` 422 (body also carries `problems: string[]`) ·
`bad_request` 400 (malformed JSON, multipart without `file`) · `payload_too_large` 413 ·
`not_ready` 409 (+ `status`) · `bundle_not_ready` 503 · `internal_error` 500. `assetId` is
the sha256 hex of the bytes (content-addressed: re-uploading the same file is idempotent
and refreshes its TTL). An unknown asset at submit time is `422 invalid_parameters`; an
asset that expired between submit and render fails that output with `dependency_failed`.
Stills are queued before videos within a job. Fonts are fetched from Google Fonts at
render time (the one network call a composition makes); an unknown family or a load
over 12 s falls back to Noto Sans and is reported in `warnings`.

### 4.2 Failure reasons

`timeout` · `render_error` (Chromium/Remotion threw) · `invalid_parameters` (props vs
manifest) · `dependency_failed` (an asset could not be fetched, a font failed) ·
`internal_error`. Python maps them onto `qualify_creative.enums.FailureReason`.

## 5. Process & container

- Bundle once at startup (`@remotion/bundler`), keep the bundle for the life of the
  process; `bundleReady=false` in `/health` until then.
- Renders with `@remotion/renderer` `renderMedia` / `renderStill`,
  `chromiumOptions.enableMultiProcessOnLinux: true`, `concurrency` from env.
- Env: `PORT` (3200), `RENDER_CONCURRENCY` (1), `RENDERS_DIR` (`/data/renders`),
  `ASSETS_DIR` (`/data/assets`), `TEMPLATES_DIR` (`/app/templates`), `LOG_LEVEL`.
- Outputs on disk `RENDERS_DIR/<jobId>/<port>.<ext>`; a sweeper deletes finished jobs
  older than `RENDERS_TTL_HOURS` (default 24). Jobs are **in memory** (a restart loses
  them): Python owns durable state (`template_runs`) and re-submits if a job vanished.
- Image `node:22-bookworm-slim` + the shared libs Remotion documents + `npx remotion
  browser ensure` at build time; fonts: `fonts-noto-core`, `fonts-noto-color-emoji`.
  No FFmpeg install (Remotion bundles its own). Non-root user. `HEALTHCHECK` on `/health`.
- Compose service name `render`, port `3200:3200`, volume `renders:/data`, profile
  `render`: `just render-up` starts it, `just up` does not. `just render-dev` runs Remotion
  Studio on the host (authoring with hot reload); `just render-build` rebuilds the image.

## 6. Python side (`qualify_creative.render`)

`RemotionRenderClient` (httpx) implements exactly §4; `RemotionTemplateAdapter` wraps it
as a `GenerationProvider` (`GenerationTask.TEMPLATE_RENDER`) so the router, budget check
and usage events treat it like any other engine. `estimate` → `estimate_cost_usd` (0 on
our own server, ETA kept in params); `generate` → upload assets, `POST /render`, poll,
download each completed output, one `MediaWrite` per output with `output_port`.
