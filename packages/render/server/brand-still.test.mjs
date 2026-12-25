// node --test: `brand_still` v1 (m-25042547). No Chromium: the 422 boundary (the exported style
// schema, closed font list, recipe vs port formats, asset:// only, price slots), the font plan
// against the bundle index, and the report folded from the composition's console events. The
// style is the synthetic compiled sample of the Python tests (no client data).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {validateProps} from './validate.mjs';
import {compileSchema} from './jsonschema.mjs';
import {EVENT_PREFIX, fontPlan, fontSourceOf, parseEvent, reportFromEvents} from './brand-still.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const tdir = path.join(here, '..', 'templates', 'brand_still');
const manifest = JSON.parse(fs.readFileSync(path.join(tdir, 'manifest.json'), 'utf8'));
const sample = JSON.parse(
  fs.readFileSync(path.join(here, '..', '..', 'creative', 'tests', 'fixtures', 'brand_style_compiled.library_v1.json'), 'utf8'),
).document;
const clone = (v) => JSON.parse(JSON.stringify(v));
const ASSET = `asset://${'a'.repeat(64)}`;
const content = {
  brand: {logo: ASSET},
  product: {title: 'Pan|artesanal', description: 'Masa madre', price: {amount: '12.000', code: 'COP'}, photo: ASSET},
  ticker: ['Abierto hoy'],
};
const props = (over = {}) => ({system: clone(sample), recipe: 'product_hero', content: clone(content), ...over});

test('manifest: v1, one still per format, an engine revision and the gate minimum', () => {
  assert.equal(manifest.version, 1);
  assert.deepEqual(Object.fromEntries(Object.entries(manifest.outputs).map(([p, o]) => [p, o.format])), {feed: '4:5', square: '1:1', story: '9:16'});
  for (const [port, o] of Object.entries(manifest.outputs)) assert.equal(o.composition, `brand-still-v1--${port}`);
  assert.ok(Number.isInteger(manifest.brand_still.engine_revision) && manifest.brand_still.engine_revision >= 1);
  assert.equal(manifest.brand_still.min_text_scale, 0.85);
  assert.deepEqual(manifest.serves_angles, ['brand_style']);
});

test('the synthetic compiled style is valid for its recipe format', () => {
  assert.deepEqual(validateProps(manifest, props(), ['feed']), []);
  assert.deepEqual(validateProps(manifest, props({recipe: 'story'}), ['story']), []);
});

test('422: the recipe format must match every requested port', () => {
  const p = validateProps(manifest, props(), ['story']);
  assert.ok(p.some((x) => /is 4:5, port 'story' is 9:16/.test(x)), p.join('\n'));
  assert.ok(validateProps(manifest, props({recipe: 'payments'}), ['feed']).some((x) => /not a recipe of the style/.test(x)));
});

test('422: the schema is enforced (unknown field, bad colour, missing part)', () => {
  const extra = props();
  extra.system.colors.extra = '#FFFFFF';
  assert.ok(validateProps(manifest, extra, ['feed']).some((x) => /system\.colors\.extra: unknown field/.test(x)));
  const badHex = props();
  badHex.system.colors.ink = 'red';
  assert.ok(validateProps(manifest, badHex, ['feed']).some((x) => /system\.colors\.ink/.test(x)));
  const noTone = props();
  delete noTone.system.tone;
  assert.ok(validateProps(manifest, noTone, ['feed']).some((x) => /system\.tone: required/.test(x)));
  assert.deepEqual(validateProps(manifest, props({system: null}), ['feed']), ['system: required (a brand style, schema ported_v0)']);
});

test('422: faces come from the closed list with a listed weight', () => {
  const family = props();
  family.system.typography.display.family = 'Comic Sans MS';
  assert.ok(validateProps(manifest, family, ['feed']).some((x) => /'Comic Sans MS' is not in fonts v1/.test(x)));
  const weight = props();
  weight.system.typography.display = {...weight.system.typography.display, family: 'Bebas Neue', weight: 700};
  assert.ok(validateProps(manifest, weight, ['feed']).some((x) => /Bebas Neue has no weight 700/.test(x)));
});

