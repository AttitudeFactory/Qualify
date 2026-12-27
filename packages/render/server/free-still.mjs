// `free_still` v1: the service's own check of a design, whoever sent it (CONTRACT «free_still»).
// Python parses the model's HTML and writes it again from what it parsed; this is not a second
// HTML parser but the grammar of that output. What does not match it to the letter is refused, so
// there is no reading of the document here that Chromium could disagree with.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const FONTS = path.resolve(here, '..', 'templates', 'brand_still', 'fonts.bundle.json');
const families = new Set(Object.keys(JSON.parse(fs.readFileSync(FONTS, 'utf8')).files));

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const NAME = /^[A-Za-z0-9_-]+$/;
const ASSET = /^asset:\/\/[a-f0-9]{64}$/;

const ATTRS = '(?: [a-z_][a-z0-9_:.-]*="[^"<>]*")*';
const DOCUMENT = new RegExp(`^<!doctype html><html(${ATTRS})><head>(?:<style>([^<]*)</style>)?</head><body(${ATTRS})>(.*)</body></html>$`, 's');
const TOKEN = new RegExp(`<([a-z][a-z0-9]*)(${ATTRS})>|</([a-z][a-z0-9]*)>|[^<]+`, 'y');
const ATTR = / ([^=]+)="([^"]*)"/g;

