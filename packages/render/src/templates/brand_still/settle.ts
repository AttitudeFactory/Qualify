// The last touches of a piece of the recipe library v3, on the page (m-25042555): only there is it
// known how much of its box a text took. Each one is asked for by the recipe or by the style's
// `legibility`; a style without them is not touched.
import {dropNeeded, inkedTexts} from './ink';
import {drawnText} from './media';

type Area = {left: number; top: number; right: number; bottom: number};
const areaOf = (els: Element[]): Area | null => {
  const boxes = els.map((el) => el.getBoundingClientRect()).filter((r) => r.width > 0 && r.height > 0);
  return boxes.length ? {left: Math.min(...boxes.map((r) => r.left)), top: Math.min(...boxes.map((r) => r.top)), right: Math.max(...boxes.map((r) => r.right)), bottom: Math.max(...boxes.map((r) => r.bottom))} : null;
};
const across = (a: Area, b: Area): boolean => a.left < b.right && b.left < a.right;

/** Air between a title and the description that goes up to it, px. */
const RISE_AIR = 40;
/** The least one between their ink: a tail of a script face hangs far under its line, px. */
const INK_AIR = 16;
/** Air between a photo that grows and the texts above and below it, px. */
const FILL_AIR = 44;
/** What a photo that grows leaves free at each side of the canvas, and beside an ornament or a text, px. */
const FILL_SIDE = 64;
/** A photo never grows more than this: it was not taken to be seen larger. */
const MOST = 1.5;
/** The one with the foot of the piece for itself starts small: what its box says is only the least. */
const MOST_AT_FOOT = 2;
/** How far under a seal the corner of that photo goes, in widths of the seal. */
const UNDER_SEAL = 0.35;
/** Growing less than this is not seen. */
const LEAST = 1.03;

/** `rise`: a stack goes up to the text over it, as far as the logo lets it. */
const rise = (stage: HTMLElement): void =>
  stage.querySelectorAll<HTMLElement>('[data-rise]').forEach((el) => {
    const own = areaOf([...el.querySelectorAll('[data-part="text"]')]);
    if (!own) return;
    const over = [...stage.querySelectorAll<HTMLElement>('[data-part="text"], [data-part="logo"]')]
      .filter((other) => !el.contains(other))
      .flatMap((other) => areaOf([other]) ?? [])
      .filter((a) => a.bottom <= own.top);
    if (!over.length) return;
    const wanted = own.top - Math.max(...over.map((a) => a.bottom)) - RISE_AIR;
    const inks = (mine: boolean) => inkedTexts(stage).filter((t) => el.contains(t.el) === mine && (mine || t.el.getBoundingClientRect().bottom <= own.top)).flatMap((t) => t.shapes);
    const raised = inks(true).map((shape) => shape.map(([x, y]): [number, number] => [x, y - wanted]));
    const up = wanted > 0 ? wanted - dropNeeded(inks(false), raised, INK_AIR) : 0;
    if (up > 0) el.style.translate = `0 ${-up}px`;
  });

/** Air between the texts under a photo that grows and the ribbon, px. */
const RIBBON_AIR = 32;
/** The texts under a photo that grows, and how far down they may go for it: to the ribbon or, if
 * the style has none, to the foot of the canvas. */
const footOf = (stage: HTMLElement, middle: number): {el: HTMLElement; room: number} | null => {
  for (const el of stage.querySelectorAll<HTMLElement>('[data-foot]')) {
    // a price on a banner tilts past its line
    const area = areaOf([...el.querySelectorAll('[data-part="text"], [data-part="text"] *')]);
    if (!area || area.top < middle) continue;
    const under = [...stage.querySelectorAll('[data-part]')].filter((o) => !el.contains(o)).flatMap((o) => areaOf([o]) ?? []);
    const tops = under.filter((a) => a.bottom > area.top && across(a, area)).map((a) => a.top - RIBBON_AIR);
    const room = Math.min(stage.getBoundingClientRect().bottom - FILL_SIDE, ...tops) - area.bottom;
    if (room > 0) return {el, room};
  }
  return null;
};

/** `fill`: the photo takes the height its texts left free, whole and as it is framed. A piece with
 * a seal keeps it where the recipe put both. */