test('422: only asset:// media, never an external URL', () => {
  const url = props();
  url.content.product.photo = 'https://example.com/a.jpg';
  const p = validateProps(manifest, url, ['feed']);
  assert.ok(p.some((x) => /content\.product\.photo: expected 'asset:\/\/<assetId>'/.test(x)), p.join('\n'));
  assert.ok(p.some((x) => /external reference/.test(x)));
  const local = props();
  local.content.brand.logo = 'logo.png';
  assert.ok(validateProps(manifest, local, ['feed']).some((x) => /content\.brand\.logo/.test(x)));
  const pattern = props();
  pattern.system.background.layers = [{kind: 'pattern_image', image: 'https://example.com/p.png'}];
  assert.ok(validateProps(manifest, pattern, ['feed']).some((x) => /system\.background\.layers\[0\]\.image/.test(x)));
});

test('422: a price only from a price slot, and a price slot only on a price item', () => {
  const literal = props();
  const stack = literal.system.recipes.product_hero.blocks.find((b) => b.items?.some((i) => i.type === 'price'));
  stack.items.find((i) => i.type === 'price').text = '$9.999';
  assert.ok(validateProps(manifest, literal, ['feed']).some((x) => /only drawn from a catalog price slot/.test(x)));
  const misuse = props();
  misuse.system.recipes.product_hero.blocks.find((b) => b.type === 'text_stack').items.push({type: 'body', slot: 'product.price_ref'});
  assert.ok(validateProps(manifest, misuse, ['feed']).some((x) => /body reads product\.price_ref/.test(x)));
});

test('jsonschema: anyOf, tuples, propertyNames and unknown keywords', () => {
  const check = compileSchema({
    type: 'object',
    properties: {box: {type: 'array', prefixItems: [{type: 'number'}, {type: 'number'}], minItems: 2, maxItems: 2}, c: {anyOf: [{type: 'null'}, {type: 'string', pattern: '^#'}]}},
    propertyNames: {enum: ['box', 'c']},
    additionalProperties: false,
  });
  assert.deepEqual(check({box: [1, 2], c: null}), []);
  assert.deepEqual(check({box: [1, 2], c: '#fff'}), []);
  assert.ok(check({box: [1, 'x']}).some((x) => /box\[1\]/.test(x)));
  assert.ok(check({box: [1, 2, 3]}).some((x) => /max 2/.test(x)));
  assert.ok(check({box: [1, 2], c: 'red'}).length > 0);
  assert.ok(check({zz: 1}).some((x) => /key 'zz'/.test(x)));
  assert.throws(() => compileSchema({format: 'uri'})('x'), /unsupported keyword 'format'/);
});

test('font plan: a face that is not in the bundle is missing, named family + weight', () => {
  const {missing} = fontPlan(manifest, sample, {dir: 'fonts/brand_still', files: {}});
  assert.deepEqual(missing, ['Unbounded 800', 'Archivo 600', 'Archivo 800']);
});

test('font plan: a bundled weight is used as is, extras take the nearest bundled file', () => {
  const bundle = {
    fonts_version: 1,
    dir: 'fonts/brand_still',
    unicode_ranges: {latin: 'U+0000-00FF', 'latin-ext': 'U+0100-02BA'},
    files: {
      Archivo: {600: {latin: 'archivo-600.woff2', 'latin-ext': 'archivo-ext-600.woff2'}, 800: {latin: 'archivo-800.woff2'}},
      Unbounded: {800: {latin: 'unbounded-800.woff2'}},
    },
  };
  const plan = fontPlan(manifest, sample, bundle);
  assert.deepEqual(plan.missing, []);
  assert.deepEqual(plan.faces.body.weights['600'].files, [
    {file: 'fonts/brand_still/archivo-600.woff2', unicodeRange: 'U+0000-00FF'},
    {file: 'fonts/brand_still/archivo-ext-600.woff2', unicodeRange: 'U+0100-02BA'},
  ]);
  assert.equal(plan.faces.body.weights['900'].weight, 800);
  assert.equal(plan.faces.display.weights['900'].weight, 800);
  assert.equal(plan.faces.label.weights['900'].weight, 800);
  const own = clone(sample);
  own.typography.display.src = ASSET;
  assert.equal(fontPlan(manifest, own, bundle).faces.display.src, ASSET);
});

