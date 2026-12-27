// Where a free design drew the price, and two more drawings of the same design that tell whether
// it is seen (CONTRACT «free_still», `measure`). Everything runs in THIS page, over a document
// that runs nothing: the frame keeps its sandbox without `allow-scripts`.
//
// - no `view`: the design as it is, plus the rectangle of each character of the price and of every
//   other figure.
// - `without`: the same design with the price invisible. What changes between the two is what is
//   seen of the price: nothing where a photo covers it, or where it has the colour of what is
//   behind it.
// - `alone`: only the price, in black over white, with nothing that cuts or fades it: the ink that
//   should be seen.
// Python compares the three (`qualify_creative/render/free_still.py`).

/** The console line the service reads (server/free-still.mjs `measureOf`). */
export const MEASURE_PREFIX = 'FREESTILL_MEASURE ';

export type View = 'without' | 'alone';
type Box = [number, number, number, number];
/** Digits written one after another. */
export type Figure = {
  box: Box;
  /** the width of its widest digit */
  digit: number;
  /** which text of the document it is in: two figures of one text are of the same sentence or fact */
  text: number;
  /** the row of that text it is in */
  line: Box;
  /** a word or a symbol is drawn before it, in its own row, and after the price */
  led: boolean;
  /** a word or a unit is drawn right after it, in its own row: «300 g», the «2» of «2 x 1» */
  trailed: boolean;
};
export type Measure = {
  /** the price could not be hidden or set alone without moving it, so the drawings do not compare */
  moved: boolean;
  /** one list per time the price is written: a box per character, null where nothing is laid out */
  prices: (Box | null)[][];
  /** without `view`: every figure drawn that is not of the price */
  figures?: Figure[];
  /** `alone`: whether each price is drawn in a mirror or upside down */
  turned?: boolean[];
};

const SVG = 'http://www.w3.org/2000/svg';
/** What an ancestor may do to cut or fade the price, and what undoes it. */
const UNCUT: [string, string][] = [
  ['opacity', '1'],
  ['mix-blend-mode', 'normal'],
  ['mask', 'none'],
  ['clip-path', 'none'],
  ['overflow', 'visible'],
  ['text-shadow', 'none'],
];
const force = (el: Element, name: string, value: string): void => (el as HTMLElement | SVGElement).style.setProperty(name, value, 'important');

const boxOf = (r: DOMRect): Box => [r.left, r.top, r.right, r.bottom];
const middle = (box: Box): number => (box[0] + box[2]) / 2;

const occurrences = (doc: Document, text: string): Range[] => {
  if (text === '') return [];
  const walker = doc.createTreeWalker(doc.body, 4 /* NodeFilter.SHOW_TEXT */);
  const found: Range[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const data = node.nodeValue ?? '';
    for (let at = data.indexOf(text); at >= 0; at = data.indexOf(text, at + text.length)) {
      const range = doc.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + text.length);
      found.push(range);
    }
  }
  return found;
};

const boxes = (range: Range): (Box | null)[] => {
  const node = range.startContainer;
  const one = range.cloneRange();
  let at = range.startOffset;
  return [...range.toString()].map((char) => {
    one.setStart(node, at);
    one.setEnd(node, (at += char.length));
    const r = one.getBoundingClientRect();
    return r.width > 0 && r.height > 0 ? boxOf(r) : null;
  });
};

/** What does not tell a figure from the one before it: spaces, points, other digits, and the letters
 * and bars that pass for a digit. */