const fill = (stage: HTMLElement): void =>
  stage.querySelectorAll<HTMLElement>('[data-fill]').forEach((el) => {
    const atFoot = el.dataset.fill === 'foot';
    const seal = areaOf([...stage.querySelectorAll('[data-item="stamp"]')]);
    if (seal && !atFoot) return;
    // in a box much wider than the photo, only the photo says how much room there is
    const own = areaOf([...el.querySelectorAll(atFoot ? '[data-part="product"]' : '*')]);
    if (!own) return;
    const canvas = stage.getBoundingClientRect();
    const box = el.getBoundingClientRect();
    const middle = (own.top + own.bottom) / 2;
    const foot = footOf(stage, middle);
    const texts = [...stage.querySelectorAll<HTMLElement>('[data-part="text"]:not([data-item="stamp"]), [data-part="logo"]')].flatMap((t) => {
      const a = areaOf([t]);
      return !a ? [] : foot?.el.contains(t) ? {...a, top: a.top + foot.room, bottom: a.bottom + foot.room} : a;
    });
    const above = texts.filter((a) => a.bottom <= middle).map((a) => a.bottom + FILL_AIR);
    const below = texts.filter((a) => a.top >= middle).map((a) => a.top - FILL_AIR);
    const top = Math.min(own.top, Math.max(canvas.top + FILL_SIDE, ...above));
    // with no text under it the photo ends where the recipe says, the safe zone of a story, or near
    // the foot of the canvas when its recipe has it under every text
    const last = atFoot ? Math.max(box.bottom, canvas.bottom - FILL_SIDE) : box.bottom;
    const bottom = Math.max(own.bottom, below.length ? Math.min(...below) : last);
    const centre = (own.left + own.right) / 2;
    // `clean_frame` leaves out the star that the photo at the foot reaches: a larger photo is worth more
    const stars = atFoot ? [] : [...stage.querySelectorAll('[data-part="ornament"]')].flatMap((o) => areaOf([o]) ?? []);
    const beside = [...stars, ...texts].filter((a) => a.top < bottom && a.bottom > top && !across(a, own));
    const side = Math.min(centre - canvas.left - FILL_SIDE, canvas.right - FILL_SIDE - centre, ...beside.map((a) => (a.left > centre ? a.left - centre : centre - a.right) - FILL_AIR / 2), seal ? seal.left + UNDER_SEAL * (seal.right - seal.left) - centre : Infinity);
    const k = Math.min(atFoot ? MOST_AT_FOOT : MOST, (bottom - top) / (own.bottom - own.top), side / (own.right - centre));
    if (k < LEAST) return;
    // it is scaled about the middle of its box
    const [cx, cy] = [(box.left + box.right) / 2, (box.top + box.bottom) / 2];
    // the texts only go down what the photo takes
    const spare = bottom - top - (own.bottom - own.top) * k;
    const kept = Math.min(foot?.room ?? 0, spare);
    if (foot) foot.el.style.translate = `0 ${foot.room - kept}px`;
    const wanted = Math.min(bottom - kept - ((own.bottom - own.top) * k) / 2, Math.max(top + ((own.bottom - own.top) * k) / 2, (top + bottom - kept) / 2));
    el.style.scale = String(k);
    el.style.translate = `${centre - cx - (centre - cx) * k}px ${wanted - cy - (middle - cy) * k}px`;
  });

/** How far around a text its dots fade, px. */
const QUIET = 26;
/** `quiet_dots`: a dot is as large as a letter of a small text, so none is drawn behind one. */
const quiet = (stage: HTMLElement): void => {
  const dots = stage.querySelectorAll<HTMLElement>('[data-pattern="dots"]');
  if (!dots.length) return;
  const canvas = stage.getBoundingClientRect();
  const holes = [...stage.querySelectorAll<HTMLElement>('[data-part="text"]')]
    .filter((el) => el.dataset.item !== 'ticker')
    .flatMap((el) =>
      drawnText(el).flatMap(({node}) => {
        const range = document.createRange();
        range.selectNodeContents(node);
        return [...range.getClientRects()];
      }),
    )
    .map((r) => `<rect x="${r.left - canvas.left - QUIET}" y="${r.top - canvas.top - QUIET / 2}" width="${r.width + 2 * QUIET}" height="${r.height + QUIET}" rx="${QUIET}" fill="black" filter="url(#f)"/>`);
  if (!holes.length) return;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${canvas.width}" height="${canvas.height}"><filter id="f"><feGaussianBlur stdDeviation="8"/></filter><mask id="m"><rect width="100%" height="100%" fill="white"/>${holes.join('')}</mask><rect width="100%" height="100%" mask="url(#m)"/></svg>`;
  dots.forEach((el) => {
    el.style.maskImage = `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`;
  });
};

export const settle = (stage: HTMLElement, rules: {quiet_dots?: boolean}): void => {
  rise(stage);
  fill(stage);
  if (rules.quiet_dots) quiet(stage);
};
