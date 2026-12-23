// What a drawn piece looks like, measured on the page (m-25382003, CONTRACT «brand_still»): where
// the logo, the picture and each text ended up, how much of one covers the other, the smallest
// text and, for a photo that carries texts on purpose, their contrast and how much of it is still
// in sight. Only facts: Python's render gate judges them with the limits of the recipe library.
//
// Shapes are asked of the browser (`elementsFromPoint` on a grid), so a disc, an arch, a blob, a
// tilted card or a clipped banner counts as drawn, not as its declared box.
import {groundOf, inkedTexts, lettersOf, overlapOf, type Inked} from './ink';
import {drawnText} from './media';
import {SOLID_ALPHA, inPolygon, logoInkOf, silhouetteOf, type LogoInk, type Silhouette} from './window';
import {backingFor, leastContrast, veilAt, worstContrast, type Rgb, type VeilRow} from './tone';

export type Box = [x: number, y: number, w: number, h: number];
export type TextMeasure = {
  item: string;
  box: Box;
  /** Smallest font size drawn in it, in px of the image. */
  px: number;
  /** Share of the logo this text covers. */
  on_logo: number;
  /** Share of the picture (the product, or a photo that is not `text_over`) it covers. */
  on_product: number;
  /** Share of this text that lies on the picture. */
  crossed: number;
  /** Over a `text_over` photo: least contrast whatever the photo holds there; null elsewhere. */
  contrast: number | null;
  /** A line drawn only with its contour: its size, and the least contrast of that contour with
   * the canvas and, over a `text_over` photo, with whatever it holds. Null when there is none. */
  outline: {px: number; contrast: number} | null;
  /** Share of its letters outside the shape they are drawn in (the notch of a pennant, the points
   * of a star) or off the canvas. */
  cut: number;
};
/** A cut-out product, and the share of it that is not seen: off the canvas, out of its window or
 * under the seal. */
export type CutoutMeasure = {box: Box; hidden: number};
/** An ornament still drawn, and what its box touches. */
export type OrnamentMeasure = {box: Box; touches: string[]};
/** Two texts whose ink meets, and how deep, px; a band behind its own letters is one text. */
export type Overlap = {text: string; over: string; px: number};
export type LayoutReport = {
  logo: Box | null;
  product: Box | null;
  cutout: CutoutMeasure | null;
  photo: {box: Box; clear: number} | null;
  smallest_text_px: number | null;
  /** How large the description and the currency code read, px of a plain face; only for a style
   * that asks for a least one (`min_body_px`, `min_code_px`). */
  reading?: Array<{item: string; px: number}>;
  texts: TextMeasure[];
  overlaps: Overlap[];
  ornaments: OrnamentMeasure[];
};

/** Grid of the measurement, px. */
const STEP = 6;
/** What the halo of an ornament takes around it, px. */
const HALO = 14;
/** A veil this thin still lets the photo be seen. */
export const CLEAR_VEIL = 0.35;

// ------------------------------------------------------------------ images
type Pixels = {data: Uint8ClampedArray; w: number; h: number; aspect: number; natural: number};
/** The image's pixels at most `side` px wide or high (the service serves assets with CORS). */
const pixelsOf = async (src: string, side: number): Promise<Pixels> => {
  const img = new Image();
  img.crossOrigin = 'anonymous';
  img.src = src;
  await img.decode();
  const aspect = (img.naturalWidth || 1) / (img.naturalHeight || 1);
  const w = Math.max(1, Math.round(aspect >= 1 ? side : side * aspect));
  const h = Math.max(1, Math.round(aspect >= 1 ? side / aspect : side));
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const draw = canvas.getContext('2d', {willReadFrequently: true});
  if (!draw) throw new Error('no 2d canvas');
  draw.drawImage(img, 0, 0, w, h);
  return {data: draw.getImageData(0, 0, w, h).data, w, h, aspect, natural: img.naturalWidth};
};