test('font source: bundled by default, google only when asked, anything else refused', () => {
  assert.equal(fontSourceOf({}), 'bundled');
  assert.equal(fontSourceOf({BRAND_STILL_FONT_SOURCE: 'google'}), 'google');
  assert.throws(() => fontSourceOf({BRAND_STILL_FONT_SOURCE: 'cdn'}), /must be one of/);
});

test('report: price drawn, smallest scale, duplicates folded', () => {
  const lines = [
    `${EVENT_PREFIX}{"kind":"fonts","faces":{"display":{"family":"Unbounded","weight":800,"css":"x"}}}`,
    `${EVENT_PREFIX}{"kind":"price","drawn":true,"amount":"12.000"}`,
    `${EVENT_PREFIX}{"kind":"scale","value":0.912}`,
    `${EVENT_PREFIX}{"kind":"price","drawn":true,"amount":"12.000"}`,
    'unrelated console line',
    `${EVENT_PREFIX}not json`,
  ];
  const events = lines.map(parseEvent).filter(Boolean);
  assert.equal(events.length, 4);
  const r = reportFromEvents(events, {piece: 'product_hero', engineRevision: 1, fontSource: 'bundled', format: '4:5'});
  assert.deepEqual(
    {piece: r.piece, price_drawn: r.price_drawn, smallest_text_scale: r.smallest_text_scale, engine_revision: r.engine_revision},
    {piece: 'product_hero', price_drawn: true, smallest_text_scale: 0.912, engine_revision: 1},
  );
  assert.equal(r.fonts.display.family, 'Unbounded');
});

test('report: a dropped price means price_drawn false even if another drew; no events = clean', () => {
  const r = reportFromEvents(
    [
      {kind: 'price', drawn: true, amount: '1'},
      {kind: 'price', drawn: false, amount: '1.250.000', width: 300},
    ],
    {piece: 'product_hero', engineRevision: 1, fontSource: 'bundled', format: '4:5'},
  );
  assert.equal(r.price_drawn, false);
  assert.deepEqual(r.warnings, ["price '1.250.000' does not fit 300 px: dropped"]);
  const clean = reportFromEvents([], {piece: 'hours', engineRevision: 1, fontSource: 'bundled', format: '4:5'});
  assert.equal(clean.price_drawn, false);
  assert.equal(clean.smallest_text_scale, 1);
});

// review fixes (m-25042547): helpers the composition uses, loaded without React
const {mediaUrls, brandFamily, neededScale} = await import('../src/templates/brand_still/media.ts');

test('every resolved photo/logo/pattern URL is awaited before the frame', () => {
  const urls = mediaUrls({layers: [{image: 'http://127.0.0.1:3200/assets/b'}]}, {product: {photo: 'http://127.0.0.1:3200/assets/a', title: 'Pan'}, x: ['http://127.0.0.1:3200/assets/a']});
  assert.deepEqual(urls, ['http://127.0.0.1:3200/assets/a', 'http://127.0.0.1:3200/assets/b']);
});

test('two brand font files of one family get different CSS families (same URL length)', () => {
  const a = brandFamily('Marca', `http://127.0.0.1:3200/assets/${'a'.repeat(64)}`);
  const b = brandFamily('Marca', `http://127.0.0.1:3200/assets/${'b'.repeat(64)}`);
  assert.notEqual(a, b);
  assert.equal(a, brandFamily('Marca', `http://127.0.0.1:3200/assets/${'a'.repeat(64)}`));
});

test('a text that cannot fit reports the scale it would need, below the gate minimum', () => {
  assert.equal(neededScale(300, 1000), 0.3);
  assert.ok(neededScale(300, 1000) < manifest.brand_still.min_text_scale);
  assert.equal(neededScale(300, 200), 1);
  const r = reportFromEvents([{kind: 'scale', value: neededScale(300, 1000)}], {piece: 'hours', engineRevision: 1, fontSource: 'bundled', format: '4:5'});
  assert.equal(r.smallest_text_scale, 0.3);
});

