// brand_still faces: loading (the font seam) + canvas text measurement.
//
// Loading has two sources, chosen by the server (`meta.fontSource`, CONTRACT «brand_still»):
// - `bundled` (production): every weight is a woff2 file shipped in the render image under
//   public/ (`templates/brand_still/fonts.bundle.json`); the server already picked the file for
//   each wanted weight (`meta.fonts`), so nothing here touches the network. A file that does not
//   load fails the render — it never falls back to another face under the same job id.
// - `google` (local authoring only, BRAND_STILL_FONT_SOURCE=google): @remotion/google-fonts, as
//   the spike did; not deterministic, never in production.
// A brand's own font file (`src: asset://…`, resolved by the server) is loaded strictly in both.
import {getAvailableFonts} from '@remotion/google-fonts';
import {staticFile} from 'remotion';
import {brandFamily} from './media';
import type {FacePlan, TypeFace} from './types';

type FontModule = {
  loadFont: (
    style?: string,
    options?: {weights?: string[]; subsets?: string[]},
  ) => {fontFamily: string; waitUntilDone: () => Promise<void>};
  getInfo: () => {fontFamily: string; fonts: Record<string, Record<string, Record<string, string>>>};
};

export type LoadedFace = TypeFace & {css: string; weight: number; found: boolean};

const nearest = (available: number[], wanted: number): number =>
  available.reduce((best, w) => (Math.abs(w - wanted) < Math.abs(best - wanted) ? w : best), available[0] ?? 400);

const cssName = (prefix: string, family: string): string => `${prefix}-${family.replace(/[^A-Za-z0-9]/g, '')}`;

const added = new Set<string>();

/** One FontFace per file: a bundled weight has one per subset, told apart by `unicodeRange`. */
const addFace = async (family: string, url: string, weight: string, unicodeRange?: string): Promise<void> => {
  const key = `${family}|${weight}|${url}`;
  if (added.has(key)) return;
  const ff = new FontFace(family, `url("${url}")`, {weight, ...(unicodeRange ? {unicodeRange} : {})});
  try {
    await ff.load();
  } catch (e) {
    throw new Error(`font file for '${family}' ${weight} failed to load: ${String(e)}`);
  }
  document.fonts.add(ff);
  added.add(key);
};

/** The brand's own font file (variable or static), under its own family name. */
const loadBrandFile = async (face: TypeFace, url: string): Promise<LoadedFace> => {
  const family = brandFamily(face.family, url);
  await addFace(family, url, '100 900');
  return {...face, css: `"${family}", sans-serif`, found: true};
};

/** Bundled files only: one FontFace per drawn weight, all under one family name. */
const loadBundled = async (face: TypeFace, plan: FacePlan): Promise<LoadedFace> => {
  const family = cssName('bs', face.family);
  const drawn = new Set<number>();
  for (const {weight, files} of Object.values(plan.weights)) {
    if (drawn.has(weight)) continue;
    drawn.add(weight);
    for (const {file, unicodeRange} of files) await addFace(family, staticFile(file), String(weight), unicodeRange);
  }
  const own = plan.weights[String(face.weight)];
  if (!own) throw new Error(`font '${face.family}' ${face.weight} has no bundled file`);
  return {...face, weight: own.weight, css: `"${family}", sans-serif`, found: true};
};

/** Google Fonts (authoring only): the nearest weights the family really has. */
const loadGoogle = async (face: TypeFace, extraWeights: number[]): Promise<LoadedFace> => {
  const entry = getAvailableFonts().find((f) => f.fontFamily.toLowerCase() === face.family.trim().toLowerCase());
  if (!entry) return {...face, css: 'sans-serif', found: false};
  const mod = (await entry.load()) as unknown as FontModule;
  const info = mod.getInfo();
  const normal = info.fonts.normal ?? Object.values(info.fonts)[0] ?? {};
  const available = Object.keys(normal).map(Number).filter((n) => !Number.isNaN(n));
  const weight = nearest(available, face.weight);
  const weights = Array.from(new Set([weight, ...extraWeights.map((w) => nearest(available, w))])).map(String);
  const first = normal[String(weight)] ?? {};
  const subsets = Object.keys(first).filter((s) => s === 'latin' || s === 'latin-ext');
  const {fontFamily, waitUntilDone} = mod.loadFont('normal', {weights, subsets: subsets.length ? subsets : undefined});
  await waitUntilDone();
  return {...face, weight, css: `"${fontFamily}", sans-serif`, found: true};
};

