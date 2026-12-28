// node --test: `free_still` v1. No Chromium: the 422 boundary (the grammar of Python's output, no
// script, event handler or external reference in any spelling) and the document the frame draws.
// That nothing runs or leaves when a design skips this check: free-still-isolation.test.mjs.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {test} from 'node:test';
import {renderTimeoutOf} from './jobs.mjs';
import {measureOf} from './free-still.mjs';
import {validateProps} from './validate.mjs';
import {frameDocument} from '../src/templates/free_still/document.ts';

const manifest = JSON.parse(fs.readFileSync(new URL('../templates/free_still/manifest.json', import.meta.url), 'utf8'));
const ASSET = `asset://${'a'.repeat(64)}`;
const page = (body, css = '', bodyAttrs = '') => `<!doctype html><html lang="es"><head><style>${css}</style></head><body${bodyAttrs}>${body}</body></html>`;
const props = (html, over = {}) => ({html, images: {producto: ASSET, logo: ASSET}, fonts: ['Unbounded', 'Archivo'], ...over});
const problems = (html, over) => validateProps(manifest, props(html, over), ['feed']);

test('manifest: v1, one still per format, an engine revision', () => {
  assert.deepEqual(Object.fromEntries(Object.entries(manifest.outputs).map(([p, o]) => [p, [o.format, o.composition]])), {
    feed: ['4:5', 'free-still-v1--feed'],
    story: ['9:16', 'free-still-v1--story'],
  });
  assert.ok(manifest.free_still.engine_revision >= 1);
});

test('the timeout of an output: the manifest lowers the service, never raises it', () => {
  assert.equal(renderTimeoutOf(manifest, 900), 45);
  assert.equal(renderTimeoutOf(manifest, 10), 10);
  assert.equal(renderTimeoutOf({}, 900), 900);
});

test('a design with photos, filters, clips and text on a path is accepted', () => {
  const css = '@media all{.a>b{background:url("asset:producto");clip-path:url(#corte);mix-blend-mode:multiply;content:"—"}}';
  const body =
    '<svg xmlns="http://www.w3.org/2000/svg" viewbox="0 0 9 9"><defs><filter id="f"><feturbulence type="turbulence"></feturbulence>' +
    '<fedisplacementmap in="SourceGraphic"></fedisplacementmap></filter></defs><image href="asset:producto" clip-path="url(#corte)"></image>' +
    '<text><textpath href="#curva">Pan &amp; café</textpath></text></svg>' +
    '<img src="asset:logo" alt="Horario: hoy" style="filter:url(&quot;#f&quot;)"><p>3 &lt; 4 > 2</p>';
  assert.deepEqual(problems(page(body, css, ' class="x"')), []);
});

const REFUSED = {
  script: page('<script>alert(1)</script>'),
  'script in the head': page('').replace('</head>', '<script>alert(1)</script></head>'),
  'script in upper case': page('<SCRIPT>alert(1)</SCRIPT>'),
  'script in svg': page('<svg><script href="asset:logo"></script></svg>'),
  onerror: page('<img src="asset:logo" onerror="alert(1)">'),
  'onload on body': page('', '', ' onload="alert(1)"'),
  'handler without quotes': page('<img src="asset:logo" onerror=alert(1)>'),
  'handler after a slash': page('<img/onerror="alert(1)" src="asset:logo">'),
  'external image': page('<img src="https://example.com/a.png">'),
  'image without scheme': page('<img src="//example.com/a.png">'),
  'data image': page('<img src="data:image/png;base64,AAAA">'),
  'the asset route itself': page(`<img src="/assets/${'a'.repeat(64)}">`),
  'external svg image': page('<svg><image href="https://example.com/a.png"></image></svg>'),
  'external svg use': page('<svg><use href="asset:logo"></use></svg>'),
  srcset: page('<img src="asset:logo" srcset="https://example.com/a.png 2x">'),
  'legacy background': page('<table background="https://example.com/a.png"></table>'),
  'external font': page('', '@font-face{font-family:x;src:url(https://example.com/x.woff2)}'),
  'css import': page('', '@import "https://example.com/x.css";'),
  'css import, escaped': page('', '@\\69mport "https://example.com/x.css";'),
  'css url': page('', 'p{background:url(https://example.com/a.png)}'),
  'css url, escaped': page('', 'p{background:u\\72l(https://example.com/a.png)}'),
  'css url in a style attribute': page('<p style="background:url(&#x27;https://example.com/a.png&#x27;)">x</p>'),
  'css url in a presentation attribute': page('<svg><rect fill="url(https://example.com/a.svg#b)"></rect></svg>'),
  'image-set': page('', 'p{background:image-set("https://example.com/a.png" 1x)}'),
  'url split over two styles': page('<div></div>').replace('</head>', '<style>div{background:ur</style><style>l(file:///x.png)}</style></head>'),
  'import split over two styles': page('').replace('<style></style>', "<style>@im</style><style>port 'https://example.com/x.css';</style>"),
  'url hidden by a comment inside a url': page('', 'i{background:url(#a/*)}div{background:url(file:///x.png)}q{d:url(/*/)}'),
  'url hidden by a form feed': page('', 'i{x:"\f"/*"}div{background:url(file:///x.png)}q{x:"*/}'),
  'a carriage return': page('', 'i{x:"\r"}'),
  'image-set in a presentation attribute': page('<svg><rect mask="image-set(&#x27;file:///x.png&#x27; 1x)"></rect></svg>'),
  'src() in a presentation attribute': page('<svg><rect mask="src(&#x27;file:///x.png&#x27;)"></rect></svg>'),
  'src() in css': page('', 'p{background:src("file:///x.png")}'),
  'a css comment': page('', 'p{color:red}/* x */'),
  'an at-rule that is not known': page('', '@namespace "x";'),
  'a fact left over': page('<p>{{precio}}</p>'),
  'half a fact left over': page('<p>precio}}</p>'),
  'a fact left over in the css': page('', 'p::after{content:"{{precio}}"}'),
  'a fact left over in an attribute': page('<img src="asset:logo" alt="{{precio}}">'),
  iframe: page('<iframe src="https://example.com"></iframe>'),
  srcdoc: page('<iframe srcdoc="x"></iframe>'),
  object: page('<object data="https://example.com"></object>'),
  'meta refresh': page('<meta http-equiv="refresh" content="0;url=https://example.com">'),
  'meta refresh in the head': page('').replace('<head>', '<head><meta http-equiv="refresh" content="0;url=https://example.com">'),
  link: page('<link rel="stylesheet" href="https://example.com/x.css">'),
  base: page('<base href="https://example.com">'),
  form: page('<form action="https://example.com"></form>'),
  'javascript link': page('<a href="javascript:alert(1)">x</a>'),
  'javascript in svg': page('<svg><use href="javascript:alert(1)"></use></svg>'),
  'svg animation': page('<svg><animate attributename="href" to="javascript:alert(1)"></animate></svg>'),
  comment: page('<!--<img src="asset:logo">-->'),
  'entity in an attribute': page('<img src="&#104;ttps://example.com/a.png">'),
  'unknown photo': page('<img src="asset:otra">'),
  'unknown photo in css': page('', 'p{background:url(asset:otra)}'),
  'not a whole document': '<p>x</p>',
  'text after the document': `${page('')}<script>alert(1)</script>`,
};
for (const [name, html] of Object.entries(REFUSED)) {
  test(`422: ${name}`, () => assert.notDeepEqual(problems(html), []));
}