// regression of the look against published pieces (m-25042547): engine_revision 2
const {firstFamily, missingGlyph, withKeptDots, wordsOf} = await import('../src/templates/brand_still/media.ts');
const {ORNAMENTS, splitOrnaments} = await import('../src/templates/brand_still/ornaments.ts');

test('ornaments are cut out of a line of text and drawn as shapes, never as a fallback glyph', () => {
  const parts = splitOrnaments('✳ Pan ✦ Café → hoy');
  assert.deepEqual(parts.map((p) => ('text' in p ? p.text : 'shape')), ['shape', ' Pan ', 'shape', ' Café → hoy']);
  assert.deepEqual(splitOrnaments(''), []);
  for (const [glyph, {advance, path: d}] of Object.entries(ORNAMENTS)) {
    assert.match(d, /^M[-\d. MLQZ]+Z$/, glyph);
    const xs = [...d.matchAll(/(-?[\d.]+) (-?[\d.]+)/g)].map((m) => Number(m[1]));
    assert.ok(Math.min(...xs) >= -0.02 && Math.max(...xs) <= advance + 0.02, `${glyph} stays inside its advance`);
  }
});

test('a line never begins with the dot that parts two things: it goes with the word before it', () => {
  const text = 'Cero gluten · Leche entera · huevo';
  const kept = withKeptDots({product: {name: text, box: [1, 2]}, ticker: [text], none: null});
  assert.deepEqual(kept, {product: {name: 'Cero gluten\u00a0· Leche entera\u00a0· huevo', box: [1, 2]}, ticker: ['Cero gluten\u00a0· Leche entera\u00a0· huevo'], none: null});
  assert.deepEqual(wordsOf(` ${kept.ticker[0]} `), ['Cero', 'gluten\u00a0·', 'Leche', 'entera\u00a0·', 'huevo']);
  assert.deepEqual(wordsOf('Un  rato\tpara ti'), ['Un', 'rato', 'para', 'ti']);
  // the two lines of a title
  assert.equal(withKeptDots('Cero gluten ·|Leche entera'), 'Cero gluten\u00a0·|Leche entera');
  assert.equal(withKeptDots('2·3 y ·4'), '2·3 y ·4');
});

test('a computed font family matches the one asked for, quoted or not', () => {
  assert.equal(firstFamily('"bs-archivo", sans-serif'), 'bs-archivo');
  assert.equal(firstFamily('bs-archivo, sans-serif'), 'bs-archivo');
});

test('the warning of a character the face lacks names it, its code and the family', () => {
  assert.equal(missingGlyph('→', 'Archivo'), "character '→' (U+2192) is not in Archivo: drawn with a font of the render image");
});

// what a drawn piece looks like (m-25382003): the measured layout and its colour arithmetic
const {parseHex, luminance, contrastOf, veilAt, worstContrast, backingFor, canvasTones, leastContrast, overWhiteAndBlack, smudges} = await import('../src/templates/brand_still/tone.ts');
const {inPolygon} = await import('../src/templates/brand_still/window.ts');

test('report: the measured layout is handed over as is; a style without the rules has none', () => {
  const about = {piece: 'story', engineRevision: 3, fontSource: 'bundled', format: '9:16'};
  const layout = {logo: [60, 280, 150, 150], product: null, cutout: null, photo: null, smallest_text_px: 36, texts: [], overlaps: [], ornaments: []};
  assert.deepEqual(reportFromEvents([{kind: 'layout', layout}], about).layout, layout);
  assert.equal(reportFromEvents([], about).layout, null);
});

test('report: a character the face lacks is named apart, for the owner', () => {
  const about = {piece: 'story', engineRevision: 3, fontSource: 'bundled', format: '9:16'};
  const lacks = {kind: 'warn', message: missingGlyph('→', 'Archivo'), char: '→'};
  assert.deepEqual(reportFromEvents([lacks, lacks], about).missing_characters, ['→']);
  assert.deepEqual(reportFromEvents([{kind: 'warn', message: 'another thing'}], about).missing_characters, []);
});