const BRACES = /\{\{|\}\}/;
const LINKS = new Set(['src', 'href', 'xlink:href']);
const IMAGES = new Set(['img', 'image']);
const BANNED_ATTRS = new Set('srcset imagesrcset action formaction data poster background ping manifest srcdoc http-equiv attributionsrc'.split(' '));
const XMLNS = {xmlns: 'http://www.w3.org/2000/svg', 'xmlns:xlink': 'http://www.w3.org/1999/xlink'};
const EXTERNAL = /\/\/|(?:^|[\s'"(])(?:https?|wss?|ftp|file|data|blob|javascript|vbscript):/i;

/** Nothing Python writes; a form feed also ends a CSS line, and hid a url() from the first check. */
const CONTROL = /[\0-\x08\x0b-\x1f\x7f]/;
const ENTITIES = {'&amp;': '&', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#x27;': "'"};
/** What Python's html.escape writes; any other entity is refused (null). */
const unescape = (value) => (/&(?!amp;|lt;|gt;|quot;|#x27;)/.test(value) ? null : value.replace(/&(?:amp|lt|gt|quot|#x27);/g, (e) => ENTITIES[e]));

const URL_OK = /url\(\s*(['"]?)(?:asset:([A-Za-z0-9_-]+)|#[\w-]+)\1\s*\)/gi;
const LOADERS = /url\(|image-set|cross-fade|(?<![\w-])(?:src|image|element|paint)\(|expression\(/i;
const AT_RULES = new Set(['media', 'supports', 'keyframes', '-webkit-keyframes', 'layer', 'container']);

/**
 * CSS, in <style> or in any attribute (SVG presentation attributes are CSS too). Without escapes
 * and comments there is one way to write `url(`, so the text can be searched as it is: no saved
 * design of the two evaluations (45) uses either.
 */
const cssProblems = (css, where, images, out) => {
  if (css.includes('\\') || css.includes('/*')) out.push(`${where}: CSS escapes and comments are not allowed`);
  for (const [, , name] of css.matchAll(URL_OK)) if (name && !Object.hasOwn(images, name)) out.push(`${where}: no image '${name}'`);
  // a space, so that what is left on both sides of a url() never joins into another
  const rest = css.replace(URL_OK, ' ');
  if (LOADERS.test(rest)) out.push(`${where}: only url(asset:NAME) and url(#id) may load something`);
  if (EXTERNAL.test(rest)) out.push(`${where}: external reference`);
};

const attrProblems = (tag, attrs, images, out) => {
  for (const [, name, raw] of attrs.matchAll(ATTR)) {
    const where = `html <${tag} ${name}>`;
    const value = unescape(raw);
    if (value === null) out.push(`${where}: unexpected entity`);
    else if (name.startsWith('on') || BANNED_ATTRS.has(name)) out.push(`${where}: not allowed`);
    else if (name in XMLNS) {
      if (value !== XMLNS[name]) out.push(`${where}: unexpected namespace`);
    } else if (LINKS.has(name)) {
      const asset = value.startsWith('asset:') ? value.slice(6) : null;
      if (asset === null ? !/^#[\w-]+$/.test(value) : !IMAGES.has(tag) || !NAME.test(asset)) out.push(`${where}: only asset:NAME on an image, or #id`);
      else if (asset !== null && !Object.hasOwn(images, asset)) out.push(`${where}: no image '${asset}'`);
    } else {
      cssProblems(value, where, images, out);
      if (BRACES.test(value)) out.push(`${where}: a {{fact}} was not replaced`);
    }
  }
};

/** @returns {string[]} why the design is refused (empty = it may be drawn) */
export const designProblems = (html, images, {tags, max_html_chars: max}) => {
  if (typeof html !== 'string' || html === '') return ['html: required'];
  if (html.length > max) return [`html: ${html.length} chars exceeds max ${max}`];
  if (CONTROL.test(html)) return ['html: control character'];
  const doc = DOCUMENT.exec(html);
  if (!doc) return ['html: expected <!doctype html><html><head>, at most one <style>, </head><body>…</body></html> and nothing else'];
  const out = [];
  const [, htmlAttrs, css = '', bodyAttrs, body] = doc;
  attrProblems('html', htmlAttrs, images, out);
  attrProblems('body', bodyAttrs, images, out);
  cssProblems(css, 'html <style>', images, out);
  if (css.includes('{{')) out.push('html <style>: a {{fact}} was not replaced'); // `}}` closes nested rules
  for (const [, rule] of css.matchAll(/@([\w-]*)/g)) if (!AT_RULES.has(rule.toLowerCase())) out.push(`html <style>: @${rule} is not allowed`);
  const allowed = new Set(tags);
  TOKEN.lastIndex = 0;
  while (TOKEN.lastIndex < body.length) {
    const at = TOKEN.lastIndex;
    const token = TOKEN.exec(body);
    if (!token) {
      out.push(`html: unexpected markup «${body.slice(at, at + 40)}»`);
      break;
    }
    const tag = token[1] ?? token[3];
    if (tag === undefined) {
      const text = unescape(token[0]);
      if (text === null) out.push('html: unexpected entity in the text');
      else if (BRACES.test(text)) out.push('html: a {{fact}} was not replaced');
    } else if (!allowed.has(tag)) out.push(`html: <${tag}> is not allowed`);
    else if (token[1]) attrProblems(tag, token[2], images, out);
  }
  return [...new Set(out)];
};

const VIEWS = new Set(['without', 'alone']);
const MEASURE_PREFIX = 'FREESTILL_MEASURE ';

/** What the composition measured (src/templates/free_still/measure.ts), or null: another line. */
export const measureOf = (text) => {
  if (typeof text !== 'string' || !text.startsWith(MEASURE_PREFIX)) return null;
  try {
    const found = JSON.parse(text.slice(MEASURE_PREFIX.length));
    return isObj(found) && Array.isArray(found.prices) ? found : null;
  } catch {
    return null;
  }
};

/** The three ports of the template, checked together, and what may be asked to be measured. */
export const freeStillProblems = (manifest, props) => {
  const out = [];
  const images = isObj(props.images) ? props.images : {};
  if (!isObj(props.images)) out.push('images: required (name → asset://<assetId>)');
  for (const [name, ref] of Object.entries(images)) {
    if (!NAME.test(name)) out.push(`images: name '${name.slice(0, 40)}'`);
    if (typeof ref !== 'string' || !ASSET.test(ref)) out.push(`images.${name}: expected 'asset://<assetId>'`);
  }
  if (!Array.isArray(props.fonts)) out.push('fonts: required (family names)');
  else for (const family of props.fonts) if (!families.has(family)) out.push(`fonts: '${String(family)}' is not bundled`);
  if (props.measure !== undefined && (typeof props.measure !== 'string' || (props.measure !== '' && props.measure.trim() === '') || props.measure.length > 200)) out.push("measure: expected the price as it is written, or ''");
  if (props.view !== undefined && (!VIEWS.has(props.view) || !props.measure)) out.push("view: 'without' or 'alone', with the price in measure");
  out.push(...designProblems(props.html, images, manifest.free_still));
  return out;
};