/**
 * Loads one role's face. `plan` is the server's decision for that role (absent only in Studio,
 * which then uses `google`); `srcUrl` is the resolved brand font file, if the face has one.
 */
export const loadFace = async (
  face: TypeFace,
  extraWeights: number[],
  source: 'bundled' | 'google',
  plan: FacePlan | undefined,
): Promise<LoadedFace> => {
  if (face.src) return loadBrandFile(face, plan?.src ?? face.src);
  if (source === 'bundled') {
    if (!plan) throw new Error(`font '${face.family}' has no bundled plan`);
    return loadBundled(face, plan);
  }
  return loadGoogle(face, extraWeights);
};

let ctx: CanvasRenderingContext2D | null = null;
const context = (): CanvasRenderingContext2D => {
  if (!ctx) {
    const c = document.createElement('canvas');
    const got = c.getContext('2d');
    if (!got) throw new Error('canvas 2d unavailable');
    ctx = got;
  }
  return ctx;
};

export const caseOf = (face: TypeFace, text: string): string => (face.uppercase ? text.toLocaleUpperCase('es') : text);

/** Advance width of one line, in px, as it will be drawn (case + letter spacing applied). */
export const measure = (face: LoadedFace, text: string, size: number, weight?: number): number => {
  const c = context();
  c.font = `${weight ?? face.weight} ${size}px ${face.css}`;
  const ls = (face.letter_spacing_em ?? 0) * size;
  (c as unknown as {letterSpacing: string}).letterSpacing = `${ls}px`;
  return c.measureText(caseOf(face, text)).width;
};

/**
 * Largest size ≤ max at which `text` fits `width` on ONE line; null when it would need less
 * than `min` (the caller then drops the element whole — a price is never cut).
 */
export const fitSize = (face: LoadedFace, text: string, width: number, max: number, min: number, weight?: number): number | null => {
  let size = max;
  for (let i = 0; i < 6; i++) {
    const w = measure(face, text, size, weight);
    if (w <= width) return Math.floor(size);
    size = Math.floor((size * width) / w) - 1;
    if (size < min) return null;
  }
  return size >= min ? size : null;
};

/** Px of ink a line has past its own width, on its worse side: the last stroke of a script face. */
export const overhang = (face: LoadedFace, text: string, size: number, weight?: number): number => {
  const width = measure(face, text, size, weight); // leaves the font set
  const m = context().measureText(caseOf(face, text));
  return Math.max(0, m.actualBoundingBoxLeft, m.actualBoundingBoxRight - width);
};

/**
 * How a line is inked, in px at `size`: from its baseline up and down (accents, descenders), and
 * the font's own box, which is what CSS centres in the line height.
 */
export const inkOf = (face: LoadedFace, text: string, size: number): {up: number; down: number; ascent: number; descent: number} => {
  const c = context();
  c.font = `${face.weight} ${size}px ${face.css}`;
  const m = c.measureText(caseOf(face, text));
  return {up: m.actualBoundingBoxAscent, down: m.actualBoundingBoxDescent, ascent: m.fontBoundingBoxAscent, descent: m.fontBoundingBoxDescent};
};

/** Letters as common in a description as in the language, and a code in capitals. */
const READ = {text: 'la crema de queso con pollo dorado y papas recien hechas', code: 'COPVESUYUSD'};
/** A plain face: the height of its small letters or capitals, and the advance of one, em. */
const PLAIN = {text: [0.5, 0.48], code: [0.7, 0.68]} as const;
const reads = new Map<string, number>();
/**
 * How large `face` reads next to a plain one drawn at the same size, never more than 1: the mean
 * of how tall and how wide its letters are. A condensed one reads as 0.86 of its size.
 */
