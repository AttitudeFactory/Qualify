// node --test: what the pixel regression of `brand_still` (scripts/brand-still-regression.mjs)
// stands on, without Chromium: its invented style, the expected images and the comparison.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {comparePixels, decodePng, LIMITS} from '../scripts/png-compare.mjs';
import {validateProps} from './validate.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const manifest = JSON.parse(fs.readFileSync(path.join(here, '..', 'templates', 'brand_still', 'manifest.json'), 'utf8'));
const ASSET = `asset://${'a'.repeat(64)}`;
const regression = path.join(here, '..', 'regression', 'brand_still');
const regressionJson = (file) => JSON.parse(fs.readFileSync(path.join(regression, file), 'utf8'));

test('the invented style of the pixel regression is valid and has an expected image per recipe', () => {
  const system = regressionJson('style.json');
  const pieces = regressionJson('content.json');
  const ports = {'4:5': 'feed', '1:1': 'square', '9:16': 'story'};
  const hashed = (v) => JSON.parse(JSON.stringify(v).replace(/asset:\/\/[\w-]+/g, ASSET));
  for (const [recipe, {format}] of Object.entries(system.recipes)) {
    assert.deepEqual(validateProps(manifest, {system, recipe, content: hashed(pieces[recipe])}, [ports[format]]), [], recipe);
    const {width, height} = decodePng(fs.readFileSync(path.join(regression, `${recipe}.png`)));
    assert.deepEqual([width, height], [manifest.outputs[ports[format]].width, manifest.outputs[ports[format]].height], recipe);
  }
});

test('the pixel comparison passes antialiasing noise and fails a small word that moved', () => {
  const image = () => ({width: 400, height: 400, bpp: 3, pixels: Buffer.alloc(400 * 400 * 3, 200)});
  const noise = image();
  noise.pixels.forEach((v, i) => (noise.pixels[i] = v + (i % 7) * 4));
  assert.deepEqual(comparePixels(image(), noise).visiblePct, 0);
  const moved = image();
  for (let y = 90; y < 104; y++) for (let x = 90; x < 100; x++) moved.pixels.fill(0, (y * 400 + x) * 3, (y * 400 + x) * 3 + 3);
  const {visiblePct, worstCell} = comparePixels(image(), moved);
  assert.ok(visiblePct < LIMITS.visiblePct, 'too small to see in the whole image');
  assert.ok(worstCell.pct > LIMITS.cellPct);
  assert.deepEqual([worstCell.x, worstCell.y], [80, 80]);
});
