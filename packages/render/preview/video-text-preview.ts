// The final video's own text layout, for the editor's preview (m-25454613): bundled into
// `assets/video-text-layout.js` by `scripts/build-preview-layout.mjs`, never imitated. Outside
// `src/templates/video_text/` so it does not touch that template's revision. No React, no Node.
import {layer_catalog} from '../templates/layer_still/manifest.json';
import {video_text} from '../templates/video_text/manifest.json';
import {REFUSAL_MARK, resolveLayer, textColorOn, type Catalog, type Ink, type Measure} from '../src/templates/layer_still/engine';
import {BOX_COLOR, resolveVideoText, type VideoTextConfig} from '../src/templates/video_text/layout';

const catalog = layer_catalog as unknown as Catalog;
const config = video_text as unknown as VideoTextConfig;

/** The canvas of the 9:16 video, px, and the zone texts and logo stay inside [x0, y0, x1, y1]. */
export const CANVAS: readonly [number, number] = [catalog.formats['9:16'].width, catalog.formats['9:16'].height];
export const SAFE_ZONE: readonly [number, number, number, number] = catalog.formats['9:16'].safe;

export type TextLayoutInput = {
  text: string;
  place: string;
  /** the background: scrim | band | brand_fill | shadow */
  layout: string;
  layoutVersion?: number;
  /** small | medium | large */
  size: string;
  /** the colours Python already worked out (`preview_text_row`'s `bg` and `ink`) */
  bg: string;
  ink: string;
  /** where the owner moved it (fractions of the canvas); null = at its `place` */
  position: {x: number; y: number} | null;
  /** the brand's family name: a script face has its own smallest size */
  headingFamily?: string;
};

export type TextLayout =
  | {
      ok: true;
      size: number;
      lineHeight: number;
      lines: {text: string; x: number; y: number; w: number}[];
      box: {x: number; y: number; w: number; h: number};
      backdrop: {x: number; y: number; w: number; h: number; radius: number; color: string} | null;
      scrims: ReturnType<typeof resolveVideoText>['scrims'];
      shades: NonNullable<ReturnType<typeof resolveVideoText>['shades']>;
      cover: number;
      safe: [number, number, number, number];
    }
  | {ok: false; reason: string};

/** The reason of a text that cannot be drawn (`LayerRefusal`, or `layout.ts`' `refuse`); null
 * for anything else. */
const refusalOf = (err: unknown): string | null => {
  const known = (err as {refusal?: {reason?: string}} | null)?.refusal?.reason;
  if (known) return known;
  const message = String((err as Error | null)?.message ?? '');
  const at = message.indexOf(REFUSAL_MARK);
  return at < 0 ? null : (JSON.parse(message.slice(at + REFUSAL_MARK.length)) as {reason: string}).reason;
};

const colour = (value: string): string | null => (BOX_COLOR.test(value.toUpperCase()) ? value.toUpperCase() : null);

/** Every box in px of the 1080×1920 canvas, as the final video draws the text. */
export const textLayout = (input: TextLayoutInput, measure: Measure, ink?: Ink): TextLayout => {
  // colours never move a box: `accent` is the only one a background is drawn with
  const palette = {accent: colour(input.bg) ?? '#111111', text: '#111111', surface: '#FFFFFF'};
  try {
    const resolved = resolveVideoText({
      catalog,
      config,
      text: input.text,
      place: input.place,
      layoutId: input.layout,
      layoutVersion: input.layoutVersion ?? catalog.layout_version,
      headingFamily: input.headingFamily ?? '',
      palette,
      measure,
      ink,
      resolve: resolveLayer,
      inkOn: (bg) => textColorOn(bg, palette),
      boxColor: colour(input.bg),
      textColor: colour(input.ink),
      textSize: input.size || null,
      position: input.position,
    });
    const {report} = resolved;
    const first = resolved.texts[0]!;
    const container = resolved.containers?.[0];
    return {
      ok: true,
      size: first.size,
      lineHeight: first.size * first.lineHeight,
      lines: resolved.texts.flatMap((t) =>
        t.lines.map((l) => ({text: l.spans.map((s) => s.text).join(''), x: l.x, y: l.y, w: l.width})),
      ),
      box: report.text_box,
      backdrop: container ? {...container.rect, radius: container.radius, color: container.color} : null,
      scrims: resolved.scrims,
      shades: resolved.shades ?? [],
      cover: report.cover,
      safe: report.safe,
    };
  } catch (err) {
    const reason = refusalOf(err);
    if (reason === null) throw err;
    return {ok: false, reason};
  }
};

const px = (v: number): number => Math.floor(v + 0.5);

/** The twin of `logo_box` (`qualify_creative/video/logo_layer.py`): where a logo file of
 * `naturalWidth`×`naturalHeight` goes, px of the canvas. */
export const logoBox = ({
  x,
  y,
  width,
  naturalWidth,
  naturalHeight,
}: {
  x: number;
  y: number;
  width: number;
  naturalWidth: number;
  naturalHeight: number;
}): {left: number; top: number; width: number; height: number} => {
  const [leftEdge, topEdge, rightEdge, bottomEdge] = SAFE_ZONE;
  const zoneW = rightEdge - leftEdge;
  const zoneH = bottomEdge - topEdge;
  const wide = width * CANVAS[0];
  const tall = (wide * naturalHeight) / naturalWidth;
  const scale = Math.min(1, zoneW / wide, zoneH / tall);
  const w = Math.max(1, Math.min(zoneW, px(wide * scale)));
  const h = Math.max(1, Math.min(zoneH, px(tall * scale)));
  const left = Math.max(leftEdge, Math.min(rightEdge - w, px(x * CANVAS[0] - w / 2)));
  const top = Math.max(topEdge, Math.min(bottomEdge - h, px(y * CANVAS[1] - h / 2)));
  return {left, top, width: w, height: h};
};

/** `LayerStill.tsx`'s measurer (that file imports React) over `ctx`, a 2D canvas context.
 * `families` are CSS `font-family` lists used as they are (the preview's `--q-text-font`). */
export const canvasMeasurer = (
  ctx: CanvasRenderingContext2D,
  families: {heading: string; body?: string},
): {measure: Measure; ink: Ink} => {
  const setFont = (f: Parameters<Measure>[1]) => {
    ctx.font = `${f.weight} ${f.size}px ${f.role === 'heading' ? families.heading : (families.body ?? families.heading)}`;
  };
  return {
    measure: (text, f) => {
      setFont(f);
      return ctx.measureText(text).width;
    },
    ink: (text, f) => {
      setFont(f);
      const m = ctx.measureText(text);
      return {
        ascent: m.actualBoundingBoxAscent,
        descent: m.actualBoundingBoxDescent,
        fontAscent: m.fontBoundingBoxAscent,
        fontDescent: m.fontBoundingBoxDescent,
      };
    },
  };
};
