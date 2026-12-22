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