export const readsAs = (face: LoadedFace, what: 'text' | 'code', weight?: number): number => {
  const key = `${face.css}|${weight ?? face.weight}|${what}|${face.uppercase && what === 'text' ? 'caps' : ''}`;
  const known = reads.get(key);
  if (known !== undefined) return known;
  const c = context();
  c.font = `${weight ?? face.weight} ${PROBE_PX}px ${face.css}`;
  (c as unknown as {letterSpacing: string}).letterSpacing = '0px';
  const caps = what === 'code';
  const tall = c.measureText(caps ? 'H' : 'x').actualBoundingBoxAscent / PROBE_PX;
  const wide = c.measureText(READ[what]).width / PROBE_PX / READ[what].length;
  const found = Math.min(1, Math.sqrt((tall / PLAIN[what][0]) * (wide / PLAIN[what][1])));
  const share = found > 0 ? found : 1;
  reads.set(key, share);
  return share;
};

const gaps = new Map<string, number>();
/** Rows of ink compared above and below each one: two curves meet on a slant too. */
const NEAR_ROWS = 6;
/** The least air between the ink of two figures side by side with no spacing, em. */
const gapOf = (face: LoadedFace, pair: string): number => {
  const font = `${face.weight} ${PROBE_PX}px ${face.css}`;
  const key = `${font}|${pair}`;
  const known = gaps.get(key);
  if (known !== undefined) return known;
  const [w, h] = [PROBE_PX * 3, PROBE_PX * 2];
  const canvas = document.createElement('canvas');
  [canvas.width, canvas.height] = [w, h];
  const c = canvas.getContext('2d', {willReadFrequently: true});
  if (!c) throw new Error('canvas 2d unavailable');
  c.font = font;
  const [first, second] = [pair[0]!, pair[1]!];
  const advance = c.measureText(pair).width - c.measureText(second).width;
  /** The last (or first) inked column of each row, from the origin of the letter. */
  const edge = (char: string, last: boolean): Array<number | null> => {
    c.clearRect(0, 0, w, h);
    c.fillText(char, PROBE_PX, PROBE_PX * 1.4);
    const {data} = c.getImageData(0, 0, w, h);
    return Array.from({length: h}, (_, y) => {
      for (let i = 0; i < w; i++) {
        const x = last ? w - 1 - i : i;
        if (data[(y * w + x) * 4 + 3]! > 100) return x + (last ? 1 : 0) - PROBE_PX;
      }
      return null;
    });
  };
  const [right, left] = [edge(first, true), edge(second, false)];
  let least = Infinity;
  right.forEach((r, y) => {
    if (r === null) return;
    for (let near = Math.max(0, y - NEAR_ROWS); near <= Math.min(h - 1, y + NEAR_ROWS); near++) if (left[near] !== null) least = Math.min(least, advance + left[near]! - r);
  });
  const gap = Number.isFinite(least) ? least / PROBE_PX : 1;
  gaps.set(key, gap);
  return gap;
};

/** The letter spacing `text` needs, em, so that no two figures side by side are nearer than `air`. */
export const openSpacing = (face: LoadedFace, text: string, air: number): number =>
  Math.max(-1, ...[...text].slice(1).flatMap((char, i) => (/\d/.test(char) && /\d/.test(text[i]!) ? [air - gapOf(face, text[i]! + char)] : [])));

/** Letters a Spanish title may use: one built with overlapping pieces is enough. */
const OUTLINE_PROBE = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzÁÉÍÓÚÜÑáéíóúüñ0123456789¡!¿?';
/** Common letters in a row: in a handwritten face each one runs into the next. */
const JOINED_PROBE = 'anemona';
const PROBE_PX = 200;
const PROBE_STROKE = 4;
/** Deeper than this in the filled letters, a pixel of the contour is a line inside them. */
const PROBE_DEPTH = PROBE_STROKE / 2 + 2;
/** Fewer px than this is antialiasing. */
const PROBE_LEAST = 24;
const seamed = new Map<string, boolean>();

/**
 * Whether `text`, whole when it is filled, shows lines inside when it is drawn with its contour:
 * where the pieces of a letter overlap (variable fonts) or a letter runs into the next one
 * (handwritten faces, tight spacing). Asked of the drawn pixels, so it also answers for a brand's
 * own file.
 */