/** The colour to put behind a logo, or null when it brings its own ground (no transparent edge). */
export const logoBacking = async (src: string, candidates: string[]): Promise<string | null> => {
  const {data, w, h} = await pixelsOf(src, 96);
  const alphaAt = (x: number, y: number) => data[(y * w + x) * 4 + 3]!;
  if ([alphaAt(0, 0), alphaAt(w - 1, 0), alphaAt(0, h - 1), alphaAt(w - 1, h - 1)].every((a) => a > 230)) return null;
  const pixels: Rgb[] = [];
  for (let i = 0; i < data.length; i += 4) if (data[i + 3]! > 127) pixels.push([data[i]!, data[i + 1]!, data[i + 2]!]);
  return backingFor(pixels, candidates);
};

/** The outer edge of a cut-out; null when it has nothing opaque. */
export const cutoutShape = async (src: string): Promise<Silhouette | null> => silhouetteOf(await pixelsOf(src, 160));

/** How many times its own size a logo made of pixels may be drawn: larger, it looks soft. */
const MOST_ENLARGED = 2;
/** What a logo draws (`logo_ink`), on its badge or straight on the canvas; null when it is empty. */
export const logoInk = async (src: string, badged: boolean): Promise<LogoInk | null> => {
  const pixels = await pixelsOf(src, 240);
  const type = (await fetch(src)).headers.get('content-type') ?? '';
  return logoInkOf(pixels, badged, type.includes('svg') ? Infinity : pixels.natural * MOST_ENLARGED);
};

// ------------------------------------------------------------------ the page
const round = (n: number, digits = 4): number => Number(n.toFixed(digits));
const boxOf = (r: {left: number; top: number; right: number; bottom: number}): Box => [Math.round(r.left), Math.round(r.top), Math.round(r.right - r.left), Math.round(r.bottom - r.top)];
type Area = {left: number; top: number; right: number; bottom: number};
const union = (areas: Area[]): Area => ({
  left: Math.min(...areas.map((a) => a.left)),
  top: Math.min(...areas.map((a) => a.top)),
  right: Math.max(...areas.map((a) => a.right)),
  bottom: Math.max(...areas.map((a) => a.bottom)),
});
const touch = (a: Area, b: Area): boolean => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
const within = (a: Area, x: number, y: number): boolean => x >= a.left && x < a.right && y >= a.top && y < a.bottom;

/** The scale every ancestor's transform adds to an element. */
const scaleOf = (el: Element): number => {
  let scale = 1;
  for (let at: Element | null = el; at; at = at.parentElement) {
    const css = getComputedStyle(at).transform;
    if (css && css !== 'none') {
      const m = new DOMMatrixReadOnly(css);
      scale *= Math.hypot(m.a, m.b);
    }
  }
  return scale;
};

const rgbOf = (css: string): {rgb: Rgb; alpha: number} | null => {
  const m = css.match(/[\d.]+/g)?.map(Number);
  return m && m.length >= 3 ? {rgb: [m[0]!, m[1]!, m[2]!], alpha: m[3] ?? 1} : null;
};

type Run = {area: Area; parent: Element; px: number; ink: Rgb; outlined: boolean};
type Part = {el: HTMLElement; item: string; grounds: Element[]; runs: Run[]; outlines: Run[]; px: number; area: Area};

/** Each line of a text as inked: the browser's line box cut to the glyphs' own height. */
const runsOf = (part: Element): Array<Run & {ground: Element | undefined}> => {
  const pen = document.createElement('canvas').getContext('2d')!;
  return drawnText(part).flatMap(({text, node, parent}) => {
    const css = getComputedStyle(parent);
    const scale = scaleOf(parent);
    const size = parseFloat(css.fontSize);
    pen.font = `${css.fontWeight} ${size}px ${css.fontFamily}`;
    const m = pen.measureText(text);
    const range = document.createRange();
    range.selectNodeContents(node);
    const ground: Element | undefined = groundOf(parent, part);
    const fill = rgbOf(css.color);
    const outlined = !fill || fill.alpha === 0;
    const ink = outlined ? (rgbOf(css.webkitTextStrokeColor)?.rgb ?? [0, 0, 0]) : fill.rgb;
    return [...range.getClientRects()]
      .filter((r) => r.width > 0.5 && r.height > 0.5)
      .map((r) => {
        const line = (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent) * scale;
        const base = r.top + (r.height - line) / 2 + m.fontBoundingBoxAscent * scale;
        const area = {left: r.left, right: r.right, top: base - m.actualBoundingBoxAscent * scale, bottom: base + m.actualBoundingBoxDescent * scale};
        return {area, parent, px: size * scale, ink: ink as Rgb, outlined, ground};
      });
  });
};