test('422: images are asset:// only, fonts are bundled ones, html has a limit', () => {
  assert.match(problems(page(''), {images: {a: 'https://example.com/a.png'}}).join(), /images\.a/);
  assert.match(problems(page(''), {images: {a: 'asset://../jobs'}}).join(), /images\.a/);
  assert.match(problems(page(''), {images: undefined}).join(), /images: required/);
  assert.match(problems(page(''), {fonts: ['Comic Sans']}).join(), /not bundled/);
  assert.match(problems(page('x'.repeat(manifest.free_still.max_html_chars))).join(), /exceeds max/);
  assert.match(problems(undefined).join(), /html: required/);
});

test('the frame: the policy goes first and allows only the exact photos and fonts', () => {
  const face = {family: 'Archivo', weight: '400', url: 'http://localhost:3000/a.woff2', unicodeRange: 'U+0-FF'};
  const html = page('<img src="asset:logo"><p style="background:url(&quot;asset:logo&quot;)">asset:logo</p>', 'p{background:url(asset:logo)}');
  const doc = frameDocument(html, {logo: 'http://127.0.0.1:3200/assets/abc'}, [face]);
  assert.ok(doc.startsWith('<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src http://127.0.0.1:3200/assets/abc; font-src http://localhost:3000/a.woff2;'));
  assert.ok(doc.indexOf('Content-Security-Policy') < doc.indexOf('lang="es"'));
  assert.equal(doc.split('http://127.0.0.1:3200/assets/abc').length - 1, 4); // the policy and three uses
  assert.ok(doc.includes('>asset:logo</p>')); // visible text is not touched
  assert.match(frameDocument(html, {}, []), /img-src 'none'; font-src 'none'/);
});

test('measure: the price as text, and a view only with it', () => {
  const html = page('<p>$ 5</p>');
  assert.deepEqual(problems(html, {measure: '$ 5'}), []);
  assert.deepEqual(problems(html, {measure: '$ 5', view: 'alone'}), []);
  assert.deepEqual(problems(html, {measure: ''}), []); // a design with no price still has other figures
  for (const over of [{measure: ' '}, {measure: '', view: 'alone'}, {measure: 5}, {measure: 'x'.repeat(201)}, {view: 'alone'}, {measure: '$ 5', view: 'whole'}]) {
    assert.equal(problems(html, over).length, 1, JSON.stringify(over));
  }
});

test('measure: only its own console line is read', () => {
  assert.deepEqual(measureOf('FREESTILL_MEASURE {"moved":false,"prices":[]}'), {moved: false, prices: []});
  for (const line of ['hola', 'FREESTILL_MEASURE {', 'FREESTILL_MEASURE {"a":1}', undefined]) assert.equal(measureOf(line), null);
});
