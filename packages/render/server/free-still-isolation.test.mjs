// node --test, with the real Chromium: a hostile design given straight to the composition, past the
// 422 check, runs no script and reaches no server. Needs the built bundle and Remotion's Chrome, so
// it is skipped outside the image: `docker exec <render> node --test server/free-still-isolation.test.mjs`.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import {after, before, test} from 'node:test';
import {setTimeout as sleep} from 'node:timers/promises';
import {renderStill, selectComposition} from '@remotion/renderer';
import {config} from './config.mjs';
import {measureOf} from './free-still.mjs';

const skip = fs.existsSync(path.join(config.bundleDir, 'index.html')) ? false : 'no built bundle';
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');

let trap;
let base;
let hits = [];
let other; // a second address, only for the hint that opens a connection without asking for anything
let connections = 0;
before(async () => {
  trap = http.createServer((req, res) => {
    hits.push(req.url);
    // `/slow` is a photo of the job the design does not draw: it holds the still for a second and a
    // half after the frame loaded, so a late request or navigation of the design is seen too
    setTimeout(() => res.writeHead(200, {'content-type': 'image/png'}).end(PIXEL), req.url === '/slow' ? 1500 : 0);
  });
  other = http.createServer((req, res) => res.end()).on('connection', () => (connections += 1));
  await new Promise((resolve) => other.listen(0, '127.0.0.1', resolve));
  await new Promise((resolve) => trap.listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${trap.address().port}`;
});
after(() => [trap, other].forEach((s) => s.close()));

const draw = async (html, images = {}, asked = {}) => {
  hits = [];
  connections = 0;
  const logs = [];
  const out = path.join(os.tmpdir(), `free-still-${process.pid}.png`);
  const inputProps = {html, images: {slow: `${base}/slow`, ...images}, fonts: ['Archivo'], ...asked};
  const common = {serveUrl: config.bundleDir, inputProps, chromiumOptions: {enableMultiProcessOnLinux: true}, logLevel: 'error'};
  const composition = await selectComposition({...common, id: 'free-still-v1--feed'});
  try {
    await renderStill({...common, composition, output: out, imageFormat: 'png', onBrowserLog: ({text}) => logs.push(text)});
  } finally {
    fs.rmSync(out, {force: true});
  }
  return logs.join('\n');
};
const page = (body, head = '') => `<!doctype html><html><head>${head}</head><body>${body}</body></html>`;

test('control: the trap sees what the job does allow', {skip}, async () => {
  await draw(page('<img src="asset:foto">'), {foto: `${base}/foto`});
  assert.ok(hits.includes('/foto') && hits.includes('/slow'), hits.join());
});

const run = (id) => `console.log('RAN ${id}');new Image().src='${base}/ran-${id}'`;
const HOSTILE = {
  script: () => page(`<script>${run('script')}</script><svg><script>${run('svg')}</script></svg>`),
  'event handlers': () => page(`<img src="x:" onerror="${run('onerror')}"><svg onload="${run('onload')}"></svg>`),
  'external image': () => page(`<img src="${base}/img"><svg><image href="${base}/svg"></image></svg><p style="background:url(${base}/css)">x</p>`),
  'external font': () => page('<p style="font-family:x">x</p>', `<style>@font-face{font-family:x;src:url(${base}/font)}</style>`),
  'css import': () => page('', `<style>@import "${base}/import";</style><link rel="stylesheet" href="${base}/link">`),
  iframe: () => page(`<iframe src="${base}/iframe"></iframe><object data="${base}/object"></object><embed src="${base}/embed">`),
  'meta refresh': () => page('', `<meta http-equiv="refresh" content="0;url=${base}/refresh">`),
  'javascript url': () => page(`<iframe src="javascript:${run('js')}"></iframe><a href="javascript:${run('a')}">x</a>`),
  'a policy of its own': () => page(`<img src="${base}/loose">`, `<meta http-equiv="Content-Security-Policy" content="default-src *"><base href="${base}/">`),
  'another file of the same server': () => page(`<img src="${base}/foto-of-another-job"><p style="background:url(${base}/slow/other)">x</p>`),
  'a url split over two styles': () => page('<div>x</div>', `<style>div{background:ur</style><style>l(${base}/split)}</style><style>@im</style><style>port '${base}/split-import';</style>`),
  'a url hidden by a comment': () => page('<div>x</div>', `<style>i{background:url(#a/*)}div{background:url(${base}/comment)}q{d:url(/*/)}</style>`),
  'a url hidden by a form feed': () => page('<div>x</div>', `<style>i{x:"\f"/*"}div{background:url(${base}/feed)}q{x:"*/}</style>`),
  'image-set and src()': () => page(`<div style="background:image-set('${base}/set' 1x)">x</div><div style="background:src('${base}/src')">x</div><svg><rect width="9" height="9" mask="image-set('${base}/mask' 1x)"></rect></svg>`),
  'a local file': () => page('<img src="file:///etc/hostname"><div style="background:url(file:///x.png)">x</div>'),
  'resource hints': () => page('', `<link rel="preconnect" href="http://127.0.0.1:${other.address().port}"><link rel="preload" as="image" href="${base}/preload"><link rel="prefetch" href="${base}/prefetch">`),
};

for (const [name, html] of Object.entries(HOSTILE)) {
  test(`past the check, ${name}: nothing runs and nothing leaves`, {skip}, async (t) => {
    let logs = '';
    try {
      logs = await draw(html());
    } catch (error) {
      t.diagnostic(`the still failed: ${String(error.message).split('\n')[0]}`); // refusing to draw is fine
    }
    assert.deepEqual(hits.filter((url) => url !== '/slow'), []);
    assert.equal(connections, 0);
    assert.doesNotMatch(logs, /(^|\n)RAN /);
    if (name === 'script') assert.match(logs, /Blocked script execution/); // it was tried, and seen
  });
}

// Designs the 422 check accepts and Chrome cannot finish, against the whole service.
test('a design that hangs Chrome, or takes all its memory, fails and the next one is drawn', {skip, timeout: 300000}, async () => {
  const port = 3298;
  const url = `http://127.0.0.1:${port}`;
  const server = spawn(process.execPath, ['server.mjs'], {env: {...process.env, PORT: String(port), RENDER_TIMEOUT_SEC: '12'}, stdio: 'ignore'});
  const drawn = async (html) => {
    const jobId = randomUUID();
    const res = await fetch(`${url}/render`, {
      method: 'POST',
      headers: {'content-type': 'application/json'},
      body: JSON.stringify({jobId, templateId: 'free_still', outputs: ['feed'], props: {html, images: {}, fonts: ['Archivo']}}),
    });
    assert.equal(res.status, 202, await res.text());
    for (;;) {
      const job = await (await fetch(`${url}/jobs/${jobId}`)).json();
      if (['completed', 'failed', 'cancelled'].includes(job.status)) return job;
      await sleep(200);
    }
  };
  const doc = (body, css = '') => `<!doctype html><html><head><style>${css}</style></head><body>${body}</body></html>`;
  // noise over the whole canvas, two thousand times: minutes of work, little memory
  const slow = doc(
    `<svg width="1" height="1"><filter id="f"><feturbulence type="turbulence" basefrequency="0.9" numoctaves="9"></feturbulence></filter></svg>${'<div></div>'.repeat(2000)}`,
    'div{position:absolute;inset:0;filter:url(#f);mix-blend-mode:multiply}',
  );
  // every level draws the one below ten times: 10^9 rectangles in under 2 KB
  const levels = Array.from({length: 9}, (_, i) => `<g id="n${i + 1}">${`<use href="#n${i}"></use>`.repeat(10)}</g>`).join('');
  const huge = doc(`<svg><rect id="n0" width="9" height="9"></rect>${levels}</svg>`);
  const next = async () => {
    const job = await drawn(doc('<p>Hola</p>'));
    assert.equal(job.status, 'completed', job.outputs.feed.errorMessage);
  };
  try {
    for (let i = 0; i < 100 && !(await fetch(`${url}/health`).then((r) => r.json(), () => null))?.bundleReady; i++) await sleep(200);
    const hung = await drawn(slow);
    assert.equal(hung.status, 'failed');
    assert.equal(hung.outputs.feed.failureReason, 'timeout', hung.outputs.feed.errorMessage);
    await next();
    // without `render.browser_dies_first` the kernel killed the service at the fourth
    for (let i = 0; i < 6; i++) {
      assert.equal((await drawn(huge)).status, 'failed');
      await next();
    }
    assert.equal(server.exitCode ?? server.signalCode, null);
  } finally {
    server.kill('SIGTERM');
  }
});

// what measure.ts says of a price, with the real layout (Python judges it: `free_still.py`)
const measured = async (body, view, price = '$ 5') => measureOf((await draw(page(body, '<style>p,b{position:absolute;font:100px Archivo;margin:0}</style>'), {}, {measure: price, ...(view ? {view} : {})})).split('\n').find((line) => measureOf(line)));

test('measure: the other figures, and nothing of the price', {skip}, async () => {
  const {prices, figures, words} = await measured(
    '<p style="left:100px;top:300px">$ 5 x 20</p><b style="left:500px;top:300px">Combo 12</b><p style="left:100px;top:500px;width:60px">7 8</p>',
  );
  assert.equal(prices.length, 1);
  const [after, combo, seven, eight] = figures;
  assert.equal(figures.length, 4, JSON.stringify(figures));
  assert.ok(after.box[0] > prices[0].at(-1)[2] && after.line[0] < 110, JSON.stringify(after));
  assert.ok(combo.line[0] < 510 && combo.box[0] > 600, JSON.stringify(combo));
  assert.ok(Math.abs(combo.box[2] - combo.box[0] - 2 * combo.digit) < 25, JSON.stringify(combo));
  assert.ok(seven.text === eight.text && eight.line[1] > seven.line[1], JSON.stringify([seven, eight]));
  assert.ok(after.text !== combo.text && combo.text !== seven.text);
  // «x» and «Combo»: the symbol of the price is of the price
  assert.deepEqual(words.map(({starts}) => starts), [true, true, false, false, false, false]);
});

test('measure: a design with no price still says where its figures are', {skip}, async () => {
  const body = '<div style="position:absolute;top:300px;display:flex;font:90px Archivo"><span>10</span><span>50</span></div>';
  const said = await measured(body, undefined, '');
  assert.deepEqual(said.prices, []);
  const [ten, fifty] = said.figures;
  assert.ok(ten.text !== fifty.text && Math.abs(fifty.box[0] - ten.box[2]) < 1, JSON.stringify(said));
  const svg = await measured('<svg width="1080" height="1350"><text x="100" y="400" font-size="90">10</text><text x="260" y="400" font-size="90">50</text></svg>', undefined, '');
  assert.equal(svg.figures.length, 2);
  assert.ok(svg.figures.every(({box, line}) => box[0] >= line[0] - 1 && box[2] <= line[2] + 1), JSON.stringify(svg));
});

test('measure: the words in the row of a figure, and what they are painted with', {skip}, async () => {
  const ink = [17, 17, 17, 1];
  const beside = (body) => measured(`<div style="color:#111"><p style="left:100px;top:300px">$ 5</p>${body}</div>`).then(({words}) => words);
  const said = async (body) => (await beside(body)).map(({color, starts}) => [color, starts]);
  const flex = (html) => `<div style="position:absolute;left:260px;top:300px;display:flex;align-items:center;font:100px Archivo">${html}</div>`;
  const cases = [
    ['<b style="left:260px;top:320px;font-size:40px">300 gr</b>', [[ink, true], [ink, false]]],
    [flex('<span>300</span><span style="font-size:40px">g</span>'), [[ink, true]]],
    [flex('<span>2</span><span style="font-size:40px;color:rgba(255,0,0,.5)">x</span><span>1</span>'), [[[255, 0, 0, 0.5], true]]],
    // the paint, not only the colour
    [flex('<span>2</span><span style="-webkit-text-fill-color:transparent">x</span><span>1</span>'), [[[0, 0, 0, 0], true]]],
    ['<svg style="position:absolute;left:0;top:0" width="1080" height="1350"><text x="260" y="400" font-size="100" fill="#0a0b0c">50 g</text></svg>', [[[10, 11, 12, 1], true]]],
    // a sign is said, and that it starts no word
    [flex('<span>- 50</span>'), [[ink, false]]],
    // the word is in the row above: what is drawn against the price is only «50»
    ['<b style="left:260px;top:200px;width:120px;line-height:100px">son 50</b>', []],
    // what the price has of its own is not a word
    [flex('<span>50</span>'), []],
  ];
  for (const [body, words] of cases) assert.deepEqual(await said(body), words, body);
  // where it is: between the two figures
  const {figures, words} = await measured(flex('<span>2</span><span style="font-size:40px">x</span><span>1</span>'), undefined, '');
  assert.ok(words[0].box[0] >= figures[0].box[2] - 1 && words[0].box[2] <= figures[1].box[0] + 1, JSON.stringify({figures, words}));
});

test('measure: a price in a mirror or upside down, however it is turned', {skip}, async () => {
  const html = (style, outer = '') => `<div style="${outer}"><p style="left:300px;top:300px;${style}">$ 5</p></div>`;
  const svg = (attrs) => `<svg width="1080" height="1350"><text x="0" y="0" font-size="100" ${attrs}>$ 5</text></svg>`;
  const cases = [
    [html(''), false],
    [html('transform:rotate(-12deg) skewX(-10deg)'), false],
    [html('transform:rotate(90deg)'), false],
    [html('transform:scaleX(-1)'), true],
    [html('scale:-1 1'), true],
    [html('rotate:180deg'), true],
    [html('', 'transform:scaleY(-1);transform-origin:0 400px'), true],
    [svg('transform="translate(300 400) rotate(10)"'), false],
    [svg('transform="translate(600 400) scale(-1 1)"'), true],
    [svg('style="translate:600px 400px;rotate:180deg"'), true],
  ];
  for (const [body, turned] of cases) assert.deepEqual((await measured(body, 'alone')).turned, [turned], body);
});
