// brand_still helpers with no React or Remotion import, so `node --test` can load them
// (server/brand-still.test.mjs).

/** Every resolved media URL (the server turned `asset://` into its own http URL) in the props. */
export const mediaUrls = (...nodes: unknown[]): string[] => {
  const out = new Set<string>();
  const walk = (v: unknown): void => {
    if (typeof v === 'string') {
      if (/^https?:\/\//.test(v)) out.add(v);
    } else if (Array.isArray(v)) v.forEach(walk);
    else if (v && typeof v === 'object') Object.values(v).forEach(walk);
  };
  nodes.forEach(walk);
  return [...out].sort();
};

/** A CSS family name per brand font file: a stable hash of the URL, so two files never collide. */
export const brandFamily = (family: string, url: string): string => {
  let h = 0x811c9dc5;
  for (let i = 0; i < url.length; i++) h = Math.imul(h ^ url.charCodeAt(i), 0x01000193) >>> 0;
  return `brand-${family.replace(/[^A-Za-z0-9]/g, '')}-${h.toString(16).padStart(8, '0')}`;
};

/**
 * The factor a one-line text would need to fit (`available / measured` at its size), reported as
 * the block's scale when fitting failed and the text is drawn too wide: below the gate minimum,
 * so the piece is discarded instead of published with a line cut at the edge.
 */
export const neededScale = (available: number, measured: number): number =>
  measured <= 0 ? 1 : Math.max(0.001, Math.min(1, available / measured));

/** The first family of a CSS list, without quotes: the browser gives a computed one back unquoted. */
export const firstFamily = (css: string): string => (css.split(',')[0] ?? css).trim().replace(/^["']|["']$/g, '');

/** The report's warning for a character the chosen face does not have. */
export const missingGlyph = (char: string, family: string): string =>
  `character '${char}' (${[...char].map((c) => `U+${(c.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, '0')}`).join(' ')}) is not in ${family}: drawn with a font of the render image`;

/** Every text on the page with the font and the case it is drawn in. */
type DrawnText = {text: string; family: string; weight: string; node: Node; parent: Element};
export const drawnText = (root: Element): DrawnText[] => {
  const out: DrawnText[] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    const text = node.textContent ?? '';
    if (!parent || text.trim() === '') continue;
    const css = getComputedStyle(parent);
    out.push({text: css.textTransform === 'uppercase' ? text.toLocaleUpperCase('es') : text, family: css.fontFamily, weight: css.fontWeight, node, parent});
  }
  return out;
};