const UNLED = /^[\s\p{N}.,'’·•∙⋅‚…oOlI|]*$/u;
/** What may be the first character of a unit or a word. */
const WORD = /^[\p{L}×%°]/u;
/** Of the height of a figure: a character smaller than this beside it is not read. */
const READ = 0.25;

/** One character that is read, and whether it starts a word. */
type Said = {box: Box; starts: boolean};

/** Whether two characters are drawn in one row, whatever text each one is in. */
const sameRow = (a: Box, b: Box): boolean =>
  Math.min(a[3], b[3]) - Math.max(a[1], b[1]) >= Math.min(a[3] - a[1], b[3] - b[1]) / 2;

/** Every figure outside the price: the model writes no digit, so they are of other facts. */
const otherFigures = (doc: Document, prices: Range[]): Figure[] => {
  const walker = doc.createTreeWalker(doc.body, 4 /* NodeFilter.SHOW_TEXT */);
  const found: Omit<Figure, 'led' | 'trailed'>[] = [];
  const said: Said[] = [];
  const range = doc.createRange();
  const drawn = (node: Node, text: string, start: number): (Box | null)[] => {
    let at = start;
    return [...text].map((char) => {
      range.setStart(node, at);
      range.setEnd(node, (at += char.length));
      const r = range.getBoundingClientRect();
      return r.width > 0 && r.height > 0 ? boxOf(r) : null;
    });
  };
  for (let node = walker.nextNode(), text = 0; node; node = walker.nextNode(), text++) {
    const data = node.nodeValue ?? '';
    const mine = prices.filter(({startContainer}) => startContainer === node);
    // the price is blanked, and every place in the text stays the same
    const rest = mine.reduce((s, {startOffset: a, endOffset: b}) => s.slice(0, a) + ' '.repeat(b - a) + s.slice(b), data);
    if (node.parentElement!.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))
      for (const {0: run, index} of rest.matchAll(/[^\s\p{N}]+/gu))
        if (!UNLED.test(run)) said.push(...drawn(node, run, index).flatMap((box, i) => (box ? [{box, starts: i === 0 && WORD.test(run)}] : [])));
    range.selectNodeContents(node);
    const lines = [...range.getClientRects()].map(boxOf);
    for (const match of rest.matchAll(/\p{Nd}+/gu)) {
      const digits = drawn(node, match[0], match.index).filter((box) => box !== null);
      if (digits.length === 0) continue;
      const sides = [0, 1, 2, 3].map((side) => digits.map((box) => box[side]!));
      const box: Box = [Math.min(...sides[0]!), Math.min(...sides[1]!), Math.max(...sides[2]!), Math.max(...sides[3]!)];
      const [x, y] = [(digits[0]![0] + digits[0]![2]) / 2, (digits[0]![1] + digits[0]![3]) / 2];
      const line = lines.find((l) => l[0] <= x && x <= l[2] && l[1] <= y && y <= l[3]) ?? box;
      found.push({box, digit: Math.max(...digits.map((d) => d[2] - d[0])), text, line});
    }
  }
  const priced = prices.map((price) => boxOf(price.getBoundingClientRect()));
  return found.map((figure) => {
    const {box, digit} = figure;
    const near = said.filter((s) => sameRow(s.box, box) && s.box[3] - s.box[1] >= READ * (box[3] - box[1]));
    // cents are drawn higher or lower than the price: any price it may be beside counts
    const beside = priced.filter((p) => middle(p) < box[0] && p[1] - (p[3] - p[1]) / 2 < box[3] && box[1] < p[3] + (p[3] - p[1]) / 2);
    const from = Math.max(-Infinity, ...beside.map((p) => p[2]));
    return {
      ...figure,
      led: near.some((s) => middle(s.box) > from && middle(s.box) < box[0]),
      trailed: near.some((s) => s.starts && middle(s.box) > box[2] && s.box[0] - box[2] <= digit),
    };
  });
};

const PROBE = 20;
/** Where the text of `mark` runs to and where its next line would go, from three points drawn with
 * it: no property says it, because every ancestor may have its own transform. */
