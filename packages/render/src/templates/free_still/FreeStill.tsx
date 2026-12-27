// `free_still` v1 (docs/plan-diseno-libre.md §8.2, option A): draws one sanitized HTML design
// written by Claude, inside a sandboxed frame. ANY change here, in document.ts or in the bundled
// fonts that can move a pixel bumps `free_still.engine_revision` in the manifest.
//
// The sandbox has no `allow-scripts`: nothing in the design runs. It does have
// `allow-same-origin`, which only lets THIS page look inside: a font or a photo that did not load
// must fail the still, never draw a fallback, and an opaque frame hides both. The two flags are
// dangerous only together.
import React, {useCallback, useMemo, useState} from 'react';
import {AbsoluteFill, cancelRender, continueRender, delayRender, staticFile} from 'remotion';
import bundle from '../../../templates/brand_still/fonts.bundle.json';
import {frameDocument, type Face} from './document';
import {MEASURE_PREFIX, measurePrice, type View} from './measure';

export type FreeStillProps = {
  meta?: {templateId: string; version: number; port: string};
  html: string;
  /** name in the design (`asset:NAME`) → URL */
  images: Record<string, string>;
  /** families of the bundle the design may use */
  fonts: string[];
  /** the price as it is written in the design, or '' when it has none: its place and the ones of
   * the other figures are reported (measure.ts) */
  measure?: string;
  view?: View;
};

const absolute = (url: string): string => new URL(url, window.location.href).href;

const facesOf = (families: string[]): Face[] =>
  families.flatMap((family) => {
    const weights = (bundle.files as Record<string, Record<string, Record<string, string>>>)[family];
    if (!weights) throw new Error(`invalid_parameters: font family '${family}' is not bundled`);
    return Object.entries(weights).flatMap(([weight, subsets]) =>
      Object.entries(subsets).map(([subset, file]) => ({
        family,
        weight,
        url: absolute(staticFile(`${bundle.dir}/${file}`)),
        unicodeRange: (bundle.unicode_ranges as Record<string, string>)[subset]!,
      })),
    );
  });

/** An SVG <image> and a CSS url() say nothing when they fail, so every photo is loaded here first. */
const loadImage = (name: string, url: string): Promise<void> =>
  new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve();
    img.onerror = () => reject(new Error(`Error loading image '${name}'`));
    img.src = url;
  });

const nextFrame = (): Promise<unknown> => new Promise((resolve) => requestAnimationFrame(resolve));

/** Fonts are requested by layout. Polled: a promise of a frame without scripts may never settle. */
const settled = async (doc: Document): Promise<void> => {
  void doc.body.offsetHeight;
  const images = [...doc.images];
  while (doc.fonts.status !== 'loaded' || images.some((img) => !img.complete)) await nextFrame();
  const face = [...doc.fonts].find((f) => f.status === 'error');
  if (face) throw new Error(`font '${face.family}' ${face.weight} failed to load`);
  if (images.some((img) => img.naturalWidth === 0)) throw new Error('Error loading image of the design');
  await nextFrame();
  await nextFrame();
};

export const FreeStill: React.FC<FreeStillProps> = ({html, images, fonts, measure, view}) => {
  const [handle] = useState(() => delayRender('free_still: photos and fonts of the design'));
  const source = useMemo(() => frameDocument(html, images, facesOf(fonts)), [html, images, fonts]);
  const onLoad = useCallback(
    (event: React.SyntheticEvent<HTMLIFrameElement>) => {
      const doc = event.currentTarget.contentDocument;
      if (doc?.URL !== 'about:srcdoc') return; // the empty document before the design
      Promise.all([settled(doc), ...Object.entries(images).map(([name, url]) => loadImage(name, url))]).then(
        async () => {
          if (measure !== undefined) {
            console.log(MEASURE_PREFIX + JSON.stringify(measurePrice(doc, measure, view)));
            await settled(doc);
          }
          continueRender(handle);
        },
      ).catch((error: unknown) => cancelRender(error));
    },
    [handle, images, measure, view],
  );
  return (
    <AbsoluteFill style={{backgroundColor: '#fff'}}>
      <iframe title="design" sandbox="allow-same-origin" scrolling="no" srcDoc={source} onLoad={onLoad} style={{width: '100%', height: '100%', border: 0}} />
    </AbsoluteFill>
  );
};
