// Pixel regression of `brand_still` (m-25042547) against a RUNNING render service:
//
//   node scripts/brand-still-regression.mjs [BASE_URL]            compare (exit 1 on a change)
//   node scripts/brand-still-regression.mjs [BASE_URL] --update   rewrite the expected images
//
// The business, its pictures and its data (regression/brand_still) are invented; no client data
// belongs here. A change that is meant bumps `engine_revision` and updates the images with it.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {comparePixels, decodePng, LIMITS} from './png-compare.mjs';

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
for (const [recipe, {format}] of Object.entries(system.recipes)) {
  const port = PORTS[format];
  const jobId = crypto.randomUUID();
  await call('/render', {
    method: 'POST',
    headers: {'content-type': 'application/json'},
    body: JSON.stringify({jobId, templateId: 'brand_still', version: 1, outputs: [port], props: {system, recipe, content: content[recipe]}}),
  });
  let job;
  do {
    await sleep(300);
    job = await (await call(`/jobs/${jobId}`)).json();
  } while (!['completed', 'failed', 'cancelled'].includes(job.status));
  if (job.status !== 'completed') throw new Error(`${recipe}: ${JSON.stringify(job)}`);
  const png = Buffer.from(await (await call(`/jobs/${jobId}/outputs/${port}`)).arrayBuffer());
  const problems = [...(job.outputs[port].report?.warnings ?? [])];
  const expected = path.join(dir, `${recipe}.png`);
  if (update) {
    fs.writeFileSync(expected, png);
  } else {
    const {visiblePct, worstCell} = comparePixels(decodePng(fs.readFileSync(expected)), decodePng(png));
    console.log(`${recipe}: ${visiblePct.toFixed(3)}% of the pixels differ, worst cell ${worstCell.pct.toFixed(1)}% at ${worstCell.x},${worstCell.y}`);
    if (visiblePct > LIMITS.visiblePct || worstCell.pct > LIMITS.cellPct) problems.push('the drawing changed');
  }
  if (problems.length) {
    failed = true;
    fs.mkdirSync(out, {recursive: true});
    fs.writeFileSync(path.join(out, `brand_still-${recipe}.png`), png);
    console.error(`${recipe}: ${problems.join('; ')} (drawn: scripts/smoke-out/brand_still-${recipe}.png)`);
  }
}
process.exit(failed ? 1 : 0);
