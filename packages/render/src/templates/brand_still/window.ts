// Where a cut-out product goes (m-25382003): whole, as large as it can be, inside the part of its
// window that is seen. The window may run off the canvas and may have a seal on a corner; the
// product is placed by its own silhouette, so a chair or a bottle fills a disc better than its box.
import type {Point} from './ink';

/** What a cut-out draws: the box of its opaque part (shares of the image) and points of it (shares
 * of that box): all of its outer edge and some inside, so that nothing fits unseen in its middle.
 * `aspect` = width / height of that box, in px. */
export type Silhouette = {bounds: [x: number, y: number, w: number, h: number]; aspect: number; points: Point[]};
export type Rect = {x: number; y: number; w: number; h: number};

/** Alpha from which something is there: the same the report uses. */
export const SOLID_ALPHA = 64;

/** Every how many cells a point inside is looked at. */
const INNER = 6;
/** The points of a grid of cells that say where its solid part is. */
const pointsOf = (w: number, h: number, solid: (x: number, y: number) => boolean): Point[] => {
  const seen = new Map<number, Point>();
  const add = (x: number, y: number) => seen.set(y * (w + 1) + x, [x, y]);
  const cell = (x: number, y: number) => {
    for (const [dx, dy] of [[0, 0], [1, 0], [0, 1], [1, 1]] as const) add(x + dx, y + dy);
  };
  const ends = (n: number, at: (i: number) => boolean): number[] => {
    let [first, last] = [-1, -1];
    for (let i = 0; i < n; i++) if (at(i)) [first, last] = [first < 0 ? i : first, i];
    return first < 0 ? [] : [first, last];
  };
  for (let y = 0; y < h; y++) for (const x of ends(w, (i) => solid(i, y))) cell(x, y);
  for (let x = 0; x < w; x++) for (const y of ends(h, (i) => solid(x, i))) cell(x, y);
  for (let y = 0; y < h; y += INNER) for (let x = 0; x < w; x += INNER) if (solid(x, y)) add(x, y);
  return [...seen.values()];
};
const boundsOf = (points: Point[]): [x: number, y: number, w: number, h: number] => {
  const [xs, ys] = [points.map((p) => p[0]), points.map((p) => p[1])];
  const [x, y] = [Math.min(...xs), Math.min(...ys)];
  return [x, y, Math.max(...xs) - x, Math.max(...ys) - y];
};

export const silhouetteOf = ({data, w, h, aspect}: {data: Uint8ClampedArray; w: number; h: number; aspect: number}): Silhouette | null => {
  const points = pointsOf(w, h, (x, y) => data[(y * w + x) * 4 + 3]! > SOLID_ALPHA);
  if (!points.length) return null;
  const [x0, y0, bw, bh] = boundsOf(points);
  return {bounds: [x0 / w, y0 / h, bw / w, bh / h], aspect: (aspect * bw * h) / (w * bh), points: points.map(([x, y]) => [(x - x0) / bw, (y - y0) / bh])};
};

/** What a logo draws, in shares of its file: the box of it, and the smallest circle around it, its
 * radius in widths of the file. `ground` = the flat colour an opaque file has around it; `most` = the
 * widest the whole file is drawn, px. */
export type LogoInk = {bounds: [x: number, y: number, w: number, h: number]; aspect: number; circle: {x: number; y: number; r: number}; ground: [number, number, number] | null; most: number};
/** How far a tone may be from the corners of an opaque file and still be its empty margin. */
const SAME_TONE = 14;
/** The ink of a logo without the empty margin of its file: what is see-through and, on a badge,
 * which takes that colour, the flat ground of an opaque one. Straight on the canvas that ground is
 * seen, so there it is part of the drawing. */
