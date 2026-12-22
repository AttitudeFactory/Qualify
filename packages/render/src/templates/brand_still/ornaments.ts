// The ornaments the engine itself prints (ribbon separators, sparkle) as vectors, in em, y down
// from the baseline. No brand font has them, so as text they came from whatever font the machine
// had: a thinner star on the server than where the piece was designed. No React here, so
// `node --test` can load it.

export type Ornament = {
  /** Advance width, em: the room the ornament takes in a line of text. */
  advance: number;
  /** SVG path data in em units. */
  path: string;
};

const n = (v: number): string => String(Math.round(v * 1e4) / 1e4);
type Point = [number, number];

/** Four points with blunt tips joined by one concave curve each. */
const fourPointStar = (cx: number, cy: number, r: number, tip: number, waist: number): string => {
  // the curve goes from one tip to the next through (waist, waist), so its control point is c
  const c = (4 * waist - r - tip) / 2;
  const turn = ([x, y]: Point, quarter: number): Point =>
    quarter === 0 ? [x, y] : quarter === 1 ? [-y, x] : quarter === 2 ? [-x, -y] : [y, -x];
  const at = (p: Point): string => `${n(cx + p[0])} ${n(cy + p[1])}`;
  const sides = [0, 1, 2, 3].map(
    (q) => `${q === 0 ? 'M' : 'L'}${at(turn([tip, -r], q))}Q${at(turn([c, -c], q))} ${at(turn([r, -tip], q))}`,
  );
  return `${sides.join('')}Z`;
};

/** Eight spokes, slightly wider at the end. */
const asterisk = (cx: number, cy: number, r: number, inner: number, outer: number): string =>
  Array.from({length: 8}, (_, i) => {
    const a = (i * Math.PI) / 4;
    const at = (x: number, y: number): string =>
      `${n(cx + x * Math.cos(a) - y * Math.sin(a))} ${n(cy + x * Math.sin(a) + y * Math.cos(a))}`;
    return `M${at(0, -inner)}L${at(r, -outer)}L${at(r, outer)}L${at(0, inner)}Z`;
  }).join('');

/** A regular five-point star. */
const fivePointStar = (cx: number, cy: number, r: number): string =>
  `M${Array.from({length: 10}, (_, i) => {
    const a = (i * Math.PI) / 5 - Math.PI / 2;
    const d = i % 2 ? r * 0.382 : r;
    return `${n(cx + d * Math.cos(a))} ${n(cy + d * Math.sin(a))}`;
  }).join('L')}Z`;

export const ORNAMENTS: Record<string, Ornament> = {
  '✦': {advance: 0.793, path: fourPointStar(0.397, -0.346, 0.3735, 0.0205, 0.145)},
  '✳': {advance: 0.749, path: asterisk(0.3745, -0.347, 0.3633, 0.029, 0.0385)},
  '★': {advance: 1, path: fivePointStar(0.5, -0.341, 0.518)},
};

/** A line cut into text runs and ornaments, in order. */
export const splitOrnaments = (text: string): Array<{text: string} | {ornament: Ornament}> => {
  const out: Array<{text: string} | {ornament: Ornament}> = [];
  let run = '';
  for (const ch of text) {
    const ornament = Object.hasOwn(ORNAMENTS, ch) ? ORNAMENTS[ch] : undefined;
    if (!ornament) {
      run += ch;
      continue;
    }
    if (run) out.push({text: run});
    run = '';
    out.push({ornament});
  }
  if (run) out.push({text: run});
  return out;
};
