// `brand_still` v1 (m-25042547, ADR 52 §2.3-§2.6): the server half.
//
// - 422 boundary: the style is re-validated against the SAME JSON schema Python validated it with
//   (`templates/brand_still/style_ported_v0.schema.json`, exported by
//   `qualify_creative.brand_system.schema`; a Python test keeps the copy equal), its faces against
//   the closed font list (`fonts.v1.json`, also a pinned copy), the recipe against the requested
//   ports' formats, and every media reference against `asset://` — a render service never draws a
//   style Python would not have accepted, whoever calls it.
// - Fonts: drawn only from the files bundled in the image (`fonts.bundle.json`), never from the
//   network. `BRAND_STILL_FONT_SOURCE=google` (local authoring only) loads Google Fonts instead.
// - Report: the composition prints `BRANDSTILL_EVENT {json}` lines to the browser console
//   (a dropped price, a text block shrunk to fit); `reportFromEvents` folds them into the per-piece
//   report the render gate reads: `{piece, price_drawn, smallest_text_scale, ...}`.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {compileSchema} from './jsonschema.mjs';

const ASSET_SCHEME = 'asset://'; // validate.mjs' too (it imports this file)

const here = path.dirname(fileURLToPath(import.meta.url));
export const BRAND_STILL_DIR = path.resolve(here, '..', 'templates', 'brand_still');
export const EVENT_PREFIX = 'BRANDSTILL_EVENT ';
export const FONT_SOURCES = ['bundled', 'google'];

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const readJson = (name) => JSON.parse(fs.readFileSync(path.join(BRAND_STILL_DIR, name), 'utf8'));

let cached = null;
/** Schema checker, closed font list and bundle index named by the manifest's `brand_still` block. */
export const brandStillData = (manifest) => {
  const block = manifest?.brand_still ?? {};
  const key = `${block.schema}|${block.fonts}|${block.fonts_bundle}`;
  if (cached?.key === key) return cached;
  cached = {
    key,
    checkSchema: compileSchema(readJson(block.schema ?? 'style_ported_v0.schema.json')),
    fonts: readJson(block.fonts ?? 'fonts.v1.json'),
    bundle: readJson(block.fonts_bundle ?? 'fonts.bundle.json'),
  };
  return cached;
};

const ROLES = ['display', 'body', 'label'];
/** Extra weights a role is drawn with besides its own (the stamp's figure, strong words, chips,
 *  labels). */
export const EXTRA_WEIGHTS = {display: [900], body: [700, 800, 900], label: [900]};
const MEDIA_KEYS = new Set(['photo', 'logo', 'image', 'src']);
const URL_LIKE = /^(https?:|data:|blob:|file:|ftp:|\/\/)/i;

const refProblems = (node, where, out) => {
  if (typeof node === 'string') {
    if (URL_LIKE.test(node.trim())) out.push(`${where}: external reference; only '${ASSET_SCHEME}<assetId>'`);
    return;
  }
  if (Array.isArray(node)) node.forEach((v, i) => refProblems(v, `${where}[${i}]`, out));
  else if (isObj(node)) {
    for (const [k, v] of Object.entries(node)) {
      if (MEDIA_KEYS.has(k) && typeof v === 'string' && v !== '' && !v.startsWith(ASSET_SCHEME)) {
        out.push(`${where}.${k}: expected '${ASSET_SCHEME}<assetId>'`);
      }
      refProblems(v, `${where}.${k}`, out);
    }
  }
};

/**
 * Every reason the props cannot be drawn (empty = valid). `ports` are the requested outputs; each
 * must have the recipe's format.
 */
export const brandStillProblems = (manifest, props, ports) => {
  const problems = [];
  const {checkSchema, fonts} = brandStillData(manifest);
  const system = props.system;
  if (!isObj(system)) return ['system: required (a brand style, schema ported_v0)'];
  const schemaProblems = checkSchema(system, 'system');
  problems.push(...schemaProblems);
  if (schemaProblems.length === 0) {
    for (const role of ROLES) {
      const face = system.typography[role];
      if (face.src) continue; // the brand's own file: glyphs were checked when it was loaded
      const family = fonts.families?.[face.family];
      if (!family) problems.push(`system.typography.${role}: family '${face.family}' is not in fonts v${fonts.version}`);
      else if (!family.weights.includes(face.weight)) problems.push(`system.typography.${role}: ${face.family} has no weight ${face.weight}`);
    }
  }
  if (schemaProblems.length === 0) problems.push(...priceSlotProblems(system));
  const recipe = isObj(system.recipes) && typeof props.recipe === 'string' ? system.recipes[props.recipe] : undefined;
  if (typeof props.recipe !== 'string' || !recipe) {
    problems.push(`recipe: '${String(props.recipe)}' is not a recipe of the style`);
  } else {
    for (const port of ports ?? Object.keys(manifest.outputs ?? {})) {
      const format = manifest.outputs?.[port]?.format;
      if (format && recipe.format !== format) problems.push(`recipe: '${props.recipe}' is ${recipe.format}, port '${port}' is ${format}`);
    }
  }
  if (!isObj(props.content)) problems.push('content: required (the slot data object)');
  refProblems(system, 'system', problems);
  if (isObj(props.content)) refProblems(props.content, 'content', problems);
  return problems;
};

