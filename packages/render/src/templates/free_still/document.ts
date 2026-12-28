// The document a `free_still` frame draws (CONTRACT «free_still»). Pure: the node tests read it.
// The policy goes first, before one character of the design, so nothing in the design can precede
// it; the parser ignores the design's own doctype, <html> and <head> tokens and keeps their
// attributes. Each image and font is allowed by its exact URL: other assets of the service (other
// businesses' photos) are as blocked as the internet.
export type Face = {family: string; weight: string; url: string; unicodeRange: string};

/** `asset:NAME` where a design may use it: an attribute that is only that, or a CSS url(). */
const REFERENCE = /(="|url\(\s*(?:"|'|&quot;|&#x27;)?)asset:([A-Za-z0-9_-]+)/gi;

export const policyOf = (images: string[], fonts: string[]): string =>
  [
    "default-src 'none'",
    `img-src ${images.join(' ') || "'none'"}`,
    `font-src ${fonts.join(' ') || "'none'"}`,
    "style-src 'unsafe-inline'",
    "base-uri 'none'",
    "form-action 'none'",
  ].join('; ');

export const frameDocument = (html: string, images: Record<string, string>, faces: Face[]): string => {
  const css = faces
    .map(
      ({family, weight, url, unicodeRange}) =>
        `@font-face{font-family:"${family}";font-weight:${weight};src:url("${url}") format("woff2");unicode-range:${unicodeRange};font-display:block}`,
    )
    .join('');
  const policy = policyOf(Object.values(images), faces.map((f) => f.url));
  // a name the server did not check stays as written, and the policy blocks it
  const design = html.replace(REFERENCE, (all, before: string, name: string) => (Object.hasOwn(images, name) ? `${before}${images[name]}` : all));
  return `<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="${policy}"><style>${css}</style>${design}`;
};
