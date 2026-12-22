// Where a cut-out product goes (m-25382003): whole, as large as it can be, inside the part of its
// window that is seen. The window may run off the canvas and may have a seal on a corner; the
// product is placed by its own silhouette, so a chair or a bottle fills a disc better than its box.
import type {Point} from './ink';

/** What a cut-out draws: the box of its opaque part (shares of the image) and its outer edge
 * (shares of that box). `aspect` = width / height of that box, in px. */
export type Silhouette = {bounds: [x: number, y: number, w: number, h: number]; aspect: number; edge: Point[]};
export type Rect = {x: number; y: number; w: number; h: number};

/** Alpha from which something is there: the same the report uses. */
export const SOLID_ALPHA = 64;

export const silhouetteOf = ({data, w, h, aspect}: {data: Uint8ClampedArray; w: number; h: number; aspect: number}): Silhouette | null => {
  const solid = (x: number, y: number) => data[(y * w + x) * 4 + 3]! > SOLID_ALPHA;
  const corners: Point[] = [];
  const cell = (x: number, y: number) => corners.push([x, y], [x + 1, y], [x, y + 1], [x + 1, y + 1]);
  const ends = (n: number, at: (i: number) => boolean): [number, number] | null => {
    let [first, last] = [-1, -1];
    for (let i = 0; i < n; i++) if (at(i)) [first, last] = [first < 0 ? i : first, i];
    return first < 0 ? null : [first, last];
  };
  for (let y = 0; y < h; y++) ends(w, (x) => solid(x, y))?.forEach((x) => cell(x, y));
  for (let x = 0; x < w; x++) ends(h, (y) => solid(x, y))?.forEach((y) => cell(x, y));
  if (!corners.length) return null;
  const [x0, x1] = [Math.min(...corners.map((p) => p[0])), Math.max(...corners.map((p) => p[0]))];
  const [y0, y1] = [Math.min(...corners.map((p) => p[1])), Math.max(...corners.map((p) => p[1]))];
  const [bw, bh] = [x1 - x0, y1 - y0];
  const unique = new Map(corners.map(([x, y]) => [`${x},${y}`, [(x - x0) / bw, (y - y0) / bh] as Point]));
  return {bounds: [x0 / w, y0 / h, bw / w, bh / h], aspect: (aspect * bw * h) / (w * bh), edge: [...unique.values()]};
};

/** The silhouette of a photo cut by polygons, in shares of the photo. */
export const silhouetteOfPolygons = (polys: Point[][], [pw, ph]: [number, number]): Silhouette => {
  const all = polys.flat();
  const [x0, y0] = [Math.min(...all.map((p) => p[0])), Math.min(...all.map((p) => p[1]))];
  const bw = Math.max(Math.max(...all.map((p) => p[0])) - x0, 1e-3);
  const bh = Math.max(Math.max(...all.map((p) => p[1])) - y0, 1e-3);
  return {bounds: [x0, y0, bw, bh], aspect: (bw * pw) / (bh * ph), edge: all.map(([x, y]) => [(x - x0) / bw, (y - y0) / bh])};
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
    const centre = centres.find(([cx, cy]) => shape.edge.every(([u, v]) => inside([cx + (u - 0.5) * w, cy + (v - 0.5) * h])));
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