/** Whether a cut-out has something at (x, y); a photo or a badge fills its whole shape. */
const filled = async (el: HTMLElement): Promise<(x: number, y: number) => boolean> => {
  if (el.dataset.outline) {
    const {polys, bounds, mirror} = JSON.parse(el.dataset.outline) as {polys: Array<Array<[number, number]>>; bounds: Box; mirror: boolean};
    const r = el.getBoundingClientRect();
    return (x, y) => {
      const u = (x - r.left) / r.width;
      return polys.some((p) => inPolygon(bounds[0] + (mirror ? 1 - u : u) * bounds[2], bounds[1] + ((y - r.top) / r.height) * bounds[3], p));
    };
  }
  if (el.dataset.cutout === undefined || !(el instanceof HTMLImageElement)) return () => true;
  const {data, w, h, aspect} = await pixelsOf(el.src, 240);
  const r = el.getBoundingClientRect();
  const dw = Math.min(r.width, r.height * aspect); // `contain` in its box, centred
  const dh = dw / aspect;
  const [left, top] = [r.left + (r.width - dw) / 2, r.top + (r.height - dh) / 2];
  return (x, y) => {
    let u = (x - left) / dw;
    const v = (y - top) / dh;
    if (el.dataset.cutout === 'mirror') u = 1 - u;
    if (u < 0 || u >= 1 || v < 0 || v >= 1) return false;
    return data[(Math.floor(v * h) * w + Math.floor(u * w)) * 4 + 3]! > SOLID_ALPHA;
  };
};

/**
 * An ornament that touches a text or the logo is not drawn: the texts settle at a different place
 * with each content, so only the page knows. Its size and place are the recipe's.
 */
export const hideCrowdedOrnaments = (stage: HTMLElement, cleanFrame = false): OrnamentMeasure[] => {
  const taken = [...stage.querySelectorAll<HTMLElement>('[data-part="text"], [data-part="logo"]')].flatMap((el) => {
    if (el.dataset.part === 'logo') return [{name: 'logo', area: el.getBoundingClientRect() as Area}];
    return runsOf(el).flatMap((r) => [r.area, ...(r.ground ? [r.ground.getBoundingClientRect()] : [])]).map((area) => ({name: el.dataset.item ?? 'text', area}));
  });
  // `clean_frame`: a star half on the frame of a photo looks like a mistake
  if (cleanFrame) taken.push(...[...stage.querySelectorAll<HTMLElement>('[data-part="product"]:not([data-cutout])')].map((el) => ({name: 'frame', area: el.getBoundingClientRect() as Area})));
  return [...stage.querySelectorAll<HTMLElement>('[data-part="ornament"]')].flatMap((el) => {
    const r = el.getBoundingClientRect();
    const halo = {left: r.left - HALO, top: r.top - HALO, right: r.right + HALO, bottom: r.bottom + HALO};
    const touches = [...new Set(taken.filter((t) => touch(halo, t.area)).map((t) => t.name))];
    if (touches.length) el.style.display = 'none';
    return touches.length ? [] : [{box: boxOf(r), touches}];
  });
};