const showsSeams = (face: LoadedFace, text: string): boolean => {
  const font = `${face.weight} ${PROBE_PX}px ${face.css}`;
  const spacing = `${(face.letter_spacing_em ?? 0) * PROBE_PX}px`;
  const key = `${font}|${spacing}|${text}`;
  const known = seamed.get(key);
  if (known !== undefined) return known;
  const canvas = document.createElement('canvas');
  const [w, h] = [(canvas.width = Math.ceil(measure({...face, uppercase: false}, text, PROBE_PX)) + PROBE_PX), (canvas.height = PROBE_PX * 2)];
  const c = canvas.getContext('2d', {willReadFrequently: true});
  if (!c) throw new Error('canvas 2d unavailable');
  c.font = font;
  (c as unknown as {letterSpacing: string}).letterSpacing = spacing;
  c.lineWidth = PROBE_STROKE;
  c.lineJoin = 'round';
  const alphaOf = (draw: () => void): Uint8ClampedArray => {
    c.clearRect(0, 0, w, h);
    draw();
    return c.getImageData(0, 0, w, h).data;
  };
  const at = [PROBE_PX * 0.3, PROBE_PX * 1.4] as const;
  const fill = alphaOf(() => c.fillText(text, ...at));
  const line = alphaOf(() => c.strokeText(text, ...at));
  const solid = (x: number, y: number) => fill[(y * w + x) * 4 + 3]! > 200;
  let inside = 0;
  for (let y = PROBE_DEPTH; y < h - PROBE_DEPTH && inside < PROBE_LEAST; y++)
    for (let x = PROBE_DEPTH; x < w - PROBE_DEPTH; x++) {
      if (line[(y * w + x) * 4 + 3]! < 128 || !solid(x, y)) continue;
      let deep = true;
      for (let dy = -PROBE_DEPTH; deep && dy <= PROBE_DEPTH; dy++) for (let dx = -PROBE_DEPTH; deep && dx <= PROBE_DEPTH; dx++) deep = solid(x + dx, y + dy);
      if (deep) inside++;
    }
  seamed.set(key, inside >= PROBE_LEAST);
  return inside >= PROBE_LEAST;
};

/** Whether a line drawn with its contour would show seams. A face with many such letters, or whose
 * letters join, is never outlined, so a business does not see one title filled and the next not. */
export const seamsIn = (face: LoadedFace, line: string): boolean =>
  showsSeams(face, JOINED_PROBE) || [...OUTLINE_PROBE].filter((char) => showsSeams(face, char)).length > 2 || showsSeams(face, caseOf(face, line));

const GLYPH_BOX = 40;
let probe: CanvasRenderingContext2D | null = null;
const glyphPixels = (char: string, font: string): Uint8ClampedArray => {
  if (!probe) {
    const c = document.createElement('canvas');
    c.width = c.height = GLYPH_BOX * 2;
    const got = c.getContext('2d', {willReadFrequently: true});
    if (!got) throw new Error('canvas 2d unavailable');
    probe = got;
  }
  probe.clearRect(0, 0, GLYPH_BOX * 2, GLYPH_BOX * 2);
  probe.font = font;
  probe.fillText(char, 10, GLYPH_BOX * 1.5);
  return probe.getImageData(0, 0, GLYPH_BOX * 2, GLYPH_BOX * 2).data;
};

/**
 * The characters of `text` that `family` does not have, so a font of the image draws them: they
 * come out identical with and without the family. (`document.fonts.check` only knows the declared
 * unicode range, not what the file holds.)
 */
export const outsideFace = (family: string, weight: string, text: string): string[] => {
  const segments = new Intl.Segmenter('es', {granularity: 'grapheme'}).segment(text);
  const chars = new Set([...segments].map((s) => s.segment).filter((c) => c.trim() !== ''));
  return [...chars].filter((char) => {
    const own = glyphPixels(char, `${weight} ${GLYPH_BOX}px ${family}`);
    const other = glyphPixels(char, `${weight} ${GLYPH_BOX}px sans-serif`);
    return own.every((v, i) => v === other[i]);
  });
};