export const logoInkOf = ({data, w, h, aspect}: {data: Uint8ClampedArray; w: number; h: number; aspect: number}, badged: boolean, most = Infinity): LogoInk | null => {
  const solid = (i: number) => data[i * 4 + 3]! > SOLID_ALPHA;
  const like = (i: number) => [0, 1, 2].every((c) => Math.abs(data[c]! - data[i * 4 + c]!) <= SAME_TONE);
  const inked = (test: (i: number) => boolean) => pointsOf(w, h, (x, y) => test(y * w + x));
  const flat = badged && [0, w - 1, (h - 1) * w, h * w - 1].every((i) => solid(i) && like(i));
  const trimmed = flat ? inked((i) => solid(i) && !like(i)) : [];
  const points = trimmed.length ? trimmed : inked(solid);
  const ground: LogoInk['ground'] = trimmed.length ? [data[0]!, data[1]!, data[2]!] : null;
  if (!points.length) return null;
  const [x0, y0, bw, bh] = boundsOf(points);
  // Badoiu and Clarkson: each step moves the centre towards the farthest point, less every time
  const tall = w / (h * aspect); // px of the file a row takes for each one of a column
  let [cx, cy] = [x0 + bw / 2, (y0 + bh / 2) * tall];
  const farthest = () => points.reduce((far, [x, y]) => (Math.hypot(x - cx, y * tall - cy) > Math.hypot(far[0] - cx, far[1] * tall - cy) ? [x, y] : far), points[0]!);
  for (let i = 1; i <= 200; i++) {
    const [x, y] = farthest();
    [cx, cy] = [cx + (x - cx) / (i + 1), cy + (y * tall - cy) / (i + 1)];
  }
  const [x, y] = farthest();
  return {bounds: [x0 / w, y0 / h, bw / w, bh / h], aspect: (aspect * bw * h) / (w * bh), circle: {x: cx / w, y: cy / tall / h, r: Math.hypot(x - cx, y * tall - cy) / w}, ground, most};
};

export const inPolygon = (x: number, y: number, poly: Array<[number, number]>): boolean => {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]!;
    const [xj, yj] = poly[j]!;
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};

const CELLS = 96;
/** The silhouette of a photo cut by polygons, in shares of the photo. */
export const silhouetteOfPolygons = (polys: Point[][], [pw, ph]: [number, number]): Silhouette => {
  const [x0, y0, w, h] = boundsOf(polys.flat());
  const [bw, bh] = [Math.max(w, 1e-3), Math.max(h, 1e-3)];
  const inside = (x: number, y: number) => polys.some((poly) => inPolygon(x0 + ((x + 0.5) / CELLS) * bw, y0 + ((y + 0.5) / CELLS) * bh, poly));
  const corners = polys.flat().map(([x, y]): Point => [(x - x0) / bw, (y - y0) / bh]);
  return {bounds: [x0, y0, bw, bh], aspect: (bw * pw) / (bh * ph), points: [...corners, ...pointsOf(CELLS, CELLS, inside).map(([x, y]): Point => [x / CELLS, y / CELLS])]};
};

/** Whether (x, y) is inside a box with rounded corners, [horizontal, vertical] px each, clockwise
 * from the top left. */
export const inRounded = ([x, y]: Point, box: Rect, radii: Array<[number, number]>): boolean => {
  const [u, v] = [x - box.x, y - box.y];
  if (u < 0 || v < 0 || u > box.w || v > box.h) return false;
  const near: Point[] = [[u, v], [box.w - u, v], [box.w - u, box.h - v], [u, box.h - v]];
  return radii.every(([rx, ry], i) => {
    const [dx, dy] = near[i]!;
    return rx <= 0 || ry <= 0 || dx >= rx || dy >= ry || ((rx - dx) / rx) ** 2 + ((ry - dy) / ry) ** 2 <= 1;
  });
};

const PLACES = 21;
const STEPS = 12;
/** The largest box in `area` whose silhouette is all `inside`, as near its centre as it can. */
export const fitWhole = (shape: Silhouette, area: Rect, inside: (p: Point) => boolean): Rect | null => {
  const middle: Point = [area.x + area.w / 2, area.y + area.h / 2];
  const at = (from: number, size: number, i: number) => from + (size * i) / (PLACES - 1);
  const centres = Array.from({length: PLACES * PLACES}, (_, i): Point => [at(area.x, area.w, i % PLACES), at(area.y, area.h, Math.floor(i / PLACES))]);
  const far = ([x, y]: Point) => (x - middle[0]) ** 2 + (y - middle[1]) ** 2;
  centres.sort((a, b) => far(a) - far(b));
  const placeAt = (h: number): Rect | null => {
    const w = h * shape.aspect;
    const centre = centres.find(([cx, cy]) => shape.points.every(([u, v]) => inside([cx + (u - 0.5) * w, cy + (v - 0.5) * h])));
    return centre ? {x: centre[0] - w / 2, y: centre[1] - h / 2, w, h} : null;
  };
  let [low, high] = [0, Math.min(area.h, area.w / shape.aspect)];
  let best = placeAt(high);
  if (best) return best;
  for (let i = 0; i < STEPS; i++) {
    const h = (low + high) / 2;
    const found = placeAt(h);
    if (found) [best, low] = [found, h];
    else high = h;
  }
  return best;
};