/** Points looked at in the ink of a letter, by side, and how far inside its box they start, px. */
const LOOKS = 6;
const INSET = 1;
/** Share of the letters of a text that its own shape, or the edge of the canvas, cuts. */
const cutOf = (part: HTMLElement, frame: Area): number => {
  if (part.dataset.item === 'ticker') return 0; // a ribbon runs off both edges on purpose
  const clippedBy = (parent: Element): Element | null => {
    for (let el: Element | null = parent; el && part.contains(el); el = el.parentElement) if (getComputedStyle(el).clipPath !== 'none') return el;
    return null;
  };
  let [all, out] = [0, 0];
  for (const {shape: [a, b, , d], parent} of lettersOf(part, () => true)) {
    const clip = clippedBy(parent);
    const [w, h] = [Math.hypot(b![0] - a![0], b![1] - a![1]), Math.hypot(d![0] - a![0], d![1] - a![1])];
    if (w <= 2 * INSET || h <= 2 * INSET) continue;
    for (let i = 0; i < LOOKS * LOOKS; i++) {
      const u = (INSET + ((w - 2 * INSET) * (i % LOOKS)) / (LOOKS - 1)) / w;
      const v = (INSET + ((h - 2 * INSET) * Math.floor(i / LOOKS)) / (LOOKS - 1)) / h;
      const [x, y] = [0, 1].map((k) => a![k]! + u * (b![k]! - a![k]!) + v * (d![k]! - a![k]!)) as [number, number];
      all++;
      if (!within(frame, x, y) || (clip && !document.elementsFromPoint(x, y).includes(clip))) out++;
    }
  }
  return round(out / Math.max(1, all));
};

/** Less than this is the edge of a letter, not a crossing, px. */
const TOUCH = 1;
/** Every pair of texts whose ink meets. */
export const overlapsOf = (texts: Inked[]): Overlap[] =>
  texts.flatMap((a, i) =>
    texts.slice(i + 1).flatMap((b) => {
      const px = Math.max(0, ...a.shapes.flatMap((p) => b.shapes.map((q) => overlapOf(p, q))));
      return px > TOUCH ? [{text: a.name, over: b.name, px: round(px, 1)}] : [];
    }),
  );

/** `veils[i]` = the veil of the recipe's block `i`, for the photos marked `data-over`;
 * `tones` = what the canvas can have behind a text. */
