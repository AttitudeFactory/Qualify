// Where a text is really inked: each letter with its accent or its tail, and the shape behind it
// (a tag, a banner, a band, a seal), as convex polygons in px of the page (m-25382003). One rule reads
// them: no text lies on another. The stack spaces its lines with it and the report measures it.
import {drawnText} from './media';

export type Point = [x: number, y: number];
export type Polygon = Point[];
/** Something a reader sees as one text: a whole item, or one line of a title. */
export type Inked = {name: string; el: HTMLElement; shapes: Polygon[]};

/** Every transform from the element up: its scale and its turn, in radians. */
const turned = (el: Element): {scale: number; turn: number} => {
  let [scale, turn] = [1, 0];
  for (let at: Element | null = el; at; at = at.parentElement) {
    const css = getComputedStyle(at).transform;
    if (!css || css === 'none') continue;
    const m = new DOMMatrixReadOnly(css);
    scale *= Math.hypot(m.a, m.b);
    turn += Math.atan2(m.b, m.a);
  }
  return {scale, turn};
};

const placed = (points: Point[], [cx, cy]: Point, turn: number): Polygon => points.map(([x, y]) => [cx + x * Math.cos(turn) - y * Math.sin(turn), cy + x * Math.sin(turn) + y * Math.cos(turn)]);
const centre = (r: DOMRect): Point => [(r.left + r.right) / 2, (r.top + r.bottom) / 2];

/** The drawn shape of an element with a ground: its box, or its ellipse, turned as it is.
 * `data-ring` = how far a seal's ring reaches around it, px. */
const groundShape = (el: HTMLElement): Polygon => {
  const {scale, turn} = turned(el);
  const ring = Number(el.dataset.ring ?? 0);
  const [w, h] = [(el.offsetWidth / 2 + ring) * scale, (el.offsetHeight / 2 + ring) * scale];
  const round = getComputedStyle(el).borderTopLeftRadius === '50%';
  const points: Point[] = round ? Array.from({length: 36}, (_, i) => [w * Math.cos((i * Math.PI) / 18), h * Math.sin((i * Math.PI) / 18)]) : [[-w, -h], [w, -h], [w, h], [-w, h]];
  return placed(points, centre(el.getBoundingClientRect()), turn);
};

const painted = (el: Element): boolean => {
  const m = getComputedStyle(el).backgroundColor.match(/[\d.]+/g)?.map(Number);
  return !!m && m.length >= 3 && (m[3] ?? 1) > 0.05;
};
const lined = (el: Element): boolean => parseFloat(getComputedStyle(el).borderBottomWidth) > 0;
/** The nearest shape painted behind a text, inside `root`; with `lines`, one drawn around it too. */
export const groundOf = (parent: Element, root: Element, lines = false): HTMLElement | undefined => {
  for (let el: Element | null = parent; el; el = el === root ? null : el.parentElement) if (painted(el) || (lines && lined(el))) return el as HTMLElement;
  return undefined;
};

let pen: CanvasRenderingContext2D | null = null;
/** The box of the ink of each letter of the text nodes `wanted` lets through. */
export const lettersOf = (el: HTMLElement, wanted: (parent: Element) => boolean): Array<{shape: Polygon; parent: Element}> => {
  pen ??= document.createElement('canvas').getContext('2d')!;
  const letters: Array<{shape: Polygon; parent: Element}> = [];
  for (const {node, parent} of drawnText(el)) {
    if (!wanted(parent)) continue;
    const css = getComputedStyle(parent);
    const {scale, turn} = turned(parent);
    pen.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
    const range = document.createRange();
    const text = node.textContent ?? '';
    let at = 0;
    for (const char of text) {
      range.setStart(node, at);
      range.setEnd(node, (at += char.length));
      const rect = range.getClientRects()[0];
      if (!char.trim() || !rect || rect.width < 0.5) continue;
      const m = pen.measureText(css.textTransform === 'uppercase' ? char.toLocaleUpperCase('es') : char);
      const left = -(m.width + (parseFloat(css.letterSpacing) || 0)) / 2;
      const base = (m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2;
      const box = [left - m.actualBoundingBoxLeft, base - m.actualBoundingBoxAscent, left + m.actualBoundingBoxRight, base + m.actualBoundingBoxDescent].map((v) => v * scale) as [number, number, number, number];
      letters.push({parent, shape: placed([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]], centre(rect), turn)});
    }
  }
  return letters;
};