const PRICE_SLOTS = new Set(['price', 'price_ref']);
/** As the Python validator: a price item draws a catalog price slot, and nothing else draws one. */
export const priceSlotProblems = (system) => {
  const out = [];
  for (const [id, recipe] of Object.entries(system.recipes)) {
    for (const block of recipe.blocks) {
      for (const el of [block, ...(block.items ?? [])]) {
        const path = (el.slot ?? '').split('.');
        if (el.type === 'price') {
          if ((el.text ?? null) !== null || !PRICE_SLOTS.has(path[path.length - 1])) {
            out.push(`system.recipes.${id}: a price is only drawn from a catalog price slot`);
          }
        } else if (path.some((p) => PRICE_SLOTS.has(p))) {
          out.push(`system.recipes.${id}: ${el.type} reads ${el.slot}; only a price item draws a price slot`);
        }
      }
    }
  }
  return out;
};

const nearest = (available, wanted) =>
  available.reduce((best, w) => (Math.abs(w - wanted) < Math.abs(best - wanted) ? w : best), available[0]);

/**
 * Which bundled file draws each role, or what is missing. A face's own weight must be bundled;
 * its extra weights take the nearest bundled one (deterministic for a given bundle, which is why
 * a bundle change bumps `engine_revision`). A face with `src` is drawn from the brand's file.
 * @returns {{faces: object, missing: string[]}}
 */
export const fontPlan = (manifest, system, bundle = brandStillData(manifest).bundle) => {
  const files = bundle.files ?? {};
  const faces = {};
  const missing = [];
  for (const role of ROLES) {
    const face = system.typography[role];
    if (face.src) {
      faces[role] = {family: face.family, src: face.src, weights: {}};
      continue;
    }
    const byWeight = files[face.family] ?? {};
    const available = Object.keys(byWeight).map(Number).filter(Number.isFinite).sort((a, b) => a - b);
    if (!byWeight[String(face.weight)]) {
      missing.push(`${face.family} ${face.weight}`);
      continue;
    }
    const weights = {};
    for (const w of [face.weight, ...EXTRA_WEIGHTS[role]]) {
      const got = nearest(available, w);
      const files = Object.entries(byWeight[String(got)]).map(([subset, file]) => ({
        file: `${bundle.dir}/${file}`,
        unicodeRange: bundle.unicode_ranges[subset],
      }));
      weights[String(w)] = {weight: got, files};
    }
    faces[role] = {family: face.family, weights};
  }
  return {faces, missing};
};

/** The font source the service runs with: `bundled` unless BRAND_STILL_FONT_SOURCE says otherwise. */
export const fontSourceOf = (env = process.env) => {
  const v = (env.BRAND_STILL_FONT_SOURCE ?? 'bundled').trim().toLowerCase();
  if (!FONT_SOURCES.includes(v)) throw new Error(`BRAND_STILL_FONT_SOURCE must be one of ${FONT_SOURCES.join(', ')}`);
  return v;
};

/** A console line from the composition → its event, or null. */
export const parseEvent = (text) => {
  if (typeof text !== 'string' || !text.startsWith(EVENT_PREFIX)) return null;
  try {
    const ev = JSON.parse(text.slice(EVENT_PREFIX.length));
    return isObj(ev) && typeof ev.kind === 'string' ? ev : null;
  } catch {
    return null;
  }
};

/**
 * The per-piece report (what `qualify_creative.brand_system.render_gate.PieceReport` reads, plus
 * detail). `price_drawn`: at least one price item drew and none was dropped. `smallest_text_scale`:
 * the smallest factor a text block was shrunk by to fit its box (1 = none). `layout`: what was
 * measured on the drawn page (src/templates/brand_still/layout.ts), null when the style has no
 * `legibility` rules or the measurement failed.
 */
export const reportFromEvents = (events, {piece, engineRevision, fontSource, format}) => {
  let drawn = 0;
  let dropped = 0;
  let smallest = 1;
  const warnings = new Set();
  const missing = new Set();
  let fonts = null;
  let layout = null;
  for (const ev of events) {
    if (ev.kind === 'price') {
      if (ev.drawn) drawn += 1;
      else {
        dropped += 1;
        warnings.add(`price '${ev.amount}' does not fit ${ev.width} px: dropped`);
      }
    } else if (ev.kind === 'scale' && typeof ev.value === 'number' && ev.value > 0) {
      smallest = Math.min(smallest, ev.value);
    } else if (ev.kind === 'fonts' && isObj(ev.faces)) {
      fonts = ev.faces;
    } else if (ev.kind === 'layout' && isObj(ev.layout)) {
      layout = ev.layout;
    } else if (ev.kind === 'warn' && typeof ev.message === 'string') {
      warnings.add(ev.message);
      if (typeof ev.char === 'string') missing.add(ev.char);
    }
  }
  return {
    piece,
    format,
    price_drawn: drawn > 0 && dropped === 0,
    smallest_text_scale: Math.round(Math.min(1, smallest) * 1000) / 1000,
    engine_revision: engineRevision,
    font_source: fontSource,
    fonts,
    layout,
    missing_characters: [...missing].sort(),
    warnings: [...warnings].sort(),
  };
};
