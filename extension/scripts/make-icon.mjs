// Draws the 128×128 store icon (media/icon.png) with plain Node: no image library needed.
// A rounded blue square, a white magnifier and a check mark inside the lens.
// Each pixel is sampled 4×4 times → smooth (anti-aliased) edges.   Run:  node scripts/make-icon.mjs

import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import * as zlib from "node:zlib";

const SIZE = 128;
const SAMPLES = 4;
const BACK = [44, 100, 209];          // blue
const FRONT = [255, 255, 255];        // white

// distance from point p to the segment a-b
function segment(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(px - ax - t * dx, py - ay - t * dy);
}

function insideSquare(x, y) {                         // rounded square, corner radius 26
  const r = 26, cx = Math.min(Math.max(x, r), SIZE - r), cy = Math.min(Math.max(y, r), SIZE - r);
  return Math.hypot(x - cx, y - cy) <= r;
}

function insideMark(x, y) {
  const ring = Math.abs(Math.hypot(x - 54, y - 54) - 30) <= 6;           // the lens
  const handle = segment(x, y, 76, 76, 104, 104) <= 8;                     // the handle
  const check = segment(x, y, 40, 55, 50, 65) <= 5 || segment(x, y, 50, 65, 69, 44) <= 5;
  return ring || handle || check;
}

const rows = [];
for (let y = 0; y < SIZE; y++) {
  const row = Buffer.alloc(1 + SIZE * 4);              // filter byte 0 + RGBA per pixel
  for (let x = 0; x < SIZE; x++) {
    let square = 0, mark = 0;
    for (let sy = 0; sy < SAMPLES; sy++) {
      for (let sx = 0; sx < SAMPLES; sx++) {
        const px = x + (sx + 0.5) / SAMPLES, py = y + (sy + 0.5) / SAMPLES;
        if (insideSquare(px, py)) { square++; if (insideMark(px, py)) mark++; }
      }
    }
    const n = SAMPLES * SAMPLES, alpha = square / n, white = square ? mark / square : 0;
    const color = BACK.map((b, i) => Math.round(b + (FRONT[i] - b) * white));
    row.set([...color, Math.round(alpha * 255)], 1 + x * 4);
  }
  rows.push(row);
}

// PNG = signature + IHDR + IDAT (zlib of the rows) + IEND, each chunk with a CRC
function chunk(type, data) {
  const head = Buffer.alloc(8);
  head.writeUInt32BE(data.length, 0);
  head.write(type, 4, "ascii");
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(zlib.crc32(Buffer.concat([Buffer.from(type, "ascii"), data])) >>> 0, 0);
  return Buffer.concat([head, data, crc]);
}
const header = Buffer.alloc(13);
header.writeUInt32BE(SIZE, 0);
header.writeUInt32BE(SIZE, 4);
header.set([8, 6, 0, 0, 0], 8);                       // 8-bit, RGBA, no interlace
const png = Buffer.concat([
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
  chunk("IHDR", header),
  chunk("IDAT", zlib.deflateSync(Buffer.concat(rows))),
  chunk("IEND", Buffer.alloc(0)),
]);
const out = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "media", "icon.png");
fs.writeFileSync(out, png);
console.log(`wrote ${out} (${png.length} bytes)`);