test('422: the drawing rules are optional, bounded and closed', () => {
  const withRules = (legibility) => validateProps(manifest, props({system: {...clone(sample), legibility}}), ['feed']);
  assert.deepEqual(withRules({min_text_px: 30, logo_backing: true, contain_cutout: true, balance_title: true}), []);
  assert.deepEqual(withRules({contain_logo: true, flat_dark_text: true, outline_min_px: 120, outline_min_contrast: 7}), []);
  assert.notDeepEqual(withRules({outline_min_contrast: 30}), []);
  assert.deepEqual(withRules({min_body_px: 38, min_code_px: 34, digit_air: 0.03, clean_ground: true, quiet_dots: true}), []);
  assert.notDeepEqual(withRules({min_code_px: 90}), []);
  assert.deepEqual(withRules(null), []);
  assert.notDeepEqual(withRules({min_text_px: 200}), []);
  assert.notDeepEqual(withRules({tiny: true}), []);
});

test('the veil is read at a height the way CSS paints it', () => {
  const rows = [
    {at: 0.4, rgb: [255, 255, 255], alpha: 0},
    {at: 0.6, rgb: [40, 0, 40], alpha: 0.8},
  ];
  assert.equal(veilAt(rows, 0.1).alpha, 0);
  const mid = veilAt(rows, 0.5);
  assert.ok(Math.abs(mid.alpha - 0.4) < 1e-9);
  assert.deepEqual(mid.rgb.map(Math.round), [40, 0, 40]); // premultiplied: the clear stop adds no white
  assert.equal(veilAt(rows, 0.9).alpha, 0.8);
  assert.equal(veilAt([], 0.5).alpha, 0);
});

test('contrast over a photo counts the worst photo, not this one', () => {
  const white = [255, 255, 255];
  assert.equal(worstContrast(white, {rgb: [0, 0, 0], alpha: 0}), 1); // a white photo hides white text
  assert.ok(worstContrast(white, {rgb: [40, 0, 40], alpha: 0.5}) < 4.5);
  assert.ok(worstContrast(white, {rgb: [40, 0, 40], alpha: 0.92}) > 4.5);
});

test('a text on the canvas is judged on its least favourable tone, pattern and photo included', () => {
  const [navy, blue, white] = [[10, 20, 60], [40, 90, 200], [255, 255, 255]];
  assert.deepEqual(canvasTones([navy], [{rgb: white, alpha: 0.5}]), [navy, [132.5, 137.5, 157.5]]);
  assert.equal(canvasTones([navy, blue], [{rgb: white, alpha: 0.2}, {rgb: white, alpha: 0.1}]).length, 8);
  const alone = leastContrast(white, [navy]);
  assert.ok(leastContrast(white, [navy, blue]) < alone);
  assert.ok(leastContrast(white, canvasTones([navy], [{rgb: white, alpha: 0.5}])) < 4.5);
  assert.deepEqual(overWhiteAndBlack({rgb: navy, alpha: 1}), [navy, navy]);
  assert.deepEqual(overWhiteAndBlack({rgb: navy, alpha: 0}), [[0, 0, 0], white]);
});

test('a light that reads as a smudge behind the texts is told from one that lights the ground', () => {
  const seen = (ground, alt) => smudges(parseHex(ground), parseHex(alt));
  assert.equal(seen('#FFD0F0', '#D6BEDA'), true); // a darker, greyer pink
  assert.equal(seen('#FFD0F0', '#D0FAF6'), true); // pink and mint meet in a grey
  assert.equal(seen('#FFC800', '#F2BE00'), false); // a darker yellow, as vivid
  assert.equal(seen('#D0FAF6', '#FFFFFF'), false); // a light
  assert.equal(seen('#FFFFFF', '#D0FAF6'), false); // a tint on white
  assert.equal(seen('#2B1040', '#3E1656'), false);
});

