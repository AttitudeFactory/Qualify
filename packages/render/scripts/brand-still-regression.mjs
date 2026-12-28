// Pixel regression of `brand_still` (m-25042547) against a RUNNING render service:
//
//   node scripts/brand-still-regression.mjs [BASE_URL]            compare (exit 1 on a change)
//   node scripts/brand-still-regression.mjs [BASE_URL] --update   rewrite the expected images
//
// It also asserts the render's report: no warning for these pieces, and a character the face lacks
// is named.
//
// The business, its pictures and its data (regression/brand_still) are invented; no client data
// belongs here. A change that is meant bumps `engine_revision` and updates the images with it.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {changed, comparePixels, decodePng} from './png-compare.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const dir = path.join(here, '..', 'regression', 'brand_still');
const args = process.argv.slice(2);
const update = args.includes('--update');
const base = args.find((a) => !a.startsWith('--')) ?? 'http://127.0.0.1:3200';
const PORTS = {'4:5': 'feed', '1:1': 'square', '9:16': 'story'};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const call = async (url, init) => {
  const res = await fetch(`${base}${url}`, init);
  if (!res.ok) throw new Error(`${url}: ${res.status} ${(await res.text()).slice(0, 800)}`);
  return res;
};

for (let i = 0; ; i++) {
  const health = await fetch(`${base}/health`).then((r) => r.json()).catch(() => null);
  if (health?.bundleReady) break;
  if (i === 60) throw new Error(`the render service at ${base} is not ready`);
  await sleep(1000);
}

const read = (file) => fs.readFileSync(path.join(dir, file), 'utf8');
const ids = {};
for (const file of fs.readdirSync(dir).filter((f) => f.endsWith('.svg'))) {
  const res = await call('/assets', {method: 'POST', headers: {'content-type': 'image/svg+xml'}, body: read(file)});
  ids[path.basename(file, '.svg')] = (await res.json()).assetId;
}
const content = JSON.parse(
  read('content.json').replace(/asset:\/\/([\w-]+)/g, (_, name) => {
    if (!ids[name]) throw new Error(`no ${name}.svg`);
    return `asset://${ids[name]}`;
  }),
);
const system = JSON.parse(read('style.json'));

const out = path.join(here, 'smoke-out');
let failed = false;

/** One still of `recipe` with `data`: its PNG and the warnings of its report. */
const draw = async (recipe, data, style = system) => {
  const port = PORTS[system.recipes[recipe].format];
  const jobId = crypto.randomUUID();
  await call('/render', {
    method: 'POST',
    headers: {'content-type': 'application/json'},
    body: JSON.stringify({jobId, templateId: 'brand_still', version: 1, outputs: [port], props: {system: style, recipe, content: data}}),
  });
  let job;
  do {
    await sleep(300);
    job = await (await call(`/jobs/${jobId}`)).json();
  } while (!['completed', 'failed', 'cancelled'].includes(job.status));
  if (job.status !== 'completed') throw new Error(`${recipe}: ${JSON.stringify(job)}`);
  const png = Buffer.from(await (await call(`/jobs/${jobId}/outputs/${port}`)).arrayBuffer());
  return {png, warnings: job.outputs[port].report?.warnings ?? []};
};

for (const recipe of Object.keys(system.recipes)) {
  const {png, warnings} = await draw(recipe, content[recipe]);
  const problems = [...warnings];
  const expected = path.join(dir, `${recipe}.png`);
  if (update) {
    fs.writeFileSync(expected, png);
  } else {
    const result = comparePixels(decodePng(fs.readFileSync(expected)), decodePng(png));
    const {visiblePct, worstCell, meanShift, worstTile} = result;
    console.log(
      `${recipe}: ${visiblePct.toFixed(3)}% of the pixels differ, worst cell ${worstCell.pct.toFixed(1)}% at ${worstCell.x},${worstCell.y}; ` +
        `mean shift ${meanShift.map((v) => v.toFixed(2)).join('/')}, worst tile ${worstTile.shift.toFixed(2)} at ${worstTile.x},${worstTile.y}`,
    );
    if (changed(result)) problems.push('the drawing changed');
  }
  if (problems.length) {
    failed = true;
    fs.mkdirSync(out, {recursive: true});
    fs.writeFileSync(path.join(out, `brand_still-${recipe}.png`), png);
    console.error(`${recipe}: ${problems.join('; ')} (drawn: scripts/smoke-out/brand_still-${recipe}.png)`);
  }
}

// The warning end to end: the display face has no arrow. Only its report matters, no expected image.
const {warnings} = await draw('payments', {...content.payments, payments_title: 'Formas de pago →'});
if (warnings.length !== 1 || !warnings[0].startsWith("character '→' (U+2192) is not in Unbounded")) {
  failed = true;
  console.error(`missing character: expected the report to name '→', got ${JSON.stringify(warnings)}`);
}

// The example piece of a brand, for the free design, travels in its style as a layer nobody sees:
// the last one, `opacity: 0`. It moves no pixel of what this template draws.
const example = {kind: 'pattern_image', image: `asset://${ids.invernadero}`, opacity: 0};
const hidden = {...system, background: {...system.background, layers: [...system.background.layers, example]}};
const [seen, same] = [await draw('product_hero', content.product_hero), await draw('product_hero', content.product_hero, hidden)];
if (!decodePng(seen.png).pixels.equals(decodePng(same.png).pixels) || same.warnings.length) {
  failed = true;
  console.error(`the hidden example changed the drawing: ${JSON.stringify(same.warnings)}`);
} else console.log('a hidden example in the style: the same pixels');
process.exit(failed ? 1 : 0);
