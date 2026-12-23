// `brand_still` v1 (m-25042547, ADR 52; ported from the spike m-25042530): draws ONE recipe of a
// brand style (data, schema `ported_v0`) with the owner's slot data. The component library below is parametric: colours are roles (or literal
// hex), faces come from the system's typography, geometry from the recipe's blocks (canvas
// fractions). A new brand is a new JSON document, never new React.
//
// The component proportions (paddings in em, clip-paths, shadow offsets) were ported 1:1 from
// the Bianki generator (`gen.py` / `stories.py`, HTML → Chrome), so a transcription of Bianki's
// system reproduces those flyers; other brands vary them through tokens and variants.
//
// Rules kept from the rest of packages/render: no network (fonts come from the image, media from
// the service's own asset store), no randomness (the confetti uses a PRNG seeded by the system id),
// every text line is fitted by measurement. ANY change here or in fit.ts that can move a pixel
// bumps `brand_still.engine_revision` in templates/brand_still/manifest.json.
//
// The piece's report (CONTRACT «brand_still»): every price item says whether it was drawn, every
// text block that had to shrink says by how much — as `BRANDSTILL_EVENT {json}` console lines the
// server folds into `report` (server/brand-still.mjs). A price that does not fit is dropped WHOLE,
// never cut; the render gate in Python discards such a piece.
import React, {useLayoutEffect, useMemo, useRef, useState} from 'react';
import {AbsoluteFill, Img, cancelRender, continueRender, delayRender} from 'remotion';
import {caseOf, fitSize, inkOf, loadFace, measure, openSpacing, outsideFace, overhang, readsAs, seamsIn, type LoadedFace} from './fit';
import {cutoutShape, logoBacking, logoInk, measureLayout, type LayoutReport} from './layout';
import {drawnText, firstFamily, mediaUrls, missingGlyph, neededScale, withKeptDots, wordsOf} from './media';
import {dropNeeded, inkedTexts, type Polygon} from './ink';
import {ORNAMENTS, splitOrnaments, type Ornament} from './ornaments';
import {canvasTones, leastContrast, luminance, overWhiteAndBlack, parseHex, smudges, veilAt, type Rgb, type VeilRow} from './tone';
import {settle} from './settle';
import {fitWhole, inRounded, silhouetteOfPolygons, type LogoInk, type Rect, type Silhouette} from './window';
import type {Background, Block, BrandStillProps, BrandVisualSystem, ColorRef, Components, Content, FlagShape, StackItem} from './types';

export const EVENT_PREFIX = 'BRANDSTILL_EVENT ';
type Event =
  | {kind: 'price'; drawn: boolean; amount: string; width?: number}
  | {kind: 'scale'; value: number}
  | {kind: 'fonts'; faces: Record<string, {family: string; weight: number; css: string}>}
  | {kind: 'layout'; layout: LayoutReport}
  | {kind: 'warn'; message: string; char?: string};
const emit = (ev: Event): void => console.log(`${EVENT_PREFIX}${JSON.stringify(ev)}`);

export const W = 1080;
export const FORMATS = {'4:5': {width: 1080, height: 1350}, '1:1': {width: 1080, height: 1080}, '9:16': {width: 1080, height: 1920}} as const;

// ------------------------------------------------------------------ helpers
type Faces = {display: LoadedFace; body: LoadedFace; label: LoadedFace};
type Ctx = {sys: BrandVisualSystem; comp: Components; faces: Faces; H: number; content: Content; emit: (ev: Event) => void; backings: Record<string, string | null>; aspects: Record<string, number>; tones: Rgb[]; logoShape: 'wide' | 'tall' | null; logoInk: LogoInk | null; silhouettes: Record<string, Silhouette | null>; blocks: Block[]; narrow: (() => void) | null};

