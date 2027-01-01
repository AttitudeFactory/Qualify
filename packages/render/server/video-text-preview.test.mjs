// `assets/video-text-layout.js` is what `preview/video-text-preview.ts` builds now.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {OUTPUT, bundle} from '../scripts/build-preview-layout.mjs';

test('the preview bundle is up to date (npm run build:preview)', async () => {
  const committed = (await readFile(OUTPUT, 'utf8')).replaceAll('\r\n', '\n');
  assert.equal(committed, await bundle());
});