export const measureLayout = async (stage: HTMLElement, veils: Record<string, VeilRow[]>, tones: Rgb[], cleanFrame = false): Promise<LayoutReport> => {
  await Promise.all([...stage.querySelectorAll('img')].map((img) => img.decode()));
  const ornaments = hideCrowdedOrnaments(stage, cleanFrame);
  const all = (part: string) => [...stage.querySelectorAll<HTMLElement>(`[data-part="${part}"]`)];
  const frame = stage.getBoundingClientRect();
  const parts: Part[] = all('text').flatMap((el) => {
    const runs = runsOf(el);
    if (!runs.length) return [];
    const grounds = [...new Set(runs.flatMap((r) => (r.ground ? [r.ground] : [])))];
    const bare = runs.filter((r) => !r.ground);
    const area = union([...grounds.map((g) => g.getBoundingClientRect()), ...bare.map((r) => r.area)]);
    return [{el, item: el.dataset.item ?? 'text', grounds, runs: bare, outlines: runs.filter((r) => r.outlined), px: Math.min(...runs.map((r) => r.px)), area}];
  });

  /** Visits the grid points of `area` inside the canvas. */
  const grid = (area: Area, visit: (x: number, y: number) => void): void => {
    const start = (from: number, edge: number) => Math.max(edge, Math.floor(from / STEP) * STEP) + STEP / 2;
    for (let y = start(area.top, frame.top); y < Math.min(area.bottom, frame.bottom); y += STEP)
      for (let x = start(area.left, frame.left); x < Math.min(area.right, frame.right); x += STEP) visit(x, y);
  };
  /** Counts the ones that pass `test`, which gets what the page has there. */
  const count = (area: Area, test: (x: number, y: number, under: Element[]) => boolean): number => {
    let n = 0;
    grid(area, (x, y) => {
      if (test(x, y, document.elementsFromPoint(x, y))) n++;
    });
    return n;
  };
  const inText = (p: Part, x: number, y: number, under: Element[]): boolean =>
    p.grounds.some((g) => under.includes(g)) || p.runs.some((r) => within(r.area, x, y) && under.includes(r.parent));
  const shape = async (el: HTMLElement | undefined) => {
    if (!el) return null;
    const area: Area = el.getBoundingClientRect();
    const solid = await filled(el);
    const has = (x: number, y: number, under: Element[]) => under.includes(el) && solid(x, y);
    return {area, has, points: Math.max(1, count(area, has))};
  };

  const photos = all('photo');
  const over = photos.find((el) => el.dataset.over !== undefined);
  const logo = await shape(all('logo')[0]);
  const picture = await shape(all('product')[0] ?? photos.find((el) => el.dataset.over === undefined));
  const veil = over ? (veils[over.dataset.over!] ?? []) : [];
  const photoArea = over?.getBoundingClientRect();
  const height = frame.height;

  const texts = parts.map((p): TextMeasure => {
    const share = (what: typeof logo) => (what && touch(p.area, what.area) ? count(p.area, (x, y, under) => inText(p, x, y, under) && what.has(x, y, under)) : 0);
    const onPicture = share(picture);
    const overPhoto = (runs: Run[]): number | null => {
      let least: number | null = null;
      if (photoArea)
        for (const run of runs)
          for (let y = Math.max(run.area.top, photoArea.top); y < Math.min(run.area.bottom, photoArea.bottom); y += STEP)
            least = Math.min(least ?? Infinity, worstContrast(run.ink, veilAt(veil, (y - frame.top) / height)));
      return least;
    };
    const contrast = overPhoto(p.runs);
    return {
      item: p.item,
      box: boxOf(p.area),
      px: round(p.px, 1),
      on_logo: round(logo ? share(logo) / logo.points : 0),
      on_product: round(picture ? onPicture / picture.points : 0),
      crossed: onPicture ? round(onPicture / Math.max(1, count(p.area, (x, y, under) => inText(p, x, y, under)))) : 0,
      contrast: contrast === null ? null : round(contrast, 2),
      outline: p.outlines.length
        ? {px: round(Math.min(...p.outlines.map((r) => r.px)), 1), contrast: round(Math.min(overPhoto(p.outlines) ?? Infinity, ...p.outlines.map((r) => leastContrast(r.ink, tones))), 2)}
        : null,
      cut: cutOf(p.el, frame),
    };
  });

  const cutoutEl = all('cutout')[0] ?? all('product').find((el) => el.dataset.cutout !== undefined || el.dataset.outline !== undefined);
  const cutoutOf = async (el: HTMLElement): Promise<CutoutMeasure> => {
    const area = el.getBoundingClientRect();
    const solid = await filled(el);
    const window = el.dataset.part === 'cutout' ? all('product')[0] : undefined;
    const seals = parts.filter((p) => p.item === 'stamp').flatMap((p) => p.grounds);
    let [total, hidden] = [0, 0];
    for (let y = area.top + STEP / 2; y < area.bottom; y += STEP)
      for (let x = area.left + STEP / 2; x < area.right; x += STEP) {
        if (!solid(x, y)) continue;
        total++;
        const under = document.elementsFromPoint(x, y);
        if (!within(frame, x, y) || (window && !under.includes(window)) || seals.some((s) => under.includes(s))) hidden++;
      }
    return {box: boxOf(area), hidden: round(hidden / Math.max(1, total))};
  };

  let photo: LayoutReport['photo'] = null;
  if (over && photoArea) {
    const covers = [...parts.map((p) => p.area), ...(logo ? [logo.area] : [])];
    // plain arithmetic over the grid: the photo is a rectangle, nothing to ask the page
    let [total, clear] = [0, 0];
    grid(photoArea, (x, y) => {
      total++;
      if (veilAt(veil, (y - frame.top) / height).alpha <= CLEAR_VEIL && !covers.some((a) => within(a, x, y))) clear++;
    });
    photo = {box: boxOf(photoArea), clear: round(clear / Math.max(1, total))};
  }
  const reading = [...stage.querySelectorAll<HTMLElement>('[data-reads]')].map((el) => ({item: el.dataset.reading!, px: round(parseFloat(getComputedStyle(el).fontSize) * scaleOf(el) * Number(el.dataset.reads), 1)}));
  return {
    ...(reading.length ? {reading} : {}),
    logo: logo ? boxOf(logo.area) : null,
    product: picture ? boxOf(picture.area) : null,
    cutout: cutoutEl ? await cutoutOf(cutoutEl) : null,
    photo,
    smallest_text_px: texts.length ? Math.min(...texts.map((t) => t.px)) : null,
    texts,
    overlaps: overlapsOf(inkedTexts(stage)),
    ornaments,
  };
};
