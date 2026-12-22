// node --test: what the pixel regression of `brand_still` (scripts/brand-still-regression.mjs)
// stands on, without Chromium: its invented style, the expected images and the comparison.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {changed, comparePixels, decodePng, LIMITS} from '../scripts/png-compare.mjs';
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
  noise.pixels.forEach((v, i) => (noise.pixels[i] = v + ((i % 7) - 3) * 8));
  assert.deepEqual(comparePixels(image(), noise).visiblePct, 0);
  const moved = image();
  for (let y = 90; y < 104; y++) for (let x = 90; x < 100; x++) moved.pixels.fill(0, (y * 400 + x) * 3, (y * 400 + x) * 3 + 3);
  const {visiblePct, worstCell} = comparePixels(image(), moved);
  assert.ok(visiblePct < LIMITS.visiblePct, 'too small to see in the whole image');
  assert.ok(worstCell.pct > LIMITS.cellPct);
  assert.deepEqual([worstCell.x, worstCell.y], [80, 80]);
});

/** A dark ground with faint stripes of a lighter shade, and one bright "letter". */
const piece = ({stripes = true, letter = true} = {}) => {
  const image = {width: 128, height: 128, bpp: 3, pixels: Buffer.alloc(128 * 128 * 3)};
  for (let y = 0; y < 128; y++) {
    for (let x = 0; x < 128; x++) {
      const lit = letter && x >= 37 && x < 45 && y >= 34 && y < 62;
      const stripe = stripes && x % 24 < 12;
      image.pixels.set(lit ? [250, 244, 230] : stripe ? [13, 87, 66] : [11, 79, 59], (y * 128 + x) * 3);
    }
  }
  return image;
};

test('a wrong shade on every channel fails, also below the visible difference', () => {
  for (const by of [30, 10, 4]) {
    const darker = piece();
    darker.pixels.forEach((v, i) => (darker.pixels[i] = Math.max(0, v - by)));
    assert.ok(changed(comparePixels(piece(), darker)), `-${by}`);
  }
  assert.ok(!changed(comparePixels(piece(), piece())));
});

test('a faint layer that vanishes fails, over the image or in one tile', () => {
  const gone = comparePixels(piece(), piece({stripes: false}));
  assert.equal(gone.visiblePct, 0, 'no single pixel is visibly different');
  assert.ok(changed(gone));
  const glow = piece();
  for (let y = 80; y < 96; y++) for (let x = 80; x < 96; x++) glow.pixels[(y * 128 + x) * 3] += 6;
  const lost = comparePixels(glow, piece());
  assert.ok(lost.meanShift.every((shift) => Math.abs(shift) <= LIMITS.meanShift), 'too small for the whole image');
  assert.deepEqual(lost.worstTile, {x: 80, y: 80, shift: -6});
  assert.ok(changed(lost));
});

test('a one pixel blur of the edges of a letter passes', () => {
  const sharp = piece();
  const soft = piece();
  // each edge pixel takes a tenth of each neighbour, as another rasterizer's antialiasing would
  for (let y = 1; y < 127; y++) {
    for (let x = 1; x < 127; x++) {
      const i = (y * 128 + x) * 3;
      const near = [i - 3, i + 3, i - 128 * 3, i + 128 * 3];
      if (near.every((n) => Math.abs(sharp.pixels[n] - sharp.pixels[i]) < 64)) continue;
      for (let c = 0; c < 3; c++) soft.pixels[i + c] = Math.round(sharp.pixels[i + c] * 0.6 + near.reduce((sum, n) => sum + sharp.pixels[n + c], 0) * 0.1);
    }
  }
  const blurred = comparePixels(sharp, soft);
  assert.ok(!sharp.pixels.equals(soft.pixels), 'the edge did change');
  assert.ok(!changed(blurred), JSON.stringify(blurred));
});