/** Media is `asset://<id>`, which the server resolved to its own URL before Chromium opened. */
export const asset = (src: string): string => {
  if (/^https?:\/\//.test(src)) return src;
  throw new Error(`invalid_parameters: media '${src.slice(0, 40)}' is not an asset:// reference`);
};

const color = (ctx: Ctx, ref: ColorRef | undefined, fallback: ColorRef = 'ink'): string => {
  const r = ref ?? fallback;
  if (r.startsWith('#')) return r;
  const v = (ctx.sys.colors as Record<string, string | null | undefined>)[r];
  return v ?? '#000000';
};
/** #RRGGBB + alpha (0–1) → #RRGGBBAA */
const alpha = (hex: string, a: number): string => `${hex.slice(0, 7)}${Math.round(a * 255).toString(16).padStart(2, '0')}`;
const deep = (ctx: Ctx): string => ctx.sys.colors.shadow_deep ?? ctx.sys.colors.shadow;

const get = (content: Content, path: string | null | undefined): unknown => {
  if (!path) return undefined;
  return path.split('.').reduce<unknown>((o, k) => (o && typeof o === 'object' ? (o as Record<string, unknown>)[k] : undefined), content);
};
const str = (v: unknown): string => (typeof v === 'string' ? v : typeof v === 'number' ? String(v) : '');

/** The style's least text size (`legibility.min_text_px`; 0 = the style does not ask for one). */
const minText = (ctx: Ctx): number => ctx.sys.legibility?.min_text_px ?? 0;
/** The least gate-approved shrink of a text stack (manifest `min_text_scale`). */
const MIN_STACK_SCALE = 0.85;
/** The least size inside a stack, which may still shrink as a whole. */
const stackText = (ctx: Ctx): number => Math.ceil(minText(ctx) / MIN_STACK_SCALE);
/** The least size of a title inside its stack. */
const leastTitle = (ctx: Ctx): number => Math.ceil((ctx.sys.legibility?.min_title_px ?? 0) / MIN_STACK_SCALE);
/** The em of a small part of a line drawn at `s` px, never under that size. */
const partEm = (ctx: Ctx, em: number, s: number): number => Math.max(em, stackText(ctx) / s);
/** What a size of the recipe is in `f`, px: a condensed or a small face is drawn larger until it
 * reads as large as a plain one (`legibility.min_body_px`). */
const readSize = (ctx: Ctx, f: LoadedFace, size: number, weight?: number): number => (ctx.sys.legibility?.min_body_px ? size / readsAs(f, 'text', weight) : size);
/** The least size of a description in `f`, as it is drawn. */
const leastBody = (ctx: Ctx, f: LoadedFace): number => Math.max(minText(ctx), readSize(ctx, f, ctx.sys.legibility?.min_body_px ?? 0));
/** The em of the currency code beside, or under, an amount drawn at `s` px. */
const codeEm = (ctx: Ctx, f: LoadedFace, em: number, s: number): number => {
  const least = ctx.sys.legibility?.min_code_px;
  return Math.max(partEm(ctx, em, s), least ? least / MIN_STACK_SCALE / readsAs(f, 'code', codeWeight(ctx, f)) / s : 0);
};
const codeWeight = (ctx: Ctx, f: LoadedFace): number | undefined => (f === ctx.faces.display ? undefined : 900);
/** How large a text reads, for the report (`layout.reading`): its size times this. */
const readable = (ctx: Ctx, f: LoadedFace, item: 'text' | 'code', weight?: number): Record<string, string> => {
  const asked = item === 'code' ? ctx.sys.legibility?.min_code_px : ctx.sys.legibility?.min_body_px;
  return asked ? {'data-reads': String(readsAs(f, item, weight)), 'data-reading': item} : {};
};
/** The spacing of an amount: `em`, or what its figures need not to touch (`legibility.digit_air`). */
const amountSpacing = (ctx: Ctx, em: number, ...texts: string[]): number => {
  const air = ctx.sys.legibility?.digit_air;
  return air ? Math.max(em, ...texts.map((t) => openSpacing(ctx.faces.display, t, air))) : em;
};

const tilt = (ctx: Ctx): number => ctx.sys.shapes?.tilt_deg ?? -3;
/** How far the ends of a tilted element may rise or drop, px: more and it covers its neighbours. */
const TILT_RISE = 16;
/** The style's tilt for something `width` px wide: under `legibility`, the wider the flatter. */
const tiltOf = (ctx: Ctx, width: number, rise = TILT_RISE, by = 1): number => {
  const deg = tilt(ctx) * by;
  if (!minText(ctx) || width <= 2 * rise) return deg;
  return Math.sign(deg) * Math.min(Math.abs(deg), (Math.asin((2 * rise) / width) * 180) / Math.PI);
};
const hardShadow = (ctx: Ctx, dx: number, dy: number): string => {
  const kind = ctx.sys.shapes?.shadow ?? 'hard';
  if (kind === 'none') return 'none';
  if (kind === 'soft') return `0 ${dy}px ${dy * 2.4}px ${alpha(deep(ctx), 0.45)}`;
  return `${dx}px ${dy}px 0 ${ctx.sys.colors.shadow}`;
};
const dropShadow = (ctx: Ctx, dx: number, dy: number): string => {
  const kind = ctx.sys.shapes?.shadow ?? 'hard';
  if (kind === 'none') return 'none';
  if (kind === 'soft') return `drop-shadow(0 ${dy}px ${dy * 2}px ${alpha(deep(ctx), 0.45)})`;
  return `drop-shadow(${dx}px ${dy}px 0 ${ctx.sys.colors.shadow})`;
};
const fontOf = (f: LoadedFace, size: number, weight?: number): React.CSSProperties => ({
  fontFamily: f.css,
  fontWeight: weight ?? f.weight,
  fontSize: size,
  letterSpacing: `${f.letter_spacing_em ?? 0}em`,
});

/** An ornament inside a line of text: it sits on the baseline and takes its own advance. */
const InlineOrnament: React.FC<{ornament: Ornament; spacingEm?: number}> = ({ornament, spacingEm = 0}) => (
  <svg viewBox={`0 -0.7 ${ornament.advance} 0.7`} style={{width: `${ornament.advance}em`, height: '.7em', overflow: 'visible', marginRight: `${spacingEm}em`}}>
    <path d={ornament.path} fill="currentColor" />
  </svg>
);

const Ornamented: React.FC<{text: string; spacingEm: number}> = ({text, spacingEm}) => (
  <>
    {splitOrnaments(text).map((part, i) =>
      'text' in part ? <React.Fragment key={i}>{part.text}</React.Fragment> : <InlineOrnament key={i} ornament={part.ornament} spacingEm={spacingEm} />,
    )}
  </>
);

// Seeded PRNG (mulberry32) so decorations are deterministic.
const prng = (seedText: string) => {
  let a = 0;
  for (let i = 0; i < seedText.length; i++) a = (Math.imul(31, a) + seedText.charCodeAt(i)) | 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

// ------------------------------------------------------------------ background
const BackgroundLayers: React.FC<{ctx: Ctx; bg: Background}> = ({ctx, bg}) => {
  const c = ctx.sys.colors;
  const asked = bg.base ?? 'radial';
  // a light that reads as a smudge behind the texts is not drawn; a gradient the style chose is
  const base = asked === 'radial' && ctx.sys.legibility?.clean_ground && smudges(parseHex(c.background), parseHex(c.background_alt)) ? 'solid' : asked;
  const baseCss =
    base === 'solid'
      ? c.background
      : base === 'linear'
        ? `linear-gradient(180deg, ${c.background_alt} 0, ${c.background} 60%, ${c.background_edge ?? c.background} 100%)`
        : `radial-gradient(ellipse at 50% 42%, ${c.background_alt} 0, ${c.background} 45%, ${c.background_edge ?? c.background} 100%)`;
  return (
    <>
      <AbsoluteFill style={{background: baseCss}} />
      {(bg.layers ?? []).map((l, i) => {
        const col = color(ctx, l.color, 'pop');
        const op = l.opacity ?? 0.3;
        const s = l.scale ?? 1;
        const [cx, cy] = l.center ?? [0.5, 0.42];
        const key = `bg-${i}`;
        switch (l.kind) {
          case 'rays':
            return (
              <div
                key={key}
                style={{
                  position: 'absolute',
                  left: `${cx * 100}%`,
                  top: `${cy * 100}%`,
                  width: 3200,
                  height: 3200,
                  margin: '-1600px 0 0 -1600px',
                  background: `repeating-conic-gradient(from ${l.angle_deg ?? 3}deg, ${col} 0deg ${9 * s}deg, transparent ${9 * s}deg ${18 * s}deg)`,
                  opacity: op,
                }}
              />
            );
          case 'rings':
            return (
              <div
                key={key}
                style={{
                  position: 'absolute',
                  inset: '-20%',
                  opacity: op,
                  background: `repeating-radial-gradient(circle at ${cx * 100}% ${cy * 100}%, transparent 0 ${34 * s}px, ${col} ${35 * s}px ${38 * s}px, transparent ${39 * s}px ${72 * s}px)`,
                }}
              />
            );
          case 'dots': {
            const dots = (
              <AbsoluteFill
                key={key}
                style={{opacity: op, backgroundImage: `radial-gradient(${col} ${7 * s}px, transparent ${7.5 * s}px)`, backgroundSize: `${44 * s}px ${44 * s}px`, transform: `rotate(${l.angle_deg ?? 0}deg) scale(1.5)`}}
              />
            );
            return ctx.sys.legibility?.quiet_dots ? <AbsoluteFill key={key} data-pattern="dots">{dots}</AbsoluteFill> : dots;
          }
          case 'stripes':
            return (
              <AbsoluteFill
                key={key}
                style={{opacity: op, background: `repeating-linear-gradient(${l.angle_deg ?? 45}deg, ${col} 0 ${22 * s}px, transparent ${22 * s}px ${44 * s}px)`}}
              />
            );
          case 'grid':
            return (
              <AbsoluteFill
                key={key}
                style={{
                  opacity: op,
                  backgroundImage: `linear-gradient(${col} 2px, transparent 2px), linear-gradient(90deg, ${col} 2px, transparent 2px)`,
                  backgroundSize: `${60 * s}px ${60 * s}px`,
                }}
              />
            );
          case 'waves': {
            const w = 160 * s;
            const h = 48 * s;
            const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='${w}' height='${h}'><path d='M0 ${h / 2} Q ${w / 4} 0 ${w / 2} ${h / 2} T ${w} ${h / 2}' fill='none' stroke='${col}' stroke-width='${5 * s}' stroke-linecap='round'/></svg>`;
            return (
              <AbsoluteFill
                key={key}
                style={{opacity: op, backgroundImage: `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`, backgroundSize: `${w}px ${h}px`, transform: `rotate(${l.angle_deg ?? 0}deg) scale(1.6)`}}
              />
            );
          }
          case 'pattern_image':
            return l.image ? (
              <AbsoluteFill key={key} style={{opacity: op, backgroundImage: `url("${asset(l.image)}")`, backgroundSize: `${520 * s}px auto`, transform: `rotate(${l.angle_deg ?? 0}deg) scale(1.4)`}} />
            ) : null;
          case 'blobs': {
            const r = prng(`${ctx.sys.id}-blobs-${i}`);
            return (
              <AbsoluteFill key={key} style={{opacity: op}}>
                {[0, 1, 2].map((k) => {
                  const d = (420 + r() * 380) * s;
                  return (
                    <div
                      key={k}
                      style={{position: 'absolute', width: d, height: d, borderRadius: '42% 58% 63% 37% / 41% 44% 56% 59%', background: col, left: `${r() * 100}%`, top: `${r() * 100}%`, transform: `translate(-50%,-50%) rotate(${r() * 360}deg)`}}
                    />
                  );
                })}
              </AbsoluteFill>
            );
          }
          case 'confetti': {
            const r = prng(`${ctx.sys.id}-confetti-${i}`);
            return (
              <AbsoluteFill key={key} style={{opacity: op}}>
                {Array.from({length: 46}, (_, k) => {
                  const sz = (10 + r() * 22) * s;
                  const round = r() > 0.5;
                  return (
                    <div
                      key={k}
                      style={{position: 'absolute', left: `${r() * 100}%`, top: `${r() * 100}%`, width: sz, height: round ? sz : sz * 0.4, borderRadius: round ? '50%' : 4, background: col, transform: `rotate(${r() * 180}deg)`}}
                    />
                  );
                })}
              </AbsoluteFill>
            );
          }
          case 'grain':
            return (
              <AbsoluteFill key={key} style={{opacity: op, mixBlendMode: 'multiply'}}>
                <svg width="100%" height="100%">
                  <filter id={`grain-${i}`}>
                    <feTurbulence type="fractalNoise" baseFrequency={0.9 / s} numOctaves={2} seed={3} />
                    <feColorMatrix type="saturate" values="0" />
                  </filter>
                  <rect width="100%" height="100%" filter={`url(#grain-${i})`} />
                </svg>
              </AbsoluteFill>
            );
          default:
            return null;
        }
      })}
    </>
  );
};

// ------------------------------------------------------------------ inline markup of body text
// `[[300 g]]` → chip · `**Av. Los Agustinos**` → strong (accent, caps) · `__«La Machiri»__` → bold,
// no wrap · `\n` → line break. Data stays plain text; the markers are the only markup.
// A line with a tab is a row of a list: the name on the left, what follows the tab (a price) on
// the right, on the name's first line.
const ROW_GAP_EM = 0.8;
// Short names do not push their prices to the far side: the list is a centred block, its longest
// name and its widest price this far apart.
const LIST_GAP_PX = 96;

// Where a name of a list takes two lines, its products stand further apart, so that they do
// not read as one paragraph: as far as the box lets them, up to this.
const LIST_AIR_PX = 16;
const LIST_AIR_STEP = 4;

const listWraps = (f: LoadedFace, texts: string[], size: number, width: number): boolean =>
  texts
    .flatMap((text) => text.split('\n'))
    .some((line) => {
      const [name = '', value = ''] = line.split('\t');
      return line.includes('\t') && measure(f, name, size) > width - (value ? ROW_GAP_EM * size + measure(f, value, size) : 0);
    });

const listWidth = (f: LoadedFace, texts: string[], size: number): number => {
  const rows = texts.flatMap((text) => text.split('\n')).filter((line) => line.includes('\t'));
  const widest = (part: number) => Math.max(0, ...rows.map((line) => measure(f, line.split('\t')[part] ?? '', size)));
  return Math.ceil(widest(0) + LIST_GAP_PX + widest(1)) + 2;
};

const Rich: React.FC<{ctx: Ctx; text: string; air?: number}> = ({ctx, text, air = 0}) => {
  if (text.includes('\t'))
    return (
      <>
        {text.split('\n').map((line, i) => {
          const [name = '', value = ''] = line.split('\t');
          return (
            <span key={i} style={{display: 'flex', alignItems: 'baseline', gap: `${ROW_GAP_EM}em`, textAlign: 'left', marginTop: i ? `calc(.12em + ${air}px)` : 0}}>
              <span style={{flex: 1, minWidth: 0}}>
                <Rich ctx={ctx} text={name} />
              </span>
              {value ? <span style={{whiteSpace: 'nowrap'}}>{value}</span> : null}
            </span>
          );
        })}
      </>
    );
  const b = ctx.comp.body ?? {};
  const out: React.ReactNode[] = [];
  const re = /\[\[(.+?)\]\]|\*\*(.+?)\*\*|__(.+?)__|\n/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] !== undefined)
      out.push(
        <strong key={k++} style={{display: 'inline-block', background: color(ctx, b.chip_fill, 'surface'), color: color(ctx, b.chip_ink, 'background'), padding: '0 .3em', borderRadius: '.2em', textShadow: 'none', fontWeight: 900}}>
          {m[1]}
        </strong>,
      );
    else if (m[2] !== undefined)
      out.push(
        <b key={k++} style={{color: color(ctx, b.strong_color, 'accent'), textTransform: b.strong_uppercase === false ? 'none' : 'uppercase', letterSpacing: '.04em'}}>
          {m[2]}
        </b>,
      );
    else if (m[3] !== undefined)
      out.push(
        <b key={k++} style={{whiteSpace: 'nowrap'}}>
          {m[3]}
        </b>,
      );
    else out.push(<br key={k++} />);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return <>{out}</>;
};

/** The width of the widest piece of a marked text that cannot break: a word, or a whole `__…__`. */
const widestWord = (ctx: Ctx, f: LoadedFace, text: string, size: number, weight: number | undefined, upper: boolean): number => {
  if (text.includes('\t'))
    return Math.max(
      0,
      ...text.split('\n').map((line) => {
        const [name = '', value = ''] = line.split('\t');
        const word = widestWord(ctx, f, name, size, weight, upper);
        return value ? word + ROW_GAP_EM * size + measure({...f, uppercase: upper}, value, size, weight) : word;
      }),
    );
  const plain = {...f, uppercase: upper};
  const strong = {...f, uppercase: upper || ctx.comp.body?.strong_uppercase !== false, letter_spacing_em: 0.04};
  return Math.max(
    0,
    ...text.split(/(\*\*.+?\*\*|__.+?__)/).flatMap((part) => {
      if (part.startsWith('__')) return [measure(plain, part.slice(2, -2), size, 700)];
      if (part.startsWith('**')) return wordsOf(part.slice(2, -2)).map((w) => measure(strong, w, size, 700));
      return wordsOf(part.replace(/\[\[|\]\]/g, '')).map((w) => measure(plain, w, size, weight));
    }),
  );
};

// ------------------------------------------------------------------ text items
/** `fitSize`, and `least` itself when that is what fits: its search steps over it. */
const fitDownTo = (ctx: Ctx, f: LoadedFace, text: string, width: number, max: number, least: number, weight?: number): number | null =>
  fitSize(f, text, width, max, least, weight) ?? (minText(ctx) && measure(f, text, least, weight) <= width ? least : null);

const Tag: React.FC<{ctx: Ctx; text: string; size: number; maxW: number}> = ({ctx, text, size, maxW}) => {
  const t = ctx.comp.tag ?? {};
  const f = ctx.faces.label;
  const v = t.variant ?? 'tilted_block';
  // padding .8em each side → the text gets maxW - 1.6em (+ shadow)
  const avail = maxW / 1.0 - 1.9 * size;
  const least = Math.max(size * 0.5, Math.min(size, stackText(ctx)));
  const oneLine = fitDownTo(ctx, f, text, avail, size, least, 900);
  // with a least size, a tag that does not fit on one line takes two instead of shrinking
  const lines = oneLine === null && minText(ctx) ? evenLines(f, text, 900) : [text];
  const fitted = lines.length > 1 ? fitDownTo(ctx, f, lines.reduce((a, b) => (measure(f, a, size, 900) > measure(f, b, size, 900) ? a : b)), avail, size, least, 900) : oneLine;
  if (fitted === null) ctx.emit({kind: 'scale', value: neededScale(avail, Math.max(...lines.map((l) => measure(f, l, size, 900))))});
  const s = fitted ?? least;
  const shown = lines.length > 1 ? lines.map((l, i) => <React.Fragment key={i}>{i ? <br /> : null}{caseOf(f, l)}</React.Fragment>) : caseOf(f, text);
  const fill = color(ctx, t.fill, 'accent');
  const ink = color(ctx, t.ink, 'on_accent');
  const base: React.CSSProperties = {...fontOf(f, s, 900), display: 'inline-block', whiteSpace: 'nowrap', lineHeight: lines.length > 1 ? 1.12 : 'normal'};
  if (v === 'pill') return <span style={{...base, background: fill, color: ink, padding: '.45em .9em', borderRadius: lines.length > 1 ? s : 999, boxShadow: hardShadow(ctx, 0, 6)}}>{shown}</span>;
  if (v === 'outline') return <span style={{...base, color: fill, padding: '.4em .8em', border: `${Math.max(3, s * 0.1)}px solid ${fill}`, borderRadius: ctx.sys.shapes?.radius_px ?? 0}}>{shown}</span>;
  if (v === 'underline') return <span style={{...base, color: fill, paddingBottom: '.2em', borderBottom: `${Math.max(4, s * 0.14)}px solid ${fill}`}}>{shown}</span>;
  if (v === 'plain') return <span style={{...base, color: fill}}>{shown}</span>;
  return (
    <span style={{...base, background: fill, color: ink, transform: `rotate(${tiltOf(ctx, Math.max(...lines.map((l) => measure(f, l, s, 900))) + 1.6 * s)}deg)`, padding: '.45em .8em', boxShadow: (ctx.sys.shapes?.shadow ?? 'hard') === 'none' ? 'none' : `.22em .22em 0 ${ctx.sys.colors.shadow}`}}>
      {shown}
    </span>
  );
};

const splitTitle = (text: string, how: 'first_word' | 'last_word' | 'none'): [string, string] => {
  const words = wordsOf(text);
  if (how === 'none' || words.length < 2) return [text.trim(), ''];
  if (how === 'last_word') return [words.slice(0, -1).join(' '), words[words.length - 1] ?? ''];
  return [words[0] ?? '', words.slice(1).join(' ')];
};

/** A text in the two lines whose longest is shortest. */
const evenLines = (f: LoadedFace, text: string, weight?: number): string[] => {
  const words = wordsOf(text);
  if (words.length < 2) return [text.trim()];
  const breaks = words.slice(1).map((_, i) => [words.slice(0, i + 1).join(' '), words.slice(i + 1).join(' ')]);
  const longest = (pair: string[]) => Math.max(...pair.map((l) => measure(f, l, 100, weight)));
  return breaks.reduce((best, pair) => (longest(pair) < longest(best) ? pair : best));
};

/** A text in `n` lines whose longest is as short as it can be. */
const inLines = (f: LoadedFace, words: string[], n: number): string[] => {
  if (n === 1) return [words.join(' ')];
  const longest = (lines: string[]) => Math.max(...lines.map((l) => measure(f, l, 100)));
  const ways = words.slice(0, words.length - n + 1).map((_, i) => [words.slice(0, i + 1).join(' '), ...inLines(f, words.slice(i + 1), n - 1)]);
  return ways.reduce((best, way) => (longest(way) < longest(best) ? way : best));
};

/** A line this much shorter than the other leaves a word alone. */
const ORPHAN_SHARE = 0.4;
/** A title that keeps this share of its size in few lines does not take one more. */
const FEW_LINES = 0.92;
/** From this size on a title casts the whole shadow (`legibility.clean_title_shadow`). */
const WHOLE_SHADOW = 120;
/** Under this contrast with its shadow a letter and its shadow read as one stain. */
const SHADOW_APART = 1.6;

/** `scale` = how much its stack shrank: what the outline rule reads is the size really drawn. */
const Headline: React.FC<{ctx: Ctx; text: string; size: number; maxW: number; scale: number}> = ({ctx, text, size, maxW, scale}) => {
  const h = ctx.comp.headline ?? {};
  const f = ctx.faces.display;
  const explicit = text.split('|');
  // one bar sets the two lines; with more, no bar is a break and none may be drawn
  const whole = explicit.length > 2 ? explicit.map((part) => part.trim()).filter(Boolean).join(' ') : text;
  const [l1, l2] = explicit.length === 2 ? [explicit[0]!.trim(), explicit[1]!.trim()] : splitTitle(whole, h.split ?? 'first_word');
  let lines = [l1, l2].filter(Boolean);
  if (ctx.sys.legibility?.balance_title && explicit.length !== 2) {
    const widths = lines.map((l) => measure(f, l, size * 0.6));
    const orphan = widths.length === 2 && wordsOf(whole).length > 2 && Math.min(...widths) < ORPHAN_SHARE * Math.max(...widths);
    if (orphan || widths.some((w) => w > maxW)) lines = evenLines(f, whole);
  }
  // the widest faces need less than that share for a line of 16 letters, still well read
  const titleLeast = leastTitle(ctx) || (minText(ctx) ? Math.min(size, stackText(ctx)) : size * 0.4);
  const most = ctx.sys.legibility?.title_lines ?? 2;
  if (most > 2) {
    // a long title takes one more line before it shrinks; its stack lowers `size` until it fits
    const across = (way: string[]) => Math.min(size, ...way.map((l) => (size * maxW) / measure(f, l, size)));
    const words = wordsOf(whole.replaceAll('|', ' '));
    for (let n = 3; n <= Math.min(most, words.length) && across(lines) < Math.max(titleLeast, size * FEW_LINES); n++) {
      const way = inLines(f, words, n);
      if (across(way) > across(lines)) lines = way;
    }
  }
  const last = lines.length - 1;
  const sizes = lines.map((l) => {
    const fitted = fitDownTo(ctx, f, l, maxW, size, titleLeast);
    // a title already at its least size has nothing left to give: the piece must not pass
    if (fitted === null) ctx.emit({kind: 'scale', value: (leastTitle(ctx) ? MIN_STACK_SCALE : 1) * neededScale(maxW, measure(f, l, size))});
    return fitted ?? titleLeast;
  });
  const s = Math.min(...sizes);
  const first = color(ctx, h.first_color, 'ink');
  const second = color(ctx, h.second_color, 'accent');
  const clean = ctx.sys.legibility?.clean_title_shadow === true;
  const cast = clean ? Math.min(1, (s / WHOLE_SHADOW) ** 1.5) : 1;
  const shadow = h.shadow === false || (ctx.sys.shapes?.shadow ?? 'hard') === 'none' ? 'none' : `0 ${7 * cast}px 0 ${ctx.sys.colors.shadow}, 0 ${14 * cast}px ${30 * cast}px ${alpha(deep(ctx), 0.5)}`;
  // an outline is only read when large, in full contrast and in a face with no seams inside its
  // letters; otherwise its colour fills them
  const rules = ctx.sys.legibility;
  const outlined = (!minText(ctx) || !seamsIn(f, lines[last || 1] ?? '')) && s * scale >= (rules?.outline_min_px ?? 0) && (!rules?.outline_min_contrast || leastContrast(parseHex(second), ctx.tones) >= rules.outline_min_contrast);
  const variant = h.variant === 'outline_second' && !outlined ? 'two_tone_stacked' : (h.variant ?? 'two_tone_stacked');
  const lineHeight = f.line_height ?? 0.98;
  /** The band holds its own letters whole, accents and tails; the stack leaves it room (LINE_AIR). */
  const bandPadding = (i: number): string => {
    if (!minText(ctx)) return '0 .12em';
    const own = inkOf(f, lines[i] ?? '', s);
    const baseline = (lineHeight * s - own.ascent - own.descent) / 2 + own.ascent;
    const [top, bottom] = [own.up - baseline, own.down + baseline - lineHeight * s].map((over) => Math.ceil(Math.max(0, over + s * 0.06)));
    return `${top}px .12em ${bottom}px`;
  };
  const plain = (ink: string): React.CSSProperties => ({color: ink, ...(clean && leastContrast(parseHex(ink), [parseHex(ctx.sys.colors.shadow)]) < SHADOW_APART ? {textShadow: 'none'} : {})});
  const lineStyle = (i: number): React.CSSProperties => {
    if (i === 0 || i < last) return plain(first);
    if (variant === 'single_color') return plain(first);
    if (variant === 'outline_second') return {color: 'transparent', WebkitTextStroke: `${Math.max(2, s * 0.035)}px ${second}`, textShadow: 'none'};
    if (variant === 'highlight_second')
      return {padding: bandPadding(i),color: color(ctx, ctx.comp.tag?.ink, 'on_accent'), background: second, display: 'inline-block', textShadow: 'none', transform: `rotate(${tiltOf(ctx, measure(f, lines[i] ?? '', s), s * 0.1, 0.5)}deg)`};
    return plain(second);
  };
  return (
    <div style={{...fontOf(f, s), lineHeight, textShadow: shadow, whiteSpace: 'nowrap'}}>
      {lines.map((l, i) => (
        <div key={i} data-line={i}>
          <span style={lineStyle(i)}>{caseOf(f, l)}</span>
        </div>
      ))}
    </div>
  );
};

type Price = {amount: string; symbol?: string; code?: string; secondary?: string};

const FLAG_CLIP: Record<FlagShape, string> = {
  pennant: 'polygon(0 0,100% 0,93% 50%,100% 100%,0 100%)',
  double: 'polygon(4% 0,96% 0,100% 50%,96% 100%,4% 100%,0 50%)',
  arrow: 'polygon(0 0,96% 0,100% 50%,96% 100%,0 100%)',
  rect: 'none',
};
/** Under `legibility` a tip is never deeper than the padding beside the text, which on a long line
 * is less than its share of the banner: the notch of a pennant does not reach a letter. `sides` is
 * what a slim banner keeps of that padding. */
const clearClip = (shape: FlagShape, sides: number): string => {
  const [notch, tip] = [`min(7%,${0.6 * sides}em)`, `min(4%,${0.7 * sides}em)`];
  if (shape === 'pennant') return `polygon(0 0,100% 0,calc(100% - ${notch}) 50%,100% 100%,0 100%)`;
  if (shape === 'double') return `polygon(${tip} 0,calc(100% - ${tip}) 0,100% 50%,calc(100% - ${tip}) 100%,${tip} 100%,0 50%)`;
  return shape === 'arrow' ? `polygon(0 0,calc(100% - ${tip}) 0,100% 50%,calc(100% - ${tip}) 100%,0 100%)` : 'none';
};
const FLAG_PAD: Record<FlagShape, [number, number, number, number]> = {
  pennant: [0.16, 0.8, 0.2, 0.35],
  double: [0.18, 0.9, 0.22, 0.9],
  arrow: [0.18, 0.9, 0.22, 0.4],
  rect: [0.16, 0.5, 0.2, 0.5],
};

/** The banner shared by price and flag: pieces = [text, isSmall][] */
const Banner: React.FC<{ctx: Ctx; shape: FlagShape; size: number; pieces: Array<[string, 'big' | 'small' | 'code']>; smallEm: number; fill: string; ink: string; tiltDeg: number; footer?: string; sides?: number}> = ({
  ctx,
  shape,
  size,
  pieces,
  smallEm,
  fill,
  ink,
  tiltDeg,
  footer,
  sides = 1,
}) => {
  const [pt, pr, pb, pl] = FLAG_PAD[shape];
  const d = ctx.faces.display;
  const b = ctx.faces.body;
  const kind = ctx.sys.shapes?.shadow ?? 'hard';
  const spacing = amountSpacing(ctx, -0.04, ...pieces.filter(([, k]) => k === 'big').map(([t]) => t));
  const line = pieces.map(([t, k], i) =>
    k === 'big' ? (
      <React.Fragment key={i}>{caseOf(d, t)}</React.Fragment>
    ) : k === 'code' ? (
      <span key={i} {...readable(ctx, b, 'code', 900)} style={{fontFamily: b.css, fontWeight: 900, fontSize: `${codeEm(ctx, b, 0.26, size)}em`, letterSpacing: '.08em', marginLeft: '.35em', alignSelf: 'center'}}>
        {t}
      </span>
    ) : (
      <small key={i} style={{fontFamily: b.css, fontWeight: 900, fontSize: `${partEm(ctx, smallEm, size)}em`, letterSpacing: 0, margin: i > 0 ? '0 .25em' : 0}}>
        {t}
      </small>
    ),
  );
  return (
    <div
      style={{
        display: 'inline-flex',
        ...(footer ? {flexDirection: 'column', alignItems: 'center'} : {alignItems: 'baseline', gap: '.1em'}),
        background: fill,
        color: ink,
        padding: `${pt}em ${pr * sides}em ${pb}em ${pl * sides}em`,
        clipPath: minText(ctx) ? clearClip(shape, sides) : FLAG_CLIP[shape],
        borderRadius: shape === 'rect' ? (ctx.sys.shapes?.radius_px ?? 0) * 0.6 : 0,
        fontFamily: d.css,
        fontWeight: d.weight,
        fontSize: size,
        whiteSpace: 'nowrap',
        transform: `rotate(${tiltDeg}deg)`,
        letterSpacing: `${spacing}em`,
        lineHeight: 'normal',
        filter: kind === 'none' ? 'none' : kind === 'soft' ? `drop-shadow(0 10px 18px ${alpha(deep(ctx), 0.4)})` : `drop-shadow(8px 8px 0 ${ctx.sys.colors.shadow})`,
      }}
    >
      {footer ? <div style={{display: 'flex', alignItems: 'baseline', gap: '.1em', lineHeight: 1.05}}>{line}</div> : line}
      {footer ? <span {...readable(ctx, b, 'code', 900)} style={{fontFamily: b.css, fontWeight: 900, fontSize: `${codeEm(ctx, b, 0.26, size)}em`, letterSpacing: '.08em', lineHeight: 1.1}}>{footer}</span> : null}
    </div>
  );
};

/** width of a banner at size s (approximation of the drawn box, measured with the real faces) */
const bannerWidth = (ctx: Ctx, shape: FlagShape, pieces: Array<[string, 'big' | 'small' | 'code']>, s: number, smallEm: number, sides = 1): number => {
  const [, pr, , pl] = FLAG_PAD[shape];
  let w = (pr + pl) * sides * s;
  const spacing = amountSpacing(ctx, -0.04, ...pieces.filter(([, k]) => k === 'big').map(([t]) => t));
  pieces.forEach(([t, k], i) => {
    if (k === 'big') w += measure({...ctx.faces.display, letter_spacing_em: spacing}, caseOf(ctx.faces.display, t), s);
    else if (k === 'code') w += measure({...ctx.faces.body, letter_spacing_em: 0.08}, t, s * codeEm(ctx, ctx.faces.body, 0.26, s), 900) + 0.35 * s;
    else w += measure({...ctx.faces.body, letter_spacing_em: 0}, t, s * partEm(ctx, smallEm, s), 900) + (i > 0 ? 0.5 * partEm(ctx, smallEm, s) * s : 0);
    if (i > 0) w += 0.1 * s;
  });
  // the pointed tips carry no text and may bleed past the box (gen.py's banners do)
  const tips: Record<FlagShape, number> = {pennant: 0.04, double: 0.08, arrow: 0.04, rect: 0};
  return (w + 12) * (1 - tips[shape]);
};

const piecesOf = (text: string): Array<[string, 'big' | 'small' | 'code']> => {
  // `4:00 PM <<a>> 11:00 PM` → small «a»
  const out: Array<[string, 'big' | 'small' | 'code']> = [];
  text.split(/(<<.+?>>)/).forEach((p) => {
    if (!p) return;
    if (p.startsWith('<<')) out.push([p.slice(2, -2), 'small']);
    else out.push([p.trim(), 'big']);
  });
  return out.filter(([t]) => t.length > 0);
};

/** The largest size from `from` down to `to` at which `width` fits in `maxW`; null when none does. */
const largest = (from: number, to: number, maxW: number, width: (s: number) => number): number | null => {
  for (let s = Math.floor(from); s >= to; s--) if (width(s) <= maxW) return s;
  return null;
};

/** A price circle's widest diameter, in sizes of its price. */
const WIDEST_CIRCLE = 3.2;
/** Under `clean_price`, the least air between an amount and the edge of its circle, in diameters. */
const CIRCLE_AIR = 0.07;
/** How far the ink of a line of figures goes from its middle, in sizes. */
const HALF_FIGURE = 0.37;
/** A circle keeps its price only while the amount has at least this share of its size. */
const CIRCLE_SHARE = 0.75;
/** Below this share of its size a price gives its code a line of its own. */
const CODE_BELOW = 0.75;
/** Below this one, in its colour alone it reads as one more line of text: it takes a banner. */
const PLAIN_BELOW = 0.6;
/** What a banner in a narrow column keeps of its side padding. */
const SLIM = 0.6;

const PriceItem: React.FC<{ctx: Ctx; price: Price; size: number; maxW: number; shape?: FlagShape | null; align: string; refBelow?: boolean; base?: number; round?: boolean}> = ({ctx, price, size, maxW, shape, align, refBelow: below, base = size, round = true}) => {
  if (!price.amount) return null; // no catalog price in the data: nothing to draw, nothing lost
  const p = ctx.comp.price ?? {};
  let variant = p.variant ?? 'flag';
  const fill = color(ctx, p.fill, 'accent');
  const ink = color(ctx, p.ink, 'on_accent');
  const amountOnly: Array<[string, 'big' | 'small' | 'code']> = [];
  if (price.symbol) amountOnly.push([price.symbol, 'small']);
  amountOnly.push([price.amount, 'big']);
  let pieces = amountOnly;
  if (price.code && p.show_code !== false) pieces = [...amountOnly, [price.code, 'code']];
  const refFace = {...ctx.faces.display, letter_spacing_em: -0.02};
  const refSize = Math.round(30 * partEm(ctx, 1, 30));
  const besideW = price.secondary && !below ? measure(refFace, price.secondary, refSize) + 1.2 * refSize + 30 + 8 : 0;
  const least = minText(ctx) > 0;
  // a second price that leaves the first one no room goes under it
  const refBelow = below || (least && besideW > 0 && largest(size, base * CODE_BELOW, maxW, (s) => bannerWidth(ctx, 'rect', amountOnly, s, 0.45) + besideW) === null);
  const refW = refBelow ? 0 : besideW;
  const symbolEm = (a: number) => partEm(ctx, 0.45, a);
  const room = maxW - (refW ? refW + 30 : 0);
  /** The amount's size in a circle `across` px wide: with a least size, the symbol counts too. */
  const amountIn = (across: number): number | null => {
    if (!least) return across > 0 ? fitSize(ctx.faces.display, price.amount, across * 0.78, size, 10) : null;
    const face = {...ctx.faces.display, letter_spacing_em: amountSpacing(ctx, -0.04, price.amount)};
    const wide = (a: number) => measure(face, price.amount, a) + (price.symbol ? measure(face, price.symbol, a * symbolEm(a)) : 0);
    if (!ctx.sys.legibility?.clean_price) return largest(size, stackText(ctx), across * 0.9, wide);
    // the code under it moves the amount up, where the circle is narrower: its corners say what fits
    const under = price.code && p.show_code !== false ? (size * codeEm(ctx, ctx.faces.label, 0.24, size)) / 2 : 0;
    return largest(size, stackText(ctx), across * (0.5 - CIRCLE_AIR), (a) => Math.hypot(wide(a) / 2, under + a * HALF_FIGURE));
  };
  // an amount the circle would draw small takes the plain banner, which has the whole width
  if (least && variant === 'circle' && (!round || (amountIn(Math.min(room, size * WIDEST_CIRCLE)) ?? 0) < base * CIRCLE_SHARE)) variant = 'badge';
  const sh: FlagShape = shape ?? (variant === 'flag' ? 'pennant' : 'rect');
  /** A plain price has no banner around it: all the width is for its characters. */
  const plainWidth = (s: number): number => {
    const face = {...ctx.faces.display, letter_spacing_em: amountSpacing(ctx, -0.03, price.amount)};
    const codeAt = codeEm(ctx, ctx.faces.display, 0.26, s);
    const code = {...ctx.faces.display, letter_spacing_em: 0.08};
    const small = (t: string, em: number) => measure(face, t, s * partEm(ctx, em, s));
    return pieces.reduce((w, [t, k]) => w + (k === 'big' ? measure(face, t, s) : k === 'small' ? small(t, 0.5) : measure(code, t, s * codeAt) + 0.3 * s * codeAt), 4);
  };
  const at = (s: number) => (least && variant === 'plain' ? plainWidth(s) : bannerWidth(ctx, sh, pieces, s, 0.45, slim ? SLIM : 1)) + refW;
  let s = size;
  let footer: string | undefined;
  let slim = false;
  if (least) {
    s = largest(size, stackText(ctx), maxW, at) ?? 0;
    if (s < base * CODE_BELOW && price.code && p.show_code !== false && variant !== 'circle') {
      footer = price.code;
      pieces = amountOnly;
      s = largest(size, stackText(ctx), maxW, at) ?? 0;
    }
    if (variant === 'plain' && s < base * PLAIN_BELOW) variant = 'badge';
    if (footer && sh === 'rect' && variant !== 'plain') {
      slim = true;
      s = largest(size, stackText(ctx), maxW, at) ?? 0;
    }
    if (!s && price.symbol && variant !== 'circle') {
      // the widest faces: «9.999.999» over «Bs. VES», as it is also written by hand
      footer = [price.symbol.trim(), footer].filter(Boolean).join(' ');
      pieces = [[price.amount, 'big']];
      s = largest(size, stackText(ctx), maxW, at) ?? 0;
    }
  } else {
    for (let i = 0; i < 5 && at(s) > maxW; i++) s = Math.floor((s * maxW) / at(s)) - 1;
  }
  if (variant === 'circle' && least) s = size; // the circle has its own fit, below
  else if (at(s) > maxW || s < (least ? stackText(ctx) : size * 0.45)) {
    // never a cut price: drop it whole and say so
    ctx.emit({kind: 'price', drawn: false, amount: price.amount, width: Math.round(maxW)});
    return null;
  }
  const refWide = price.secondary ? measure(refFace, price.secondary, refSize) + 1.2 * refSize : 0;
  if (least && refWide > maxW) ctx.emit({kind: 'scale', value: neededScale(maxW, refWide)});
  const ref = price.secondary ? (
    <span
      style={{display: 'inline-block', whiteSpace: 'nowrap', background: color(ctx, 'surface'), color: color(ctx, 'background'), fontFamily: refFace.css, fontWeight: refFace.weight, fontSize: refSize, letterSpacing: '-.02em', padding: '.3em .6em', borderRadius: '.3em', transform: `rotate(${tiltOf(ctx, refWide, 10)}deg)`, boxShadow: hardShadow(ctx, 6, 6), lineHeight: 'normal'}}
    >
      {price.secondary}
    </span>
  ) : null;
  const side = align === 'center' ? 'center' : align === 'right' ? 'flex-end' : 'flex-start';
  const row: React.CSSProperties = refBelow
    ? {display: 'flex', flexDirection: 'column', alignItems: side, gap: 18}
    : {display: 'flex', alignItems: 'center', gap: 30, justifyContent: side};
  if (variant === 'circle') {
    // the second price sits beside the circle, so the circle gets what it leaves
    let d = Math.min(room, s * (least ? 2.4 : 3.2));
    // a wide face needs a bigger circle before its amount is big enough
    while (least && d < Math.min(room, s * WIDEST_CIRCLE) && (amountIn(d) ?? 0) < base * CIRCLE_SHARE) d = Math.min(room, s * WIDEST_CIRCLE, d + 6);
    const amountSize = amountIn(d);
    if (amountSize === null) {
      ctx.emit({kind: 'price', drawn: false, amount: price.amount, width: Math.round(d * 0.78)});
      return null;
    }
    ctx.emit({kind: 'price', drawn: true, amount: price.amount});
    return (
      <div data-circle="" style={row}>
        <div style={{flex: 'none', width: d, height: d, borderRadius: '50%', background: fill, color: ink, display: 'grid', placeContent: 'center', textAlign: 'center', transform: `rotate(${tilt(ctx) * 2}deg)`, boxShadow: hardShadow(ctx, 10, 12), fontFamily: ctx.faces.display.css, fontWeight: ctx.faces.display.weight, lineHeight: 1}}>
          <span style={{fontSize: amountSize, letterSpacing: least ? `${amountSpacing(ctx, -0.04, price.amount)}em` : undefined}}>
            {price.symbol ? <small style={{fontSize: `${symbolEm(amountSize)}em`}}>{price.symbol}</small> : null}
            {price.amount}
          </span>
          {price.code && p.show_code !== false ? <span {...readable(ctx, ctx.faces.label, 'code', 900)} style={{fontFamily: ctx.faces.label.css, fontWeight: 900, fontSize: s * codeEm(ctx, ctx.faces.label, 0.24, s), letterSpacing: '.1em'}}>{price.code}</span> : null}
        </div>
        {ref}
      </div>
    );
  }
  ctx.emit({kind: 'price', drawn: true, amount: price.amount});
  if (variant === 'plain') {
    return (
      <div style={refBelow ? row : {display: 'flex', alignItems: 'center', gap: 30, justifyContent: align === 'center' ? 'center' : 'flex-start'}}>
        <span style={{fontFamily: ctx.faces.display.css, fontWeight: ctx.faces.display.weight, fontSize: s, color: fill, whiteSpace: 'nowrap', letterSpacing: `${amountSpacing(ctx, -0.03, price.amount)}em`, lineHeight: 1, textShadow: hardShadow(ctx, 0, 5)}}>
          {pieces.some(([, k]) => k === 'small') ? <small style={{fontSize: `${partEm(ctx, 0.5, s)}em`}}>{price.symbol}</small> : null}
          {price.amount}
          {footer ? <small {...readable(ctx, ctx.faces.display, 'code')} style={{display: 'block', fontSize: `${codeEm(ctx, ctx.faces.display, 0.26, s)}em`, letterSpacing: '.08em'}}>{footer}</small> : null}
          {!footer && price.code && p.show_code !== false ? <small {...readable(ctx, ctx.faces.display, 'code')} style={{fontSize: `${codeEm(ctx, ctx.faces.display, 0.26, s)}em`, marginLeft: '.3em', letterSpacing: '.08em'}}>{price.code}</small> : null}
        </span>
        {ref}
      </div>
    );
  }
  const bannerShape: FlagShape = variant === 'flag' ? sh : 'rect';
  // the dashes lie flat under a card that is tilted: only bits of them were seen, at its corners
  const ticket = variant === 'ticket' && !ctx.sys.legibility?.clean_price;
  return (
    <div style={row}>
      <div style={ticket ? {outline: `4px dashed ${ink}`, outlineOffset: -14, display: 'inline-flex', borderRadius: (ctx.sys.shapes?.radius_px ?? 0) * 0.6} : {display: 'inline-flex'}}>
        <Banner ctx={ctx} shape={bannerShape} size={s} pieces={pieces} smallEm={0.45} fill={fill} ink={ink} tiltDeg={variant === 'badge' ? 0 : tiltOf(ctx, at(s) - refW)} footer={footer} sides={slim ? SLIM : 1} />
      </div>
      {ref}
    </div>
  );
};

const Chips: React.FC<{ctx: Ctx; items: string[]; size: number}> = ({ctx, items, size}) => {
  const c = ctx.comp.info_card ?? {};
  return (
    <div style={{display: 'flex', flexWrap: 'wrap', gap: '22px 18px'}}>
      {items.map((t, i) => (
        <span key={i} style={{background: color(ctx, c.fill, 'surface'), color: color(ctx, c.ink, 'on_surface'), borderRadius: (ctx.sys.shapes?.radius_px ?? 34) * 0.65, padding: '22px 30px', fontFamily: ctx.faces.body.css, fontWeight: 900, fontSize: size, boxShadow: hardShadow(ctx, 0, 8), lineHeight: 'normal'}}>
          {t}
        </span>
      ))}
    </div>
  );
};

const DEFAULT_SIZE: Record<StackItem['type'], number> = {tag: 30, headline: 112, body: 38, price: 96, flag: 84, note: 30, chips: 46};
const DEFAULT_GAP: Record<StackItem['type'], number> = {tag: 0, headline: 24, body: 20, price: 40, flag: 40, note: 30, chips: 30};

/** Letter spacing of a note, em, and of one whose longest word would not fit with it. */
const NOTE_SPACING = 0.16;
const TIGHT_NOTE = 0.02;
/** A stack over its box by more than this gives up title and hours, its two large lines, before
 * its small texts shrink with them. */
const TITLE_FIRST = 0.95;
const TITLE_STEP = 0.92;
const LEAST_TITLE = 0.6;
/** How much of its extra size a price gives back at a time (`grow_to`). */
const GROW_STEP = 0.1;
/** The share of its box a stack with a grown price fills: the rest is its air. */
const GROWN_FILL = 0.92;
/** Air a grown price adds above itself, in shares of what it grew. */
const GROWN_GAP = 0.25;
/** Least air between the ink of two texts, px: a hard shadow under the first still clears it. */
const LINE_AIR = 12;
/**
 * One spacing rule for every line of a stack: an accent, a tilde or a tail never meets the text
 * above or below, whatever the font. Only what would meet is moved down, by what it needs.
 */
const spaceLines = (stack: HTMLElement): (() => void) => {
  const texts = inkedTexts(stack);
  const before = new Map<HTMLElement, string>();
  let moved = 0;
  texts.forEach((text, i) => {
    const here = text.shapes.map((p): Polygon => p.map(([x, y]) => [x, y + moved]));
    // the first line of a title moves with its item: two margins would not add up
    const mover = i > 0 && text.el.dataset.line === '0' ? text.el.closest<HTMLElement>('[data-part="text"]')! : text.el;
    const needed = i === 0 ? 0 : Math.ceil(dropNeeded(texts.slice(0, i).flatMap((t) => t.shapes), here, LINE_AIR));
    if (needed > 0) {
      if (!before.has(mover)) before.set(mover, mover.style.marginTop);
      mover.style.marginTop = `${(parseFloat(mover.style.marginTop) || 0) + needed}px`;
    }
    moved += needed;
    text.shapes = needed ? here.map((p) => p.map(([x, y]) => [x, y + needed])) : here;
  });
  return () => before.forEach((margin, el) => (el.style.marginTop = margin));
};

const TextStack: React.FC<{ctx: Ctx; block: Block; boxPx: {w: number; h: number}}> = ({ctx, block, boxPx}) => {
  const ref = useRef<HTMLDivElement>(null);
  const unspace = useRef<(() => void) | null>(null);
  const [titleShare, setTitleShare] = useState(1);
  const [grown, setGrown] = useState(block.items?.some((it) => it.grow_to) ? 1 : 0);
  const [round, setRound] = useState(true);
  const [air, setAir] = useState(LIST_AIR_PX);
  const [scale, setScale] = useState(1);
  const [handle] = useState(() => delayRender('brand_still text stack fit'));
  const align = block.align ?? 'left';
  const titleSize = (block.items ?? []).find((it) => it.type === 'headline')?.size || DEFAULT_SIZE.headline;
  const leastShare = leastTitle(ctx) ? leastTitle(ctx) / titleSize : LEAST_TITLE;
  useLayoutEffect(() => {
    const el = ref.current;
    // the air of a list gives way before anything shrinks
    if (el && scale === 1 && air > 0 && el.querySelector('[data-air]') && el.scrollHeight > boxPx.h) {
      setAir(Math.max(0, air - LIST_AIR_STEP));
      return;
    }
    if (el && scale === 1 && minText(ctx)) {
      unspace.current?.();
      unspace.current = spaceLines(el);
      if (grown > 0 && el.scrollHeight > boxPx.h * GROWN_FILL) {
        setGrown(Math.max(0, grown - GROW_STEP));
        return;
      }
      if (round && leastTitle(ctx) && el.scrollHeight > boxPx.h && el.querySelector('[data-circle]')) {
        // a circle is twice as tall as a banner: it gives way before a name shrinks
        setRound(false);
        setGrown(block.items?.some((it) => it.grow_to) ? 1 : 0);
        return;
      }
      if (el.scrollHeight * TITLE_FIRST > boxPx.h && titleShare > leastShare && el.querySelector('[data-line]')) {
        setTitleShare(titleShare * TITLE_STEP);
        return;
      }
    }
    if (el && scale === 1 && ctx.narrow && block.wide_photo_box && el.scrollHeight * MIN_STACK_SCALE > boxPx.h) return ctx.narrow();
    if (el && scale === 1 && el.scrollHeight > boxPx.h + 1) {
      ctx.emit({kind: 'scale', value: boxPx.h / el.scrollHeight});
      setScale(boxPx.h / el.scrollHeight);
      return;
    }
    continueRender(handle);
  }, [scale, titleShare, grown, round, air, boxPx.h, handle, ctx.emit]);
  const maxW = boxPx.w;
  // every list of the stack takes one width, so that its sections line up
  const stackRows = (block.items ?? []).map((it) => str((it.slot ? get(ctx.content, it.slot) : it.text) ?? ''));
  const nodes = (block.items ?? []).map((it, i) => {
    const raw = it.slot ? get(ctx.content, it.slot) : it.text;
    if (raw === undefined || raw === null || raw === '') return null;
    const other = it.size_with ? get(ctx.content, it.size_with.slot) : undefined;
    const asked = it.size_with && other ? it.size_with.size : it.size && it.size > 0 ? it.size : DEFAULT_SIZE[it.type];
    const extra = it.grow_to ? Math.max(0, it.grow_to - asked) * grown : 0;
    const size = it.type === 'headline' ? Math.max(asked * titleShare, leastTitle(ctx)) : it.type === 'flag' ? asked * (leastTitle(ctx) ? Math.max(titleShare, LEAST_TITLE) : titleShare) : asked + extra;
    const own = it.space_before !== undefined && it.space_before >= 0 ? it.space_before : DEFAULT_GAP[it.type];
    const gap = i === 0 ? 0 : own + extra * GROWN_GAP;
    let node: React.ReactNode = null;
    if (it.type === 'tag') node = <Tag ctx={ctx} text={str(raw)} size={size} maxW={maxW} />;
    else if (it.type === 'headline') node = <Headline ctx={ctx} text={str(raw)} size={size} maxW={maxW} scale={scale} />;
    else if (it.type === 'body' || it.type === 'note') {
      const f = it.type === 'note' ? ctx.faces.label : ctx.faces.body;
      const ink = parseHex(color(ctx, 'ink'));
      // a word wider than the column would run over what is beside it
      const weight = it.type === 'note' ? 900 : undefined;
      const widestAt = (at: number, em: number) => widestWord(ctx, it.type === 'note' ? {...f, letter_spacing_em: em} : f, str(raw), at, weight, it.type === 'note' && f.uppercase === true);
      // a long handle does not break: it gives up its open spacing before anything else
      const spacing = minText(ctx) && widestAt(stackText(ctx), NOTE_SPACING) > maxW ? TIGHT_NOTE : NOTE_SPACING;
      const widest = (at: number) => widestAt(at, spacing);
      const lowest = it.type === 'body' ? leastBody(ctx, f) : minText(ctx);
      const most = it.type === 'body' ? readSize(ctx, f, size) : size;
      const written = minText(ctx) ? (largest(most, lowest, maxW, widest) ?? lowest) : size;
      // no smaller size is left: the piece must not pass with a word over what is beside it
      if (minText(ctx) && widest(written) > maxW) ctx.emit({kind: 'scale', value: MIN_STACK_SCALE * neededScale(maxW, widest(written))});
      // a stack that shrinks leaves a text already at its least size there; the column, as it is
      // drawn before the shrink, is that much wider
      const kept = scale < 1 && scale >= MIN_STACK_SCALE && written * scale < lowest;
      const at = kept ? (lowest * 1.001) / scale : written;
      const aside = kept ? (1 / scale - 1) * (align === 'center' ? 50 : align === 'right' ? 100 : 0) : 0;
      // a dark shadow around dark letters only blurs them
      const flat = (ctx.sys.shapes?.shadow ?? 'hard') === 'none' || (ctx.sys.legibility?.flat_dark_text === true && luminance(ink) < luminance(parseHex(ctx.sys.colors.background)));
      const listW = str(raw).includes('\t') ? listWidth(f, stackRows, at) : 0;
      const wraps = listW > 0 && listWraps(f, stackRows, at, Math.min(listW, maxW));
      node = (
        <p {...(it.type === 'body' ? readable(ctx, f, 'text') : {})} style={{...fontOf(f, at, it.type === 'note' ? 900 : undefined), ...(kept ? {width: `${100 / scale}%`} : {}), lineHeight: it.line_height ?? (it.type === 'note' ? 1.5 : (f.line_height ?? 1.38)), color: color(ctx, 'ink'), textShadow: flat ? 'none' : it.type === 'note' ? `0 2px 6px ${deep(ctx)}` : `0 3px 8px ${deep(ctx)}`, margin: kept ? `0 0 0 -${aside}%` : 0, textTransform: it.type === 'note' && f.uppercase ? 'uppercase' : 'none', ...(it.type === 'note' ? {letterSpacing: `${spacing}em`} : {}), ...(ctx.sys.legibility?.balance_title ? {textWrap: 'balance'} : {})}}>
          {str(raw).includes('\t') ? (
            <span {...(wraps ? {'data-air': ''} : {})} style={{display: 'block', width: listW, maxWidth: '100%', margin: '0 auto'}}>
              <Rich ctx={ctx} text={str(raw)} air={wraps ? air : 0} />
            </span>
          ) : (
            <Rich ctx={ctx} text={str(raw)} />
          )}
        </p>
      );
    } else if (it.type === 'price') {
      // the catalog price, formatted whole by Python; the second currency, when the business has
      // one loaded, is its own sibling slot `<…>.price_ref`, drawn as the owner wrote it (ADR 52 F2)
      const base = typeof raw === 'object' ? (raw as Price) : {amount: str(raw)};
      const pr: Price = {amount: str(base.amount), symbol: base.symbol, code: base.code};
      const refPath = it.slot && /(^|\.)price$/.test(it.slot) ? it.slot.replace(/price$/, 'price_ref') : null;
      const second = refPath ? get(ctx.content, refPath) : undefined;
      if (typeof second === 'string' && second.trim() !== '') pr.secondary = second.trim();
      node = <PriceItem ctx={ctx} price={pr} size={size} base={asked} maxW={maxW} shape={it.shape} align={align} refBelow={it.ref_below} round={round} />;
    } else if (it.type === 'flag') {
      const pieces = piecesOf(str(raw));
      const sh = it.shape ?? 'double';
      const smallEm = it.small_em ?? 0.45;
      let s = size;
      if (minText(ctx)) s = largest(size, stackText(ctx), maxW, (at) => bannerWidth(ctx, sh, pieces, at, smallEm)) ?? stackText(ctx);
      else for (let k = 0; k < 5 && bannerWidth(ctx, sh, pieces, s, smallEm) > maxW; k++) s = Math.floor((s * maxW) / bannerWidth(ctx, sh, pieces, s, smallEm)) - 1;
      const over = bannerWidth(ctx, sh, pieces, s, smallEm);
      if (over > maxW) ctx.emit({kind: 'scale', value: neededScale(maxW, over) * (s / size)});
      node = <Banner ctx={ctx} shape={sh} size={s} pieces={pieces} smallEm={smallEm} fill={color(ctx, ctx.comp.price?.fill, 'accent')} ink={color(ctx, ctx.comp.price?.ink, 'on_accent')} tiltDeg={tiltOf(ctx, over)} />;
    } else if (it.type === 'chips') {
      node = <Chips ctx={ctx} items={Array.isArray(raw) ? raw.map(str) : str(raw).split('·').map((x) => x.trim())} size={size} />;
    }
    return node ? (
      <div key={i} data-part="text" data-item={it.type} style={{marginTop: gap}}>
        {node}
      </div>
    ) : null;
  });
  const origin = `${align === 'center' ? 'center' : align === 'right' ? 'right' : 'left'} ${block.valign === 'bottom' ? 'bottom' : block.valign === 'center' ? 'center' : 'top'}`;
  return (
    <div style={{position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', justifyContent: block.valign === 'bottom' ? 'flex-end' : block.valign === 'center' ? 'center' : 'flex-start'}}>
      <div ref={ref} style={{textAlign: align, transform: scale === 1 ? undefined : `scale(${scale})`, transformOrigin: origin}}>
        {nodes}
      </div>
    </div>
  );
};

// ------------------------------------------------------------------ icons (ported from gen.py)
const ClockIcon: React.FC<{ctx: Ctx}> = ({ctx}) => (
  <svg viewBox="0 0 1000 1000" width="100%" height="100%">
    <circle cx="500" cy="500" r="330" fill={color(ctx, 'surface')} />
    <circle cx="500" cy="500" r="330" fill="none" stroke={color(ctx, 'accent')} strokeWidth="34" />
    <g stroke={color(ctx, 'background')} strokeWidth="22" strokeLinecap="round">
      <line x1="500" y1="225" x2="500" y2="265" />
      <line x1="500" y1="735" x2="500" y2="775" />
      <line x1="225" y1="500" x2="265" y2="500" />
      <line x1="735" y1="500" x2="775" y2="500" />
    </g>
    <g stroke={color(ctx, 'shadow')} strokeWidth="40" strokeLinecap="round">
      <line x1="500" y1="500" x2="500" y2="320" />
      <line x1="500" y1="500" x2="630" y2="575" />
    </g>
    <circle cx="500" cy="500" r="34" fill={color(ctx, 'background')} />
  </svg>
);
const SimpleIcon: React.FC<{ctx: Ctx; name: string}> = ({ctx, name}) => {
  const s = color(ctx, 'surface');
  const a = color(ctx, 'background');
  const paths: Record<string, React.ReactNode> = {
    pin: (
      <>
        <path d="M500 150c-150 0-255 112-255 250 0 185 255 455 255 455s255-270 255-455c0-138-105-250-255-250z" fill={s} />
        <circle cx="500" cy="400" r="120" fill={a} />
      </>
    ),
    card: (
      <>
        <rect x="190" y="290" width="620" height="420" rx="46" fill={s} transform="rotate(-8 500 500)" />
        <rect x="190" y="380" width="620" height="80" fill={a} transform="rotate(-8 500 500)" />
      </>
    ),
    chat: <path d="M500 175c-190 0-345 135-345 305 0 75 30 145 82 198l-42 150 160-62c44 16 94 24 145 24 190 0 345-135 345-310S690 175 500 175z" fill={s} />,
    bag: (
      <>
        <rect x="240" y="330" width="520" height="480" rx="40" fill={s} />
        <path d="M380 340v-60a120 120 0 0 1 240 0v60" fill="none" stroke={s} strokeWidth="40" />
      </>
    ),
    star: <path d="M500 150l100 220 240 25-180 160 52 235-212-122-212 122 52-235-180-160 240-25z" fill={s} />,
    heart: <path d="M500 830S180 620 180 400c0-110 85-190 185-190 65 0 110 35 135 80 25-45 70-80 135-80 100 0 185 80 185 190 0 220-320 430-320 430z" fill={s} />,
  };
  return (
    <svg viewBox="0 0 1000 1000" width="100%" height="100%">
      {paths[name] ?? null}
    </svg>
  );
};

// ------------------------------------------------------------------ blocks
// RECORTE-002 (spike m-25042530): `outline` = polygons in the photo's normalised coordinates
// (from a multimodal model). The REAL photo is masked by them (SVG mask, small feather) and
// cropped to their bounding box, so it behaves like a cut-out. `photo_size` = [w, h] in px.
type Photo = {photo?: string; cutout?: boolean; outline?: Array<Array<[number, number]>>; photo_size?: [number, number]; feather?: number};

const OutlinedPhoto: React.FC<{src: string; prod: Photo; shadow?: string; mirror?: string; contain?: {w: number; h: number}; part?: string}> = ({src, prod, shadow, mirror, contain, part = 'product'}) => {
  const polys = prod.outline ?? [];
  const xs = polys.flat().map((p) => p[0]);
  const ys = polys.flat().map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const [bw, bh] = [Math.max(x1 - x0, 1e-3), Math.max(y1 - y0, 1e-3)];
  const [pw, ph] = prod.photo_size ?? [1, 1];
  const feather = prod.feather ?? 0.0025;
  const width = contain ? Math.min(contain.w, (contain.h * bw * pw) / (bh * ph)) : 0;
  const place: React.CSSProperties = contain ? {left: (contain.w - width) / 2, top: (contain.h - (width * bh * ph) / (bw * pw)) / 2, width} : {left: 0, top: 0, width: '100%'};
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1" preserveAspectRatio="none">` +
    `<filter id="f" x="-0.05" y="-0.05" width="1.1" height="1.1"><feGaussianBlur stdDeviation="${feather}"/></filter>` +
    `<g filter="url(#f)" fill="white">${polys.map((poly) => `<polygon points="${poly.map(([x, y]) => `${x},${y}`).join(' ')}"/>`).join('')}</g></svg>`;
  const mask = `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`;
  return (
    <div data-part={part} data-outline={JSON.stringify({polys, bounds: [x0, y0, bw, bh], mirror: Boolean(mirror)})} style={{position: 'absolute', ...place, aspectRatio: `${bw * pw} / ${bh * ph}`, transform: mirror, filter: shadow}}>
      <div style={{position: 'absolute', inset: 0, overflow: 'hidden'}}>
        <Img
          src={src}
          style={{position: 'absolute', left: `${(-x0 / bw) * 100}%`, top: `${(-y0 / bh) * 100}%`, width: `${100 / bw}%`, height: `${100 / bh}%`, maskImage: mask, WebkitMaskImage: mask, maskSize: '100% 100%', WebkitMaskSize: '100% 100%', maskRepeat: 'no-repeat', WebkitMaskRepeat: 'no-repeat'}}
        />
      </div>
    </div>
  );
};

/** Air a cut-out keeps from the edge of the canvas and from a seal, px. */
const EDGE_AIR = 24;
const SEAL_AIR = 12;
/** What the ring of a frame leaves free inside it, in shares of the frame. */
const FRAME_AIR = 0.035;
type Frame = {box: Rect; radii: Array<[number, number]>; turn: number};
/** The corners of the blob of `shapeCss`, and as they are left when the block is mirrored. */
const BLOB: Array<[number, number]> = [[0.42, 0.41], [0.58, 0.44], [0.63, 0.56], [0.37, 0.59]];
const BLOB_MIRRORED = [BLOB[1]!, BLOB[0]!, BLOB[3]!, BLOB[2]!];
/** The inside of a product frame, less its ring and some air, as `shapeCss` draws it. */
const frameOf = (ctx: Ctx, variant: string, boxPx: {w: number; h: number}, d: number, border: number, mirror: boolean): Frame => {
  const card = variant === 'arch' || variant === 'rounded';
  const [w, h] = card ? [boxPx.w, boxPx.h] : [d, d];
  const corner = ctx.sys.shapes?.radius_px ?? 24;
  const outer: Array<[number, number]> =
    variant === 'arch'
      ? [[w / 2, w / 2], [w / 2, w / 2], [corner, corner], [corner, corner]]
      : variant === 'rounded'
        ? Array.from({length: 4}, () => [corner * 1.4, corner * 1.4])
        : variant === 'blob'
          ? (mirror ? BLOB_MIRRORED : BLOB).map(([x, y]): [number, number] => [x * w, y * h])
          : Array.from({length: 4}, () => [w / 2, h / 2]);
  // as CSS does when the corners do not fit in the sides
  const fit = Math.min(1, w / (outer[0]![0] + outer[1]![0]), h / (outer[1]![1] + outer[2]![1]), w / (outer[2]![0] + outer[3]![0]), h / (outer[3]![1] + outer[0]![1]));
  const air = border + d * FRAME_AIR;
  return {
    box: {x: (boxPx.w - w) / 2 + air, y: (boxPx.h - h) / 2 + air, w: w - 2 * air, h: h - 2 * air},
    radii: outer.map(([rx, ry]) => [Math.max(0, rx * fit - air), Math.max(0, ry * fit - air)]),
    turn: variant === 'rounded' ? tilt(ctx) : 0,
  };
};

/** Where a cut-out goes so that all of it is seen: inside its frame (or its box), on the canvas and
 * clear of the seals of the recipe. In px of the block's box, whose top left is `origin`. */
const wholePlace = (ctx: Ctx, shape: Silhouette, block: Block, origin: [number, number], boxPx: {w: number; h: number}, frame: Frame | null): Rect | null => {
  const [cx, cy] = [boxPx.w / 2, boxPx.h / 2];
  const turned = (x: number, y: number, deg: number): [number, number] => {
    const a = (deg * Math.PI) / 180;
    return [cx + (x - cx) * Math.cos(a) - (y - cy) * Math.sin(a), cy + (x - cx) * Math.sin(a) + (y - cy) * Math.cos(a)];
  };
  const seals = ctx.blocks.flatMap((b) => {
    const seal = b.type === 'stamp' ? sealOf(ctx, b) : null;
    if (!seal) return [];
    const d = Math.min(b.box[2] * W, b.box[3] * ctx.H);
    const wide = sealWidth(ctx, seal, d);
    const left = b.box[0] * W + (wide > d ? sealLeft(b, wide, d) : 0);
    const out = d * 0.052 + SEAL_AIR; // its ring
    return [{x: left + wide / 2, y: b.box[1] * ctx.H + d / 2, rx: wide / 2 + out, ry: d / 2 + out, turn: ((b.rotate_deg ?? -8) * Math.PI) / 180}];
  });
  const inside = ([x, y]: [number, number]): boolean => {
    if (frame && !inRounded(turned(x, y, -frame.turn), frame.box, frame.radii)) return false;
    if (!frame && (x < 0 || y < 0 || x > boxPx.w || y > boxPx.h)) return false;
    const [lx, ly] = block.rotate_deg ? turned(x, y, block.rotate_deg) : [x, y];
    const [px, py] = [lx + origin[0], ly + origin[1]];
    if (px < EDGE_AIR || py < EDGE_AIR || px > W - EDGE_AIR || py > ctx.H - EDGE_AIR) return false;
    return seals.every((s) => {
      const [dx, dy] = [px - s.x, py - s.y];
      const [u, v] = [dx * Math.cos(s.turn) + dy * Math.sin(s.turn), dy * Math.cos(s.turn) - dx * Math.sin(s.turn)];
      return (u / s.rx) ** 2 + (v / s.ry) ** 2 >= 1;
    });
  };
  // the part of the box on the canvas: its middle is where the product looks centred
  const [left, top] = [Math.max(0, EDGE_AIR - origin[0]), Math.max(0, EDGE_AIR - origin[1])];
  const area = {x: left, y: top, w: Math.min(boxPx.w, W - EDGE_AIR - origin[0]) - left, h: Math.min(boxPx.h, ctx.H - EDGE_AIR - origin[1]) - top};
  const mirrored = block.mirror ? {...shape, points: shape.points.map(([u, v]): [number, number] => [1 - u, v])} : shape;
  return area.w > 0 && area.h > 0 ? fitWhole(mirrored, area, inside) : null;
};

/** Px a whole photo leaves free to the edge of the canvas: its tilt and its shadow go there. */
const PHOTO_MARGIN = 32;
/** A photo with its background, seen whole (`legibility.whole_photo`): the frame takes the shape of
 * the photo, on the canvas, and the style's own window stays behind it as a plate. */
const WholePhoto: React.FC<{ctx: Ctx; src: string; aspect: number; variant: string; boxPx: {w: number; h: number}; origin: [number, number]; mirror?: string}> = ({ctx, src, aspect, variant, boxPx, origin, mirror}) => {
  const left = Math.max(0, PHOTO_MARGIN - origin[0]);
  const room = {w: Math.min(boxPx.w, W - PHOTO_MARGIN - origin[0]) - left, h: boxPx.h};
  const d = Math.min(room.w, room.h);
  const border = Math.round(d * 0.024);
  const h = Math.min(room.h - 2 * border, (room.w - 2 * border) / aspect);
  const w = h * aspect;
  // a corner is rounded only as much as it takes away nothing but background
  const soft = Math.min(w, h) * 0.12;
  const base = Math.min((ctx.sys.shapes?.radius_px ?? 24) * 1.4, soft);
  const radius = variant === 'arch' ? `${Math.min(w, h) * 0.2}px ${Math.min(w, h) * 0.2}px ${base}px ${base}px` : variant === 'blob' ? `${soft}px ${soft * 0.5}px ${soft}px ${soft * 0.6}px` : variant === 'disc' ? soft : base;
  const plate: React.CSSProperties | null = variant === 'disc' ? {width: d, height: d, borderRadius: '50%'} : variant === 'blob' ? {width: d, height: d, borderRadius: '42% 58% 63% 37% / 41% 44% 56% 59%'} : null;
  const ring = color(ctx, ctx.comp.product_frame?.ring, 'surface');
  return (
    <div style={{position: 'absolute', left, top: 0, width: room.w, height: room.h, display: 'grid', placeItems: 'center'}}>
      {plate ? <div style={{gridArea: '1 / 1', ...plate, background: alpha(ring, 0.28)}} /> : null}
      <div
        data-part="product"
        style={{
          gridArea: '1 / 1',
          boxSizing: 'content-box',
          width: w,
          height: h,
          border: `${border}px solid ${ring}`,
          borderRadius: radius,
          boxShadow: hardShadow(ctx, 0, Math.round(d * 0.034)),
          backgroundImage: `url("${src}")`,
          backgroundSize: '100% 100%',
          backgroundOrigin: 'content-box',
          transform: [variant === 'rounded' ? `rotate(${tiltOf(ctx, w)}deg)` : undefined, mirror].filter(Boolean).join(' ') || undefined,
        }}
      />
    </div>
  );
};

const ProductBlock: React.FC<{ctx: Ctx; block: Block; boxPx: {w: number; h: number}; origin: [number, number]}> = ({ctx, block, boxPx, origin}) => {
  const raw = get(ctx.content, block.slot ?? 'product');
  const prod: Photo = typeof raw === 'string' ? {photo: raw} : ((raw as Photo) ?? {});
  if (!prod.photo) return null;
  const pf = ctx.comp.product_frame ?? {};
  let v = pf.variant ?? 'cutout_glow';
  if (!prod.cutout && (v === 'cutout_glow' || v === 'cutout_sun')) v = 'disc';
  const src = asset(prod.photo);
  const mirror = block.mirror ? 'scaleX(-1)' : undefined;
  const aspect = ctx.sys.legibility?.whole_photo && !prod.cutout ? ctx.aspects[src] : undefined;
  if (aspect) return <WholePhoto ctx={ctx} src={src} aspect={aspect} variant={v} boxPx={boxPx} origin={origin} mirror={mirror} />;
  const contain = ctx.sys.legibility?.contain_cutout === true;
  const cut = v === 'cutout_glow' || v === 'cutout_sun';
  const castShadow = `drop-shadow(0 40px 40px ${alpha(deep(ctx), 0.63)})`;
  // under `contain_cutout`, all of the product is seen, with a frame around it or without one
  const shape = !contain || !prod.cutout ? null : prod.outline?.length ? silhouetteOfPolygons(prod.outline, prod.photo_size ?? [1, 1]) : (ctx.silhouettes[src] ?? null);
  const whole = (frame: Frame | null, shadow?: string): React.ReactNode => {
    const at = shape && wholePlace(ctx, shape, block, origin, boxPx, frame);
    if (!shape || !at) return null;
    const part = frame ? 'cutout' : 'product';
    if (prod.outline?.length)
      return (
        <div style={{position: 'absolute', left: at.x, top: at.y, width: at.w, height: at.h}}>
          <OutlinedPhoto src={src} prod={prod} mirror={mirror} contain={{w: at.w, h: at.h}} shadow={shadow} part={part} />
        </div>
      );
    const [bx, by, bw, bh] = shape.bounds;
    const [w, h] = [at.w / bw, at.h / bh];
    return <Img data-part={part} data-cutout={mirror ? 'mirror' : ''} src={src} style={{position: 'absolute', maxWidth: 'none', left: at.x - (mirror ? 1 - bx - bw : bx) * w, top: at.y - by * h, width: w, height: h, transform: mirror, filter: shadow}} />;
  };
  if (shape && cut) return whole(null, castShadow);
  if (prod.cutout && prod.outline?.length && (v === 'cutout_glow' || v === 'cutout_sun')) {
    return <OutlinedPhoto src={src} prod={prod} mirror={mirror} contain={contain ? boxPx : undefined} shadow={`drop-shadow(0 40px 40px ${alpha(deep(ctx), 0.63)})`} />;
  }
  if (prod.cutout && (v === 'cutout_glow' || v === 'cutout_sun')) {
    // Exactly gen.py's `.prod`: width of the box, natural height, soft drop shadow.
    return <Img data-part="product" data-cutout={mirror ? 'mirror' : ''} src={src} style={{position: 'absolute', left: 0, top: 0, width: '100%', ...(contain ? {height: '100%', objectFit: 'contain'} : {height: 'auto'}), transform: mirror, filter: `drop-shadow(0 40px 40px ${alpha(deep(ctx), 0.63)})`}} />;
  }
  const d = Math.min(boxPx.w, boxPx.h);
  const ring = color(ctx, pf.ring, 'surface');
  const border = Math.round(d * 0.028);
  const shapeCss: React.CSSProperties =
    v === 'arch'
      ? {width: boxPx.w, height: boxPx.h, borderRadius: `${boxPx.w / 2}px ${boxPx.w / 2}px ${(ctx.sys.shapes?.radius_px ?? 24)}px ${(ctx.sys.shapes?.radius_px ?? 24)}px`}
      : v === 'rounded'
        ? {width: boxPx.w, height: boxPx.h, borderRadius: (ctx.sys.shapes?.radius_px ?? 24) * 1.4, transform: `rotate(${tilt(ctx)}deg)`}
        : v === 'blob'
          ? {width: d, height: d, borderRadius: '42% 58% 63% 37% / 41% 44% 56% 59%'}
          : {width: d, height: d, borderRadius: '50%'};
  return (
    <div style={{position: 'absolute', inset: 0, display: 'grid', placeItems: 'center'}}>
      <div
        data-part="product"
        style={{
          ...shapeCss,
          border: `${border}px solid ${ring}`,
          boxShadow: hardShadow(ctx, 0, Math.round(d * 0.034)),
          ...(shape ? {} : {backgroundImage: `url("${src}")`, backgroundSize: 'cover', backgroundPosition: `${(block.focus?.[0] ?? 0.5) * 100}% ${(block.focus?.[1] ?? 0.5) * 100}%`}),
          transform: [shapeCss.transform, mirror].filter(Boolean).join(' ') || undefined,
        }}
      />
      {shape ? whole(frameOf(ctx, v, boxPx, d, border, block.mirror === true)) : null}
    </div>
  );
};

/** How much wider than tall a seal may get for a long word. */
const WIDEST_SEAL = 1.75;
/** A widened seal grows from its centre and stays on the canvas. */
const sealLeft = (block: Block, wide: number, d: number): number => {
  const at = block.box[0] * W;
  return Math.max(24, Math.min(W - 24 - wide, at - (wide - d) / 2)) - at;
};

type Seal = {big?: string; small?: string};
/** The share of its width a line can take in a seal; under `legibility`, clear of the points of a
 * star and of the waves of a scallop. */
const sealRoom = (ctx: Ctx): number => {
  const v = ctx.comp.stamp?.variant;
  return minText(ctx) && v === 'starburst' ? 0.74 : minText(ctx) && v === 'scallop' ? 0.8 : 0.86;
};
const sealOf = (ctx: Ctx, block: Block): Seal | null => {
  const raw = get(ctx.content, block.slot ?? 'product.stamp');
  return (ctx.comp.stamp?.variant ?? 'circle_ring') === 'none' || !raw || typeof raw !== 'object' ? null : (raw as Seal);
};
const sealWidth = (ctx: Ctx, {big, small}: Seal, d: number): number => {
  const [f, least] = [ctx.faces.display, minText(ctx)];
  const inked = (face: LoadedFace, text: string, size: number, weight?: number) => measure(face, text, size, weight) + 2 * overhang(face, text, size, weight);
  const needed = least ? Math.max(inked({...f, uppercase: false, letter_spacing_em: 0}, str(small), least + 1), inked({...f, letter_spacing_em: -0.06}, str(big), least + 6, 900)) / sealRoom(ctx) : 0;
  // a star may be wider than a circle: its lines have as much room as in one
  return Math.max(d, Math.min(needed, (d * WIDEST_SEAL * 0.86) / sealRoom(ctx)));
};

/** The share of a landscape photo that the corners of its seal may take; the ink of a round seal,
 * which the report measures, is about two thirds of it. */
const SEAL_ON_PHOTO = 0.1;
/** Whether the seal, which grows to the left for a long word, covers too much of the photo. */
const coversPhoto = (ctx: Ctx, {box: [px, py, pw, ph]}: Block, aspect: number, stamp: Block): boolean => {
  const [x, y, w, h] = stamp.box;
  const [seal, d] = [sealOf(ctx, stamp), Math.min(w * W, h * ctx.H)];
  if (!seal) return false;
  const wide = Math.min(pw * W, ph * ctx.H * aspect);
  const [right, bottom] = [(px + pw / 2) * W + wide / 2, (py + ph / 2) * ctx.H + wide / aspect / 2];
  const over = Math.max(0, right - ((x + w) * W - sealWidth(ctx, seal, d))) * Math.max(0, bottom - y * ctx.H);
  return over > (SEAL_ON_PHOTO * wide * wide) / aspect;
};

const StampBlock: React.FC<{ctx: Ctx; block: Block; boxPx: {w: number; h: number}}> = ({ctx, block, boxPx}) => {
  const st = ctx.comp.stamp ?? {};
  const v = st.variant ?? 'circle_ring';
  const seal = sealOf(ctx, block);
  if (!seal) return null;
  const {big, small} = seal;
  const d = Math.min(boxPx.w, boxPx.h);
  const f = ctx.faces.display;
  const fill = color(ctx, st.fill, 'surface');
  const ink = color(ctx, st.ink, 'background');
  const ring = color(ctx, st.ring, 'accent');
  const bigFace = {...f, letter_spacing_em: -0.06};
  // the small line is drawn as written and without the display spacing: measure it the same way
  const smallFace = {...f, uppercase: false, letter_spacing_em: 0};
  // with a least text size, a long word widens the seal instead of shrinking under it
  const wide = sealWidth(ctx, {big, small}, d);
  // what a line can take inside the seal at the height of the two lines
  const room = wide * sealRoom(ctx);
  const free = (face: LoadedFace, text: string, size: number, weight?: number) => room - (minText(ctx) ? 2 * overhang(face, text, size, weight) : 0);
  const bigMax = Math.round(d * 0.31);
  const bigFit = fitSize(bigFace, str(big), free(bigFace, str(big), bigMax, 900), bigMax, 10, 900);
  const smallMax = Math.max(Math.round(d * 0.16), minText(ctx));
  const smallFit = fitSize(smallFace, str(small), free(smallFace, str(small), smallMax), smallMax, Math.max(8, minText(ctx)));
  if (bigFit === null) ctx.emit({kind: 'scale', value: neededScale(room, measure(bigFace, str(big), bigMax, 900))});
  if (smallFit === null) ctx.emit({kind: 'scale', value: neededScale(room, measure(smallFace, str(small), smallMax))});
  const bigSize = bigFit ?? d * 0.2;
  const smallSize = smallFit ?? Math.max(d * 0.1, minText(ctx));
  const clip =
    v === 'starburst'
      ? `polygon(${Array.from({length: 32}, (_, i) => {
          const a = (i / 32) * Math.PI * 2;
          const r = i % 2 ? 42 : 50;
          return `${50 + r * Math.cos(a)}% ${50 + r * Math.sin(a)}%`;
        }).join(',')})`
      : v === 'scallop'
        ? `polygon(${Array.from({length: 72}, (_, i) => {
            const a = (i / 72) * Math.PI * 2;
            const r = 47 + 3 * Math.cos(a * 12);
            return `${50 + r * Math.cos(a)}% ${50 + r * Math.sin(a)}%`;
          }).join(',')})`
        : undefined;
  const inner = (
    <div data-ring={clip ? d * 0.045 : d * 0.052} style={{width: wide, ...(wide > d ? {height: d} : {aspectRatio: '1'}), display: 'grid', placeContent: 'center', textAlign: 'center', borderRadius: '50%', background: fill, color: ink, fontFamily: f.css, fontWeight: f.weight, lineHeight: 0.9, clipPath: clip, boxShadow: clip ? undefined : `0 0 0 ${d * 0.052}px ${ring}, ${d * 0.043}px ${d * 0.061}px 0 ${d * 0.052}px ${ctx.sys.colors.shadow}`}}>
      <b style={{display: 'block', fontWeight: 900, letterSpacing: '-.06em', fontSize: bigSize, textTransform: f.uppercase ? 'uppercase' : 'none'}}>{big}</b>
      <span style={{fontSize: smallSize}}>{small}</span>
    </div>
  );
  return (
    <div data-part="text" data-item="stamp" style={{position: 'absolute', left: wide > d ? sealLeft(block, wide, d) : 0, top: 0, transform: `rotate(${block.rotate_deg ?? -8}deg)`, filter: clip ? dropShadow(ctx, d * 0.04, d * 0.05) : undefined}}>
      {clip ? <div style={{background: ring, padding: d * 0.045, clipPath: clip, margin: -d * 0.045}}>{inner}</div> : inner}
    </div>
  );
};

const TICKER_SIZE = 30;
/** The ribbon starts this much before the canvas, px. */
const TICKER_START = 120;
const TICKER_MOST = 60;
const Ticker: React.FC<{ctx: Ctx; block: Block}> = ({ctx, block}) => {
  const tk = ctx.comp.ticker ?? {};
  const raw = get(ctx.content, block.slot ?? 'ticker');
  if (tk.enabled === false || !Array.isArray(raw) || raw.length === 0) return null;
  const sep = tk.separator ?? '✦';
  const t = (raw as unknown[]).map(str).join(`   ${sep}   `);
  const f = ctx.faces.label;
  // edge to edge whatever it says: one short phrase is repeated until it leaves the canvas
  const phrase = minText(ctx) ? measure({...f, uppercase: true, letter_spacing_em: 0.02}, t, TICKER_SIZE, 900) : 0;
  const times = phrase > 0 ? Math.min(TICKER_MOST, Math.max(2, Math.ceil((W + TICKER_START) / phrase))) : 2;
  return (
    <div data-part="text" data-item="ticker" style={{position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', whiteSpace: 'nowrap', overflow: 'hidden', color: color(ctx, tk.ink, 'background'), background: color(ctx, tk.fill, 'accent'), fontFamily: f.css, fontSize: TICKER_SIZE, fontWeight: 900, textTransform: 'uppercase', letterSpacing: '.02em'}}>
      <div style={{marginLeft: -TICKER_START}}>
        <Ornamented text={Array.from({length: times}, () => `✳   ${t}`).join('   ')} spacingEm={0.02} />
      </div>
    </div>
  );
};

/** A payment method's logo: as the business gave it or, for a style that asks for it, on a colour
 * of the style it contrasts with (`legibility.logo_backing`). */
const TileLogo: React.FC<{ctx: Ctx; src: string; radius: number}> = ({ctx, src, radius}) => {
  const img = <Img src={src} style={{height: 52, width: 'auto', maxWidth: 150}} />;
  const backing = ctx.backings[src];
  return backing ? <span style={{display: 'inline-flex', background: backing, borderRadius: radius, padding: '10px 14px'}}>{img}</span> : img;
};

type Group = {title?: string; items: Array<{label: string; logo?: string; sub?: string; value?: string}>};
const InfoList: React.FC<{ctx: Ctx; block: Block}> = ({ctx, block}) => {
  const raw = get(ctx.content, block.slot ?? 'payments');
  if (!Array.isArray(raw)) return null;
  const groups = raw as Group[];
  const c = ctx.comp.info_card ?? {};
  const v = c.variant ?? 'chip';
  const fill = color(ctx, c.fill, 'surface');
  const ink = color(ctx, c.ink, 'on_surface');
  const r = (ctx.sys.shapes?.radius_px ?? 34) * 0.65;
  const d = ctx.faces.display;
  const chipStyle: React.CSSProperties =
    v === 'outline'
      ? {border: `4px solid ${fill}`, color: fill}
      : v === 'plain'
        ? {color: color(ctx, 'ink')}
        : {background: fill, color: ink, boxShadow: hardShadow(ctx, 0, 9)};
  return (
    <div data-part="text" data-item="list" style={{position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', gap: 34}}>
      {groups.map((g, i) => (
        <div key={i}>
          {g.title ? (
            <h2 style={{fontFamily: d.css, fontWeight: d.weight, fontSize: 34, textTransform: 'uppercase', letterSpacing: '-.03em', color: color(ctx, 'accent'), margin: '0 0 16px 6px', textShadow: (ctx.sys.shapes?.shadow ?? 'hard') === 'none' ? 'none' : `0 4px 0 ${ctx.sys.colors.shadow}`}}>{g.title}</h2>
          ) : null}
          <div style={{display: 'flex', flexWrap: 'wrap', gap: 16, flexDirection: g.items.some((it) => it.value) ? 'column' : 'row'}}>
            {g.items.map((it, k) => (
              <div key={k} style={{display: 'flex', alignItems: 'center', gap: 16, borderRadius: r, padding: '18px 26px', fontFamily: ctx.faces.body.css, fontSize: 38, fontWeight: 900, minHeight: 96, ...chipStyle}}>
                {it.logo ? <TileLogo ctx={ctx} src={asset(it.logo)} radius={r * 0.6} /> : null}
                <span style={{flex: it.value ? 1 : undefined}}>
                  {it.label}
                  {it.sub ? <small style={{display: 'block', fontSize: Math.max(22, minText(ctx)), fontWeight: 700, opacity: 0.75, marginTop: 2}}>{it.sub}</small> : null}
                </span>
                {it.value ? <b style={{fontFamily: d.css, fontWeight: d.weight, letterSpacing: '-.03em'}}>{it.value}</b> : null}
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
};

/** From these on a logo takes the box its recipe keeps for its shape. */
const WIDE_LOGO = 2.5;
const TALL_LOGO = 0.45;
const logoShape = (aspect: number | undefined): Ctx['logoShape'] => (!aspect ? null : aspect >= WIDE_LOGO ? 'wide' : aspect <= TALL_LOGO ? 'tall' : null);
/** Under `logo_ink`, how much of the circle of its badge a logo takes: the rest is its air. */
const LOGO_IN_CIRCLE = 0.88;
/** A logo at the size of what it draws: the empty margin of its file goes past `w` by `h`. */
const InkedLogo: React.FC<{src: string; ink: LogoInk; w: number; h: number; part?: string; filter?: string}> = ({src, ink, w, h, part, filter}) => {
  const [x, y, bw, bh] = ink.bounds;
  return (
    <div data-part={part} style={{position: 'relative', width: w, height: h}}>
      <Img src={src} style={{position: 'absolute', maxWidth: 'none', width: w / bw, height: h / bh, left: (-x * w) / bw, top: (-y * h) / bh, display: 'block', filter}} />
    </div>
  );
};
const boxFor = (ctx: Ctx, block: Block): Block['box'] => (ctx.logoShape && block[`${ctx.logoShape}_logo_box`]) || block.box;

const BlockView: React.FC<{ctx: Ctx; block: Block; index: number}> = ({ctx, block, index}) => {
  const [x, y, w, h] = boxFor(ctx, block);
  const boxPx = {w: w * W, h: h * ctx.H};
  const style: React.CSSProperties = {position: 'absolute', left: x * W, top: y * ctx.H, width: boxPx.w, height: boxPx.h, zIndex: block.z ?? index};
  // a wide logo is a line of text: turned, it would need a much taller box
  const straight = block.type === 'stamp' || (block.type === 'logo' && ctx.logoShape === 'wide');
  const rot = block.rotate_deg && !straight ? {transform: `rotate(${block.rotate_deg}deg)`} : {};
  switch (block.type) {
    case 'photo': {
      const src = str(get(ctx.content, block.slot ?? 'photo'));
      if (!src) return null;
      const veil = block.veil ?? [];
      const framed = block.framed;
      return (
        <>
          <div
            data-part="photo"
            data-over={block.text_over ? index : undefined}
            style={{
              ...style,
              ...rot,
              backgroundImage: `url("${asset(src)}")`,
              backgroundRepeat: 'no-repeat',
              backgroundSize: block.zoom ? `auto ${block.zoom * 100}%` : 'cover',
              backgroundPosition: `${(block.focus?.[0] ?? 0.5) * 100}% ${(block.focus?.[1] ?? 0.5) * 100}%`,
              filter: block.saturate || block.contrast ? `saturate(${block.saturate ?? 1}) contrast(${block.contrast ?? 1})` : undefined,
              ...(framed ? {borderRadius: ctx.sys.shapes?.radius_px ?? 34, border: `14px solid ${color(ctx, 'surface')}`, boxShadow: hardShadow(ctx, 0, 18)} : {}),
            }}
          />
          {veil.length ? (
            <div style={{position: 'absolute', inset: 0, zIndex: (block.z ?? index) , background: `linear-gradient(180deg, ${veil.map((s) => `${alpha(color(ctx, s.color), s.alpha)} ${s.at}%`).join(', ')})`}} />
          ) : null}
          {block.fade === 'bottom' && !veil.length ? (
            <div style={{...style, background: `linear-gradient(180deg, transparent 40%, ${ctx.sys.colors.background} 100%)`}} />
          ) : null}
        </>
      );
    }
    case 'logo': {
      const src = str(get(ctx.content, block.slot ?? 'brand.logo'));
      if (!src) return null;
      const lg = ctx.comp.logo ?? {};
      const badge = lg.variant === 'on_badge';
      const aspect = ctx.sys.legibility?.contain_logo ? ctx.aspects[asset(src)] : undefined;
      if (aspect) {
        // whole inside its box whatever its shape: a tall logo never grows over what is below
        // on its badge it leaves a margin: a circle, or a plate for a logo far from square
        const plate = badge && ctx.logoShape !== null;
        const short = Math.min(boxPx.w, boxPx.h);
        const margin = plate ? short * 0.16 : 0;
        const room = plate ? {w: boxPx.w - 2 * margin, h: boxPx.h - 2 * margin} : badge ? {w: short * 0.72, h: short * 0.72} : boxPx;
        const width = Math.min(room.w, room.h * aspect);
        const side = x + w / 2 < 0.4 ? 'start' : x + w / 2 > 0.6 ? 'end' : 'center';
        const ink = ctx.logoInk;
        if (ink) {
          const wide = Math.min(room.w, room.h * ink.aspect, ink.most * ink.bounds[2]);
          const cast = badge ? undefined : `drop-shadow(0 6px 10px ${alpha(deep(ctx), 0.5)})`;
          const file = Math.min((short * LOGO_IN_CIRCLE) / 2 / ink.circle.r, ink.most); // its width in the circle
          const tall = file / aspect;
          const back: React.CSSProperties = {position: 'relative', overflow: 'hidden', background: ink.ground ? `rgb(${ink.ground.join(' ')})` : color(ctx, lg.badge, 'surface'), boxShadow: hardShadow(ctx, 0, 10)};
          return (
            <div style={{...style, ...rot, display: 'grid', alignItems: 'center', justifyItems: side}}>
              {!badge ? (
                <InkedLogo src={asset(src)} ink={ink} w={wide} h={wide / ink.aspect} part="logo" filter={cast} />
              ) : plate ? (
                <div data-part="logo" style={{...back, borderRadius: margin * 2, padding: margin}}><InkedLogo src={asset(src)} ink={ink} w={wide} h={wide / ink.aspect} /></div>
              ) : (
                <div data-part="logo" style={{...back, borderRadius: '50%', width: short, height: short}}>
                  <Img src={asset(src)} style={{position: 'absolute', maxWidth: 'none', width: file, height: tall, left: short / 2 - ink.circle.x * file, top: short / 2 - ink.circle.y * tall}} />
                </div>
              )}
            </div>
          );
        }
        const contained = <Img data-part={badge ? undefined : 'logo'} src={asset(src)} style={{width, height: width / aspect, display: 'block', filter: badge ? undefined : `drop-shadow(0 6px 10px ${alpha(deep(ctx), 0.5)})`}} />;
        return (
          <div style={{...style, ...rot, display: 'grid', alignItems: 'center', justifyItems: side}}>
            {badge ? <div data-part="logo" style={{background: color(ctx, lg.badge, 'surface'), ...(plate ? {borderRadius: margin * 2, padding: margin} : {borderRadius: '50%', width: short, aspectRatio: '1'}), boxShadow: hardShadow(ctx, 0, 10), display: 'grid', placeItems: 'center'}}>{contained}</div> : contained}
          </div>
        );
      }
      const img = <Img data-part={badge ? undefined : 'logo'} src={asset(src)} style={{width: '100%', height: 'auto', display: 'block', filter: badge ? undefined : `drop-shadow(0 6px 10px ${alpha(deep(ctx), 0.5)})`}} />;
      return (
        <div style={{...style, height: undefined, ...rot}}>
          {badge ? <div data-part="logo" style={{background: color(ctx, lg.badge, 'surface'), borderRadius: '50%', padding: boxPx.w * 0.14, boxShadow: hardShadow(ctx, 0, 10), aspectRatio: '1', display: 'grid', placeItems: 'center'}}>{img}</div> : img}
        </div>
      );
    }
    case 'product': {
      // A cutout's placement depends on the cutout's own framing: the slot may carry its box.
      const pb = (get(ctx.content, block.slot ?? 'product') as {box?: [number, number, number, number]} | undefined)?.box;
      const st = pb ? {...style, left: pb[0] * W, top: pb[1] * ctx.H, width: pb[2] * W, height: pb[3] * ctx.H} : style;
      return (
        <div data-fill={block.wide_photo_box && block.fill ? 'foot' : block.fill ? '' : undefined} style={{...st, ...rot}}>
          <ProductBlock ctx={ctx} block={block} boxPx={pb ? {w: pb[2] * W, h: pb[3] * ctx.H} : boxPx} origin={pb ? [pb[0] * W, pb[1] * ctx.H] : [x * W, y * ctx.H]} />
        </div>
      );
    }
    case 'glow': {
      const g = color(ctx, block.colors?.[0] ?? ctx.comp.product_frame?.glow, 'accent');
      return <div style={{...style, borderRadius: '50%', background: `radial-gradient(closest-side, ${alpha(g, 0.6)}, ${alpha(g, 0)})`}} />;
    }
    case 'sun': {
      const a = color(ctx, block.colors?.[0], 'accent');
      const b = color(ctx, block.colors?.[1], 'pop');
      const glow = block.colors?.[2] ? color(ctx, block.colors[2]) : alpha(b, 0.5);
      return <div style={{...style, borderRadius: '50%', background: `repeating-conic-gradient(${a} 0deg 10deg, ${b} 10deg 20deg)`, boxShadow: `0 0 90px ${glow}`}} />;
    }
    case 'sparkle': {
      const sp = ctx.comp.sparkle ?? {};
      if (sp.enabled === false) return null;
      const glyph = sp.glyph ?? '✦';
      const fill = color(ctx, block.colors?.[0] ?? sp.color, 'surface');
      const glow = block.colors?.[1] ? color(ctx, block.colors[1]) : alpha(color(ctx, 'accent'), 0.5);
      const place: React.CSSProperties = {position: 'absolute', left: x * W, top: y * ctx.H, zIndex: block.z ?? index, fontSize: h * ctx.H, lineHeight: 1, color: fill};
      const ornament = Object.hasOwn(ORNAMENTS, glyph) ? ORNAMENTS[glyph] : undefined;
      if (!ornament) return <span data-part="ornament" style={{...place, textShadow: `0 0 14px #fff, 0 0 36px ${glow}`}}>{glyph}</span>;
      // one copy per halo, widest first: chained drop-shadows would blur each other
      return (
        <div data-part="ornament" style={{...place, width: `${ornament.advance}em`, height: '1em'}}>
          {[`drop-shadow(0 0 36px ${glow})`, 'drop-shadow(0 0 14px #fff)'].map((halo) => (
            <svg key={halo} viewBox={`0 -0.833 ${ornament.advance} 1`} style={{position: 'absolute', inset: 0, width: '100%', height: '100%', overflow: 'visible', filter: halo}}>
              <path d={ornament.path} fill="currentColor" />
            </svg>
          ))}
        </div>
      );
    }
    case 'stamp':
      return (
        <div style={style}>
          <StampBlock ctx={ctx} block={block} boxPx={boxPx} />
        </div>
      );
    case 'text_stack':
      return (
        <div data-rise={block.rise ? '' : undefined} data-foot={block.valign === 'center' ? '' : undefined} style={{...style, ...rot}}>
          <TextStack ctx={ctx} block={block} boxPx={boxPx} />
        </div>
      );
    case 'ticker':
      return (
        <div style={style}>
          <Ticker ctx={ctx} block={block} />
        </div>
      );
    case 'info_list':
      return (
        <div style={style}>
          <InfoList ctx={ctx} block={block} />
        </div>
      );
    case 'icon_feature':
      return (
        <div style={{...style, ...rot, filter: dropShadow(ctx, 0, 16)}}>
          {block.icon === 'clock' || !block.icon ? <ClockIcon ctx={ctx} /> : <SimpleIcon ctx={ctx} name={block.icon} />}
        </div>
      );
    default:
      return null;
  }
};

// ------------------------------------------------------------------ the still
/** Blocks that draw media, and the slot they read when the recipe names none. */
const MEDIA_SLOT: Record<string, string> = {photo: 'photo', logo: 'brand.logo', product: 'product', info_list: 'payments'};

/** Letters of a price and its second one that share a line in every typeface. */
const ONE_LINE_PRICES = 22;
/** Letters of a price, and of a second one, that every typeface draws whole in a column beside the photo. */
const COLUMN_PRICE: [number, number] = [9, 10];

/** From this aspect a photo seen whole beside its texts leaves the foot of the piece empty. */
const WIDE_PHOTO = 1.25;
/** The aspect of such a photo, when the piece shows its product in one. */
const widePhotoOf = (system: BrandVisualSystem, blocks: Block[], content: Content, aspects: Record<string, number>): number | null => {
  const slot = blocks.find((b) => b.type === 'product' && b.wide_photo_box);
  const raw = slot && get(content, slot.slot ?? MEDIA_SLOT.product);
  const photo = typeof raw === 'string' ? {photo: raw} : (raw as Photo | undefined);
  const aspect = system.legibility?.whole_photo && photo?.photo && !photo.cutout ? (aspects[asset(photo.photo)] ?? 0) : 0;
  return aspect >= WIDE_PHOTO ? aspect : null;
};

/** The recipe with the room of a price or a description that the piece does not have given to the rest. */
const placed = (blocks: Block[], content: Content, widePhoto: boolean): Block[] => {
  const items = blocks.flatMap((b) => b.items ?? []);
  const says = (type: string) => items.some((it) => {
    const said = it.type === type && get(content, it.slot);
    return Boolean(said && typeof said === 'object' ? (said as Price).amount : said);
  });
  const [price, text] = [says('price'), says('body')];
  if (widePhoto && (price || text))
    return blocks.map((b) => {
      if (!b.wide_photo_box) return b;
      const items = b.items?.map((it) => ({...it, ref_below: false}));
      return {...b, box: b.wide_photo_box, fill: b.type === 'product', rise: b.type === 'text_stack', ...(items ? {items} : {})};
    });
  const letters = (v: unknown) => String(v ?? '').trim().length;
  // two long prices take two lines, and a long one the whole width: they keep the room of the description
  const long = blocks.some((b) => (b.items ?? []).some((it) => {
    if (it.type !== 'price') return false;
    const [first, second] = [letters((get(content, it.slot) as Price | undefined)?.amount), letters(get(content, `${it.slot}_ref`))];
    const column = (b.no_text_box?.[2] ?? 1) < 0.5 && (first > COLUMN_PRICE[0] || second > COLUMN_PRICE[1]);
    return column || (second > 0 && first + second > ONE_LINE_PRICES);
  }));
  if (price && (text || long)) return blocks;
  const key = price ? 'no_text_box' : text ? 'no_price_box' : 'alone_box';
  return blocks.map((b) => (b[key] ? {...b, box: b[key]} : b));
};

const roleHex = (system: BrandVisualSystem, ref: ColorRef): string => (ref.startsWith('#') ? ref : ((system.colors as Record<string, string | null | undefined>)[ref] ?? '#000000')).slice(0, 7);

/** The colour behind each payment logo, from the style's own palette before plain white or black. */
const tileBackings = async (system: BrandVisualSystem, blocks: Block[], content: Content): Promise<Record<string, string | null>> => {
  const lists = blocks.filter((b) => b.type === 'info_list').map((b) => get(content, b.slot ?? MEDIA_SLOT.info_list));
  const candidates = [...(['surface', 'background', 'on_surface', 'shadow'] as const).map((role) => roleHex(system, role)), '#ffffff', '#111111'];
  return Object.fromEntries(await Promise.all(mediaUrls(...lists).map(async (src) => [src, await logoBacking(src, candidates)] as const)));
};

/** The edge of every cut-out a recipe draws; one cut by polygons brings its own. */
const silhouettesOf = async (blocks: Block[], content: Content): Promise<Record<string, Silhouette | null>> => {
  const cutouts = blocks.filter((b) => b.type === 'product').map((b) => get(content, b.slot ?? MEDIA_SLOT.product) as Photo | undefined).filter((p): p is Photo & {photo: string} => typeof p === 'object' && !!p?.photo && p.cutout === true && !p.outline?.length);
  return Object.fromEntries(await Promise.all(cutouts.map(async ({photo}) => [asset(photo), await cutoutShape(asset(photo))] as const)));
};

/** What a text drawn straight on the canvas of a recipe can have behind it: the canvas and, where
 * a photo carries the texts, whatever that photo may hold under its veil at the top of each stack. */
const tonesOf = (system: BrandVisualSystem, recipe: string): Rgb[] => {
  const bg = system.recipes[recipe]?.background ?? system.background;
  const roles = (bg.base ?? 'radial') === 'solid' ? ['background'] : ['background', 'background_alt', ...(system.colors.background_edge ? ['background_edge'] : [])];
  const layers = (bg.layers ?? []).filter((l) => l.kind !== 'pattern_image' && l.kind !== 'grain').map((l) => ({rgb: parseHex(roleHex(system, l.color ?? 'pop')), alpha: l.opacity ?? 0.3}));
  const veiled = Object.values(veilsOf(system, recipe)).flatMap((rows) =>
    (system.recipes[recipe]?.blocks ?? []).filter((b) => b.type === 'text_stack').flatMap((b) => overWhiteAndBlack(veilAt(rows, b.box[1]))),
  );
  return [...canvasTones(roles.map((r) => parseHex(roleHex(system, r))), layers), ...veiled];
};

/** The veil of every photo that carries texts on purpose, by its place in the recipe. */
const veilsOf = (system: BrandVisualSystem, recipe: string): Record<string, VeilRow[]> =>
  Object.fromEntries(
    (system.recipes[recipe]?.blocks ?? []).flatMap((b, i) =>
      b.type === 'photo' && b.text_over ? [[i + 1, (b.veil ?? []).map((s) => ({at: s.at / 100, rgb: parseHex(roleHex(system, s.color)), alpha: s.alpha}))]] : [],
    ),
  );

export const BrandStill: React.FC<BrandStillProps> = ({system, recipe, content: given, meta}) => {
  const content = useMemo(() => withKeptDots(given), [given]);
  const rec = system.recipes[recipe];
  if (!rec) throw new Error(`invalid_parameters: recipe '${recipe}' not in system '${system.id}' v${system.version}`);
  const H = FORMATS[rec.format].height;
  const [faces, setFaces] = useState<Faces | null>(null);
  const [handle] = useState(() => delayRender(`brand_still fonts ${system.id} v${system.version}`, {timeoutInMilliseconds: 40_000}));
  // Studio has no server plan: it authors with Google Fonts; the service always sends a plan
  // Every photo, logo and pattern is loaded and decoded before the frame is taken: a CSS
  // background is not awaited by Remotion, and a missing image must fail the render
  // (dependency_failed), never complete a piece without its photo.
  const [imagesReady, setImagesReady] = useState(false);
  const [backings, setBackings] = useState<Record<string, string | null>>({});
  const [aspects, setAspects] = useState<Record<string, number>>({});
  const [ink, setInk] = useState<LogoInk | null>(null);
  const [silhouettes, setSilhouettes] = useState<Record<string, Silhouette | null>>({});
  /** Whether the texts and the seal still fit around a photo in its `wide_photo_box`. */
  const [roomy, setRoomy] = useState(true);
  const [imagesHandle] = useState(() => delayRender(`brand_still images ${system.id}`, {timeoutInMilliseconds: 40_000}));
  useLayoutEffect(() => {
    // only what THIS recipe draws: a missing photo of another piece's slot is not this piece's
    const rec0 = system.recipes[recipe];
    const drawn = (rec0?.blocks ?? []).filter((b) => b.type in MEDIA_SLOT).map((b) => get(content, b.slot ?? MEDIA_SLOT[b.type]));
    const urls = mediaUrls(rec0?.background ?? system.background, ...drawn);
    Promise.all(
      urls.map(async (url) => {
        const img = new Image();
        img.src = url;
        try {
          await img.decode();
        } catch {
          throw new Error(`Could not load image ${url}`);
        }
        return [url, (img.naturalWidth || 1) / (img.naturalHeight || 1)] as const;
      }),
    )
      .then(async (sizes) => {
        setAspects(Object.fromEntries(sizes));
        if (system.legibility?.contain_cutout) setSilhouettes(await silhouettesOf(rec0?.blocks ?? [], content));
        const mark = str(get(content, 'brand.logo'));
        if (system.legibility?.logo_ink && mark && (rec0?.blocks ?? []).some((b) => b.type === 'logo')) setInk(await logoInk(asset(mark), system.components?.logo?.variant === 'on_badge'));
        if (system.legibility?.logo_backing) setBackings(await tileBackings(system, rec0?.blocks ?? [], content));
        setImagesReady(true);
      })
      .catch((e: unknown) => cancelRender(e instanceof Error ? e : new Error(`Could not load image: ${String(e)}`)));
  }, [system, recipe, content]);
  const source = meta?.fontSource ?? (meta?.fonts ? 'bundled' : 'google');
  const plans = meta?.fonts;
  useLayoutEffect(() => {
    const t = system.typography;
    Promise.all([
      loadFace(t.display, [900], source, plans?.display),
      loadFace(t.body, [700, 800, 900], source, plans?.body),
      loadFace(t.label, [900], source, plans?.label),
    ])
      .then(([display, body, label]) => {
        const missing = [display, body, label].filter((f) => !f.found).map((f) => f.family);
        if (missing.length) emit({kind: 'warn', message: `font(s) not in Google Fonts, drawn in sans-serif: ${missing.join(', ')}`});
        emit({kind: 'fonts', faces: Object.fromEntries(Object.entries({display, body, label}).map(([role, f]) => [role, {family: f.family, weight: f.weight, css: f.css}]))});
        setFaces({display, body, label});
      })
      .catch((e: unknown) => cancelRender(e instanceof Error ? e : new Error(`font load failed: ${String(e)}`)));
  }, [system.typography, source, plans]);
  // The frame is taken only once the piece itself is on the page, not when its files arrived.
  const stage = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!faces || !imagesReady || !stage.current) return;
    const families = new Map(Object.values(faces).map((f) => [firstFamily(f.css), f.family]));
    for (const {text, family, weight} of drawnText(stage.current)) {
      const name = families.get(firstFamily(family));
      if (name) outsideFace(family, weight, text).forEach((ch) => emit({kind: 'warn', message: missingGlyph(ch, name), char: ch}));
    }
    const done = () => {
      continueRender(handle);
      continueRender(imagesHandle);
    };
    if (!system.legibility) return done(); // a ported style: nothing to measure against
    // a text stack that shrinks does it in this same commit: measure once it is flushed
    const el = stage.current;
    const timer = setTimeout(() => {
      settle(el, system.legibility ?? {});
      measureLayout(el, veilsOf(system, recipe), tonesOf(system, recipe), system.legibility?.clean_frame)
        .then((layout) => emit({kind: 'layout', layout}))
        // no `layout` in the report: the gate refuses the piece
        .catch((e: unknown) => emit({kind: 'warn', message: `layout not measured: ${e instanceof Error ? e.message : String(e)}`}))
        .finally(done);
    }, 0);
    return () => clearTimeout(timer);
  }, [faces, imagesReady, handle, imagesHandle, system, recipe]);
  if (!faces || !imagesReady) return <AbsoluteFill style={{background: system.colors.background}} />;
  const widePhoto = roomy ? widePhotoOf(system, rec.blocks, content, aspects) : null;
  const blocks = placed(rec.blocks, content, widePhoto !== null);
  const ctx: Ctx = {sys: system, comp: system.components ?? {}, faces, H, content, emit, backings, aspects, tones: tonesOf(system, recipe), logoShape: null, logoInk: ink, silhouettes, blocks, narrow: widePhoto ? () => setRoomy(false) : null};
  const [shown, stamp] = [blocks.find((b) => b.type === 'product'), blocks.find((b) => b.type === 'stamp')];
  // a seal that covers too much of that photo, or a stack that does not fit over it (`narrow`):
  // the piece is drawn as with any other photo, beside its texts
  if (widePhoto && shown && stamp && coversPhoto(ctx, shown, widePhoto, stamp)) {
    ctx.blocks = placed(rec.blocks, content, false);
    ctx.narrow = null;
  }
  const logo = str(get(content, 'brand.logo'));
  if (logo && system.legibility?.contain_logo) ctx.logoShape = logoShape(ink?.aspect ?? aspects[asset(logo)]);
  const bg = rec.background ?? system.background;
  return (
    <AbsoluteFill ref={stage} style={{overflow: 'hidden', background: system.colors.background, color: system.colors.ink, fontFamily: faces.body.css, fontWeight: faces.body.weight}}>
      <BackgroundLayers ctx={ctx} bg={bg} />
      {ctx.blocks.map((b, i) => (
        <BlockView key={i} ctx={ctx} block={b} index={i + 1} />
      ))}
    </AbsoluteFill>
  );
};