const isTurned = (doc: Document, mark: Element): boolean => {
  const inSvg = mark.namespaceURI === SVG;
  const text = inSvg ? mark.closest('text') : null;
  const holder = inSvg ? doc.createElementNS(SVG, 'g') : doc.createElement('span');
  if (text) {
    const own = doc.defaultView!.getComputedStyle(text);
    for (const name of ['transform', 'rotate', 'scale']) force(holder, name, own.getPropertyValue(name));
  } else for (const [name, value] of [['all', 'unset'], ['position', 'absolute'], ['width', `${PROBE}px`], ['height', `${PROBE}px`]] as const) force(holder, name, value);
  const points = ([[0, 0], [PROBE, 0], [0, PROBE]] as const).map(([x, y]) => {
    const point = inSvg ? doc.createElementNS(SVG, 'rect') : doc.createElement('span');
    if (inSvg) for (const [name, value] of Object.entries({x, y, width: 1, height: 1})) point.setAttribute(name, String(value));
    else for (const [name, value] of [['all', 'unset'], ['position', 'absolute'], ['left', `${x}px`], ['top', `${y}px`], ['width', '1px'], ['height', '1px']] as const) force(point, name, value);
    holder.appendChild(point);
    return point;
  });
  if (text) text.parentNode!.insertBefore(holder, text);
  else mark.appendChild(holder);
  const [o, right, down] = points.map((point) => {
    const r = point.getBoundingClientRect();
    return [(r.left + r.right) / 2, (r.top + r.bottom) / 2] as const;
  });
  holder.remove();
  const along = [right![0] - o![0], right![1] - o![1]] as const;
  const below = [down![0] - o![0], down![1] - o![1]] as const;
  const mirrored = along[0] * below[1] - along[1] * below[0] < 0;
  // on its side is a style; past that it is upside down
  return mirrored || Math.abs(Math.atan2(along[1], along[0])) > (95 * Math.PI) / 180;
};

const same = (a: (Box | null)[][], b: (Box | null)[][]): boolean =>
  a.length === b.length &&
  a.every((price, i) =>
    price.every((box, j) => {
      const other = b[i]![j] ?? null;
      return box === null || other === null ? box === other : box.every((v, k) => Math.abs(v - other[k]!) <= 0.5);
    }),
  );

/** Changes the document for `view` and says where the price is, and the other figures. `text`: the
 * price, or nothing when the design has none. */
export const measurePrice = (doc: Document, text: string, view?: View): Measure => {
  const found = occurrences(doc, text);
  const prices = found.map(boxes);
  if (!view) return {moved: false, prices, figures: otherFigures(doc, found)};
  // from the last one: wrapping cuts the text node, and the ones before it keep their offsets
  const marks = found.reverse().map((range) => {
    const inSvg = range.startContainer.parentElement?.namespaceURI === SVG;
    const mark = inSvg ? doc.createElementNS(SVG, 'tspan') : doc.createElement('span');
    range.surroundContents(mark);
    force(mark, 'all', 'unset');
    return mark;
  });
  marks.reverse();
  if (view === 'without') marks.forEach((mark) => force(mark, 'visibility', 'hidden'));
  else {
    for (const mark of marks) {
      for (let el = mark.parentElement; el; el = el.parentElement) {
        for (const [name, value] of UNCUT) force(el, name, value);
        // a filter also decides where the absolute boxes inside it go: one that does nothing stays
        if (doc.defaultView!.getComputedStyle(el).filter !== 'none') force(el, 'filter', 'opacity(1)');
      }
    }
    const style = doc.createElement('style');
    style.textContent =
      '*,*::before,*::after{visibility:hidden!important;transition:none!important}html,body{background:#fff!important}';
    doc.head.appendChild(style);
    for (const mark of marks) {
      const ink = {visibility: 'visible', color: '#000', '-webkit-text-fill-color': '#000', '-webkit-text-stroke': '0', fill: '#000', stroke: 'none', 'text-shadow': 'none'};
      for (const [name, value] of Object.entries(ink)) force(mark, name, value);
    }
  }
  const now = marks.map((mark) => {
    const range = doc.createRange();
    range.selectNodeContents(mark.firstChild!);
    return boxes(range);
  });
  const moved = !same(prices, now);
  return view === 'alone' ? {moved, prices, turned: marks.map((mark) => isTurned(doc, mark))} : {moved, prices};
};
