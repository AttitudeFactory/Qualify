// Colour arithmetic of the measured layout (layout.ts), with no import at all, so `node --test`
// can load it (server/brand-still.test.mjs).

export type VeilRow = {at: number; rgb: Rgb; alpha: number};
export type Rgb = [number, number, number];
export const parseHex = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb;
export const luminance = (rgb: Rgb): number => {
  const [r, g, b] = rgb.map((v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as Rgb;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
export const contrastOf = (a: number, b: number): number => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);

/** The veil at `y` (0-1 of the canvas), interpolated premultiplied as a CSS gradient is. */
export const veilAt = (rows: VeilRow[], y: number): {rgb: Rgb; alpha: number} => {
  if (!rows.length) return {rgb: [0, 0, 0], alpha: 0};
  const sorted = [...rows].sort((a, b) => a.at - b.at);
  const after = sorted.findIndex((r) => r.at >= y);
  if (after === 0) return {rgb: sorted[0]!.rgb, alpha: sorted[0]!.alpha};
  if (after < 0) return {rgb: sorted.at(-1)!.rgb, alpha: sorted.at(-1)!.alpha};
  const [a, b] = [sorted[after - 1]!, sorted[after]!];
  const t = b.at === a.at ? 1 : (y - a.at) / (b.at - a.at);
  const alpha = a.alpha + (b.alpha - a.alpha) * t;
  const mix = (i: 0 | 1 | 2) => (alpha === 0 ? 0 : (a.rgb[i] * a.alpha * (1 - t) + b.rgb[i] * b.alpha * t) / alpha);
  return {rgb: [mix(0), mix(1), mix(2)], alpha};
};

/** What `veil` leaves of a black and of a white photo: the two extremes a text can have behind. */
export const overWhiteAndBlack = (veil: {rgb: Rgb; alpha: number}): Rgb[] =>
  [0, 255].map((photo) => veil.rgb.map((v) => v * veil.alpha + photo * (1 - veil.alpha)) as Rgb);

/** Least contrast of `ink` over a photo under `veil`, for a white and for a black photo there. */
export const worstContrast = (ink: Rgb, veil: {rgb: Rgb; alpha: number}): number => leastContrast(ink, overWhiteAndBlack(veil));

/**
 * The first of `candidates` (hex) that a transparent logo can be read on: at least 85 % of its
 * pixels keep contrast 2 with it; when none does, the one that keeps the most.
 */
export const backingFor = (pixels: Rgb[], candidates: string[]): string => {
  const lums = pixels.map(luminance);
  let best = {share: -1, hex: candidates[0]!};
  for (const hex of candidates) {
    const ground = luminance(parseHex(hex));
    const share = lums.length ? lums.filter((l) => contrastOf(l, ground) >= 2).length / lums.length : 1;
    if (share >= 0.85) return hex;
    if (share > best.share) best = {share, hex};
  }
  return best.hex;
};

/** Every tone a text on the canvas can have behind: the base tones, alone and under the pattern. */
export const canvasTones = (bases: Rgb[], layers: Array<{rgb: Rgb; alpha: number}>): Rgb[] =>
  layers.reduce((tones, layer) => [...tones, ...tones.map((t) => t.map((v, i) => layer.rgb[i as 0 | 1 | 2] * layer.alpha + v * (1 - layer.alpha)) as Rgb)], bases);

/** Least contrast of `ink` with any of `grounds`. */
export const leastContrast = (ink: Rgb, grounds: Rgb[]): number => Math.min(...grounds.map((g) => contrastOf(luminance(ink), luminance(g))));


/** How far a colour is from grey, 0-1. */
const chroma = (rgb: Rgb): number => (Math.max(...rgb) - Math.min(...rgb)) / 255;
/** Less than this, a tone is a neutral one: what it is mixed with does not fade. */
const COLOURED = 0.08;
/**
 * Whether a light of `alt` in the middle of `ground` is seen as a smudge behind the texts: it is
 * darker and clearly greyer than the ground, or the two hues meet in a grey.
 */
export const smudges = (ground: Rgb, alt: Rgb): boolean => {
  if (chroma(ground) < COLOURED) return false;
  if (luminance(alt) < luminance(ground) && chroma(alt) < 0.8 * chroma(ground)) return true;
  const least = Math.min(chroma(ground), chroma(alt));
  return least >= COLOURED && chroma(ground.map((v, i) => (v + alt[i]!) / 2) as Rgb) < 0.6 * least;
};
