// Decode an 8-bit RGB/RGBA PNG and compare two of them, with no dependency.
import zlib from 'node:zlib';

/** A channel difference below this is antialiasing: it may change with the machine's CPU. */
const VISIBLE = 32;
const CELL = 40;
/** A real change moves a whole word or shape, so it fills some 40 px cell even when it is small. */
export const LIMITS = {visiblePct: 0.1, cellPct: 6};

export const decodePng = (png) => {
  if (png.readUInt32BE(0) !== 0x89504e47) throw new Error('not a PNG');
  let head = null;
  const data = [];
  for (let at = 8; at < png.length; ) {
    const size = png.readUInt32BE(at);
    const type = png.toString('latin1', at + 4, at + 8);
    const body = png.subarray(at + 8, at + 8 + size);
    if (type === 'IHDR') head = {width: body.readUInt32BE(0), height: body.readUInt32BE(4), depth: body[8], color: body[9], interlace: body[12]};
    if (type === 'IDAT') data.push(body);
    at += size + 12;
  }
  if (!head || head.depth !== 8 || ![2, 6].includes(head.color) || head.interlace) throw new Error(`unsupported PNG ${JSON.stringify(head)}`);
  const {width, height} = head;
  const bpp = head.color === 6 ? 4 : 3;
  const stride = width * bpp;
  const raw = zlib.inflateSync(Buffer.concat(data));
  const pixels = Buffer.alloc(stride * height);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    for (let i = 0; i < stride; i++) {
      const left = i >= bpp ? pixels[y * stride + i - bpp] : 0;
      const up = y ? pixels[(y - 1) * stride + i] : 0;
      const corner = y && i >= bpp ? pixels[(y - 1) * stride + i - bpp] : 0;
      let guess = 0;
      if (filter === 1) guess = left;
      else if (filter === 2) guess = up;
      else if (filter === 3) guess = (left + up) >> 1;
      else if (filter === 4) {
        const [a, b, c] = [Math.abs(up - corner), Math.abs(left - corner), Math.abs(left + up - 2 * corner)];
        guess = a <= b && a <= c ? left : b <= c ? up : corner;
      }
      pixels[y * stride + i] = raw[y * (stride + 1) + 1 + i] + guess;
    }
  }
  return {width, height, bpp, pixels};
};

/** Share of visibly different pixels, in all and in the worst cell, 0..100. */
export const comparePixels = (a, b) => {
  if (a.width !== b.width || a.height !== b.height) throw new Error(`sizes differ: ${a.width}x${a.height}, ${b.width}x${b.height}`);
  const cols = Math.ceil(a.width / CELL);
  const cells = new Array(cols * Math.ceil(a.height / CELL)).fill(0);
  let total = 0;
  for (let y = 0; y < a.height; y++) {
    for (let x = 0; x < a.width; x++) {
      const [i, j] = [(y * a.width + x) * a.bpp, (y * a.width + x) * b.bpp];
      if ([0, 1, 2].some((c) => Math.abs(a.pixels[i + c] - b.pixels[j + c]) > VISIBLE)) {
        total++;
        cells[Math.floor(y / CELL) * cols + Math.floor(x / CELL)]++;
      }
    }
  }
  const worst = cells.reduce((best, n, i) => (n > cells[best] ? i : best), 0);
  return {
    visiblePct: (total * 100) / (a.width * a.height),
    worstCell: {x: (worst % cols) * CELL, y: Math.floor(worst / cols) * CELL, pct: (cells[worst] * 100) / CELL ** 2},
  };
};