test('a payment logo gets the first colour it can be read on', () => {
  const candidates = ['#ffffff', '#2a0a33', '#111111'];
  assert.equal(backingFor([[20, 20, 90], [30, 30, 100]], candidates), '#ffffff');
  assert.equal(backingFor([[250, 250, 250], [240, 240, 235]], candidates), '#2a0a33'); // light logo, light tile
  assert.ok(contrastOf(luminance([250, 250, 250]), luminance(parseHex('#2a0a33'))) > 3);
});

test('an outlined cut-out is only where its polygon is', () => {
  const triangle = [[0, 0], [1, 0], [0, 1]];
  assert.equal(inPolygon(0.2, 0.2, triangle), true);
  assert.equal(inPolygon(0.9, 0.9, triangle), false);
});

// a cut-out product is placed whole (m-25382003)
const {fitWhole, inRounded, silhouetteOf, silhouetteOfPolygons} = await import('../src/templates/brand_still/window.ts');
const picture = (w, h, solid) => {
  const data = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) data[(y * w + x) * 4 + 3] = solid(x, y) ? 255 : 0;
  return {data, w, h, aspect: w / h};
};

test('cut-out: its silhouette leaves the empty margin of the image out', () => {
  const shape = silhouetteOf(picture(100, 50, (x, y) => x >= 20 && x < 60 && y >= 10 && y < 30));
  assert.deepEqual(shape.bounds, [0.2, 0.2, 0.4, 0.4]);
  assert.equal(shape.aspect, 2);
  assert.ok(shape.points.every(([u, v]) => u >= 0 && u <= 1 && v >= 0 && v <= 1));
  assert.equal(silhouetteOf(picture(10, 10, () => false)), null);
  const cut = silhouetteOfPolygons([[[0.25, 0.5], [0.75, 0.5], [0.5, 1]]], [200, 100]);
  assert.deepEqual([cut.bounds, cut.aspect], [[0.25, 0.5, 0.5, 0.5], 2]);
});

test('cut-out: as large as its window allows, whole, and away from what is not seen', () => {
  const [area, disc] = [{x: 0, y: 0, w: 400, h: 400}, Array.from({length: 4}, () => [200, 200])];
  const inDisc = (p) => inRounded(p, area, disc);
  for (const [w, h] of [[30, 90], [90, 30], [60, 60]]) {
    const shape = silhouetteOf(picture(w, h, () => true));
    const free = fitWhole(shape, area, inDisc);
    assert.ok(Math.abs(Math.hypot(free.w, free.h) - 400) < 4, 'its corners reach the disc');
    assert.ok(Math.abs(free.x + free.w / 2 - 200) < 1 && Math.abs(free.y + free.h / 2 - 200) < 1);
    const seen = ([x, y]) => inDisc([x, y]) && x < 300 && Math.hypot(x - 300, y - 340) > 60;
    const at = fitWhole(shape, area, seen);
    assert.ok(at.h < free.h && at.h > 60);
    assert.ok(shape.points.every(([u, v]) => seen([at.x + u * at.w, at.y + v * at.h])));
  }
  assert.equal(fitWhole(silhouetteOf(picture(9, 9, () => true)), area, () => false), null);
  // a seal smaller than the product does not fit inside it either
  const big = silhouetteOf(picture(90, 90, () => true));
  const round = silhouetteOfPolygons([[[0, 0], [1, 0], [1, 1], [0, 1]]], [90, 90]);
  const clear = ([x, y]) => inRounded([x, y], area, []) && Math.hypot(x - 200, y - 200) > 40;
  for (const shape of [big, round]) assert.ok(fitWhole(shape, area, clear).h < 200);
});

test('cut-out: a corner is an ellipse, not a square', () => {
  const [box, radii] = [{x: 10, y: 10, w: 100, h: 80}, [[40, 20], [0, 0], [0, 0], [0, 0]]];
  assert.equal(inRounded([12, 12], box, radii), false);
  assert.equal(inRounded([108, 12], box, radii), true);
  assert.equal(inRounded([50, 12], box, radii), true);
  assert.equal(inRounded([9, 50], box, radii), false);
});