/** The letters of a text, or the ground behind them: a letter with a ground is inside it. */
const shapesOf = (el: HTMLElement): Polygon[] => {
  const grounds = new Set<HTMLElement>();
  const letters = lettersOf(el, (parent) => {
    const ground = groundOf(parent, el, true);
    if (ground) grounds.add(ground);
    return !ground;
  });
  return [...[...grounds].map(groundShape), ...letters.map((l) => l.shape)];
};

/** Every text of `root` in the order it is drawn: items, titles line by line. */
export const inkedTexts = (root: HTMLElement): Inked[] =>
  [...root.querySelectorAll<HTMLElement>('[data-part="text"]')].flatMap((part) => {
    const name = part.dataset.item ?? 'text';
    const lines = [...part.querySelectorAll<HTMLElement>('[data-line]')];
    const own = lines.length ? lines.map((el, i) => ({name: `${name} line ${i + 1}`, el})) : [{name, el: part}];
    return own.map((t) => ({...t, shapes: shapesOf(t.el)})).filter((t) => t.shapes.length > 0);
  });

/** Lowest (`side` 1) or highest (-1) point of a convex polygon at `x`. */
const edgeAt = (p: Polygon, x: number, side: 1 | -1): number => {
  let best = -Infinity;
  p.forEach(([ax, ay], i) => {
    const [bx, by] = p[(i + 1) % p.length]!;
    if (x < Math.min(ax, bx) - 1e-6 || x > Math.max(ax, bx) + 1e-6) return;
    const ys = Math.abs(bx - ax) < 1e-6 ? [ay, by] : [ay + ((by - ay) * (x - ax)) / (bx - ax)];
    for (const y of ys) best = Math.max(best, y * side);
  });
  return best * side;
};
const span = (p: Polygon): [number, number] => [Math.min(...p.map((q) => q[0])), Math.max(...p.map((q) => q[0]))];

/** How far `below` has to go down to leave `air` px under `above`; 0 when it already does. */
export const dropNeeded = (above: Polygon[], below: Polygon[], air: number): number => {
  let drop = 0;
  for (const a of above)
    for (const b of below) {
      const [[a0, a1], [b0, b1]] = [span(a), span(b)];
      const [from, to] = [Math.max(a0, b0), Math.min(a1, b1)];
      if (from >= to) continue;
      // both edges are straight between corners: the worst place is at one of them
      for (const x of [from, to, ...[...a, ...b].map((q) => q[0]).filter((v) => v > from && v < to)]) drop = Math.max(drop, edgeAt(a, x, 1) + air - edgeAt(b, x, -1));
    }
  return drop;
};

/** How deep two convex polygons lie on each other, px (0 = apart): separating axes. */
export const overlapOf = (a: Polygon, b: Polygon): number => {
  let least = Infinity;
  for (const p of [a, b])
    for (let i = 0; i < p.length; i++) {
      const [[ax, ay], [bx, by]] = [p[i]!, p[(i + 1) % p.length]!];
      const len = Math.hypot(bx - ax, by - ay);
      if (len < 1e-6) continue;
      const [nx, ny] = [(by - ay) / len, (ax - bx) / len];
      const reach = (q: Polygon) => q.map(([x, y]) => x * nx + y * ny);
      const [ra, rb] = [reach(a), reach(b)];
      least = Math.min(least, Math.max(...ra) - Math.min(...rb), Math.max(...rb) - Math.min(...ra));
      if (least <= 0) return 0;
    }
  return least;
};
