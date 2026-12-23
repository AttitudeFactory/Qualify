// node --test: the fonts `brand_still` ships (ADR 52 §2.5). Every family and weight of the closed
// list resolves to a woff2 from the pinned @fontsource packages that draws the glyphs the list
// records for it (the list's licence/glyph data came from github.com/google/fonts, the files do
// not, so the cmap of the files is read here).
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {after, test} from 'node:test';
import zlib from 'node:zlib';
import {buildIndex, copyFonts, INDEX_FILE, packageDir, renderIndex} from '../scripts/brand-still-fonts.mjs';
import {brandStillData, fontPlan} from './brand-still.mjs';

const tdir = path.dirname(INDEX_FILE);
const manifest = JSON.parse(fs.readFileSync(path.join(tdir, 'manifest.json'), 'utf8'));
const {fonts: list, bundle} = brandStillData(manifest);

const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), 'brand-fonts-'));
after(() => fs.rmSync(publicDir, {recursive: true, force: true}));
const out = copyFonts(bundle, publicDir);

/** Code points a woff2 file maps to a glyph (cmap formats 4 and 12; cmap is never transformed). */
const codePoints = (buf) => {
  assert.equal(buf.toString('latin1', 0, 4), 'wOF2');
  let p = 48;
  const base128 = () => {
    let v = 0;
    for (;;) {
      const byte = buf[p++];
      v = v * 128 + (byte & 0x7f);
      if (!(byte & 0x80)) return v;
    }
  };
  const tables = [];
  for (let i = 0; i < buf.readUInt16BE(12); i++) {
    const flags = buf[p++];
    const tag = flags & 0x3f;
    if (tag === 63) p += 4;
    let length = base128();
    // glyf (10) and loca (11) are transformed at version 0, every other table at a non-zero one
    if (tag === 10 || tag === 11 ? flags >> 6 === 0 : flags >> 6 !== 0) length = base128();
    tables.push({tag, length});
  }
  const data = zlib.brotliDecompressSync(buf.subarray(p, p + buf.readUInt32BE(20)));
  let offset = 0;
  let cmap = null;
  for (const t of tables) {
    if (t.tag === 0) cmap = data.subarray(offset, offset + t.length);
    offset += t.length;
  }
  const found = new Set();
  for (let i = 0; i < cmap.readUInt16BE(2); i++) {
    const o = cmap.readUInt32BE(8 + i * 8);
    const format = cmap.readUInt16BE(o);
    if (format === 4) {
      const segments = cmap.readUInt16BE(o + 6);
      for (let s = 0; s < segments; s += 2) {
        const end = cmap.readUInt16BE(o + 14 + s);
        const start = cmap.readUInt16BE(o + 16 + segments + s);
        const delta = cmap.readUInt16BE(o + 16 + 2 * segments + s);
        const at = o + 16 + 3 * segments + s;
        const range = cmap.readUInt16BE(at);
        for (let c = start; c <= end && c !== 0xffff; c++) {
          const raw = range === 0 ? c : cmap.readUInt16BE(at + range + 2 * (c - start));
          if (range === 0 ? (raw + delta) & 0xffff : raw) found.add(c);
        }
      }
    } else if (format === 12) {
      for (let g = 0; g < cmap.readUInt32BE(o + 12); g++) {
        const last = cmap.readUInt32BE(o + 20 + g * 12);
        for (let c = cmap.readUInt32BE(o + 16 + g * 12); c <= last; c++) found.add(c);
      }
    }
  }
  return found;
};

test('the committed index is what the generator builds from the closed list', () => {
  assert.equal(fs.readFileSync(INDEX_FILE, 'utf8'), renderIndex(buildIndex(list)));
  assert.deepEqual(Object.keys(bundle.files), Object.keys(list.families));
});

test('every family and weight of the closed list resolves to a bundled file with its glyphs', () => {
  const problems = [];
  for (const [family, {weights, glyphs}] of Object.entries(list.families)) {
    for (const weight of weights) {
      const face = {family, weight};
      const plan = fontPlan(manifest, {typography: {display: face, body: face, label: face}});
      if (plan.missing.length) {
        problems.push(...plan.missing);
        continue;
      }
      const drawn = plan.faces.display.weights[String(weight)];
      assert.equal(drawn.weight, weight);
      const covered = new Set();
      for (const {file, unicodeRange} of drawn.files) {
        assert.ok(unicodeRange, `${file}: no unicode range`);
        for (const c of codePoints(fs.readFileSync(path.join(publicDir, file)))) covered.add(c);
      }
      const lacks = [...glyphs].filter((ch) => !covered.has(ch.codePointAt(0)));
      if (lacks.length) problems.push(`${family} ${weight} lacks ${lacks.join('')}`);
    }
  }
  assert.deepEqual(problems, []);
});

// a space that does not break is drawn as the common one by the browser when the file lacks it
test('every face draws the dot that parts the lines of an owner', () => {
  const problems = [];
  for (const [family, weights] of Object.entries(bundle.files)) {
    for (const [weight, files] of Object.entries(weights)) {
      const covered = new Set(Object.values(files).flatMap((file) => [...codePoints(fs.readFileSync(path.join(out, file)))]));
      for (const c of [0x20, 0xb7]) if (!covered.has(c)) problems.push(`${family} ${weight} lacks U+${c.toString(16)}`);
    }
  }
  assert.ok(Object.keys(bundle.files).length > 30);
  assert.deepEqual(problems, []);
});

test('only the listed files are copied, each family with its bundle-friendly licence', () => {
  const listed = Object.values(bundle.files).flatMap((w) => Object.values(w).flatMap((s) => Object.values(s)));
  const copied = fs.readdirSync(out);
  assert.deepEqual(copied.filter((f) => f.endsWith('.woff2')).sort(), [...listed].sort());
  assert.equal(copied.length, listed.length + Object.keys(list.families).length);
  for (const [family, {license}] of Object.entries(list.families)) {
    const pkg = JSON.parse(fs.readFileSync(path.join(packageDir(family), 'package.json'), 'utf8'));
    assert.equal(pkg.license, license, family);
    assert.ok(['OFL-1.1', 'Apache-2.0', 'UFL-1.0'].includes(pkg.license), family);
  }
});

// Files that move pixels keep their engine_revision: a new package version or a new list needs a
// bump in manifest.json and its digest here (CONTRACT «brand_still», engine_revision).
// Revisions 2 to 5 changed the drawing, not the files.
const FILES = 'f74407ec18d0abafda03d07bbc0d47b3b069db37ff0bbcbb31486ea4287d3a2a';
const PUBLISHED = {1: FILES, 2: FILES, 3: FILES, 4: FILES, 5: FILES};

test('the bundled files of an engine revision never change', () => {
  const hash = crypto.createHash('sha256').update(fs.readFileSync(INDEX_FILE));
  for (const file of fs.readdirSync(out).filter((f) => f.endsWith('.woff2')).sort()) {
    hash.update(file).update(fs.readFileSync(path.join(out, file)));
  }
  assert.equal(hash.digest('hex'), PUBLISHED[manifest.brand_still.engine_revision]);
});
