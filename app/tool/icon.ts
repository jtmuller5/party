import {deflateSync} from 'zlib';

/**
 * PARTY'S LAUNCHER ICON: a home screen in small. A grid of nine rounded app tiles in the
 * colours the app gives a project without an icon, on a dark ground, one of them wearing
 * the orange badge that says a project is waiting on you. (A pixel knight until
 * 2026-12-03, when the app's characters gave way to each project's own icon.)
 * `npm run icon` writes every density.
 */

type RGBA = [number, number, number, number];
export class Raster {
  data: Uint8Array;
  constructor(public w: number, public h: number) {
    this.data = new Uint8Array(w * h * 4);
  }
  /** Source-over a colour onto one pixel, with coverage [a] in 0..1. */
  blend(x: number, y: number, [r, g, b, a]: RGBA) {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h || a <= 0) return;
    const i = (y * this.w + x) * 4;
    const da = this.data[i + 3] / 255;
    const oa = a + da * (1 - a);
    const mix = (s: number, d: number) => (oa ? (s * a + d * da * (1 - a)) / oa : 0);
    this.data[i] = Math.round(mix(r, this.data[i]));
    this.data[i + 1] = Math.round(mix(g, this.data[i + 1]));
    this.data[i + 2] = Math.round(mix(b, this.data[i + 2]));
    this.data[i + 3] = Math.round(oa * 255);
  }
  /** Fill wherever [inside] holds, 4x4 supersampled for smooth edges. */
  fill(inside: (x: number, y: number) => boolean, c: RGBA, box = {x0: 0, y0: 0, x1: this.w, y1: this.h}) {
    for (let y = Math.max(0, Math.floor(box.y0)); y < Math.min(this.h, Math.ceil(box.y1)); y++) {
      for (let x = Math.max(0, Math.floor(box.x0)); x < Math.min(this.w, Math.ceil(box.x1)); x++) {
        let n = 0;
        for (let sy = 0; sy < 4; sy++) for (let sx = 0; sx < 4; sx++) if (inside(x + (sx + 0.5) / 4, y + (sy + 0.5) / 4)) n++;
        if (n) this.blend(x, y, [c[0], c[1], c[2], (c[3] * n) / 16]);
      }
    }
  }
  png(): Buffer {
    const raw = Buffer.alloc((this.w * 4 + 1) * this.h);
    for (let y = 0; y < this.h; y++) {
      raw[y * (this.w * 4 + 1)] = 0;
      Buffer.from(this.data.buffer, y * this.w * 4, this.w * 4).copy(raw, y * (this.w * 4 + 1) + 1);
    }
    const chunk = (type: string, body: Buffer) => {
      const len = Buffer.alloc(4);
      len.writeUInt32BE(body.length);
      const tb = Buffer.concat([Buffer.from(type, 'ascii'), body]);
      const crc = Buffer.alloc(4);
      crc.writeUInt32BE(crc32(tb));
      return Buffer.concat([len, tb, crc]);
    };
    const ihdr = Buffer.alloc(13);
    ihdr.writeUInt32BE(this.w, 0);
    ihdr.writeUInt32BE(this.h, 4);
    ihdr[8] = 8;
    ihdr[9] = 6;
    return Buffer.concat([
      Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
      chunk('IHDR', ihdr),
      chunk('IDAT', deflateSync(raw)),
      chunk('IEND', Buffer.alloc(0)),
    ]);
  }
}

let table: number[] | null = null;
function crc32(b: Buffer): number {
  if (!table) {
    table = [];
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table.push(c >>> 0);
    }
  }
  let c = 0xffffffff;
  for (const x of b) c = table[(c ^ x) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const hex = (s: string, a = 1): RGBA => [parseInt(s.slice(1, 3), 16), parseInt(s.slice(3, 5), 16), parseInt(s.slice(5, 7), 16), a];

/** The dark ground, top a little lighter than the bottom, in a [size] square. */
export function drawBackground(r: Raster, size: number) {
  const top = hex('#20263a');
  const bottom = hex('#11141c');
  for (let y = 0; y < size; y++) {
    const k = y / Math.max(1, size - 1);
    const c: RGBA = [0, 1, 2].map(i => Math.round(top[i] + (bottom[i] - top[i]) * k)) as unknown as RGBA;
    c[3] = 1;
    for (let x = 0; x < size; x++) r.blend(x, y, c);
  }
}

/** The tiles, left to right and top to bottom: the app's letter-tile colours. */
export const TILES = ['#3b82f6', '#22c55e', '#6366f1', '#a855f7', '#14b8a6', '#ef4444', '#ec4899', '#f59e0b', '#84cc16'];
const BADGE = '#f08a24';

/**
 * The grid of tiles, centred in a [size] square and [span] of it wide, with the badge on
 * the top right tile's corner.
 */
export function drawGrid(r: Raster, size: number, span = 0.5) {
  const n = 3;
  const total = size * span;
  const gap = total * 0.1;
  const tile = (total - gap * (n - 1)) / n;
  const radius = tile * 0.26;
  const x0 = (size - total) / 2;
  const y0 = (size - total) / 2;
  for (let row = 0; row < n; row++)
    for (let col = 0; col < n; col++) {
      const tx = x0 + col * (tile + gap);
      const ty = y0 + row * (tile + gap);
      const inside = roundRect(tile, radius);
      r.fill((x, y) => inside(x - tx, y - ty) >= 0.5, hex(TILES[row * n + col]), {x0: tx, y0: ty, x1: tx + tile, y1: ty + tile});
    }
  // The badge: a dot over the top right tile's corner, ringed in the ground's colour. Set
  // in from the corner so it stays inside a launcher's mask with the rest.
  const cx = x0 + total - tile * 0.2;
  const cy = y0 + tile * 0.2;
  const rad = tile * 0.3;
  const ring = rad + tile * 0.1;
  const box = {x0: cx - ring, y0: cy - ring, x1: cx + ring, y1: cy + ring};
  r.fill((x, y) => Math.hypot(x - cx, y - cy) <= ring, hex('#1c2130'), box);
  r.fill((x, y) => Math.hypot(x - cx, y - cy) <= rad, hex(BADGE), box);
}

/** Clip a raster to a shape: everything outside goes transparent. */
export function mask(r: Raster, inside: (x: number, y: number) => number) {
  for (let y = 0; y < r.h; y++)
    for (let x = 0; x < r.w; x++) {
      const i = (y * r.w + x) * 4 + 3;
      r.data[i] = Math.round(r.data[i] * inside(x + 0.5, y + 0.5));
    }
}

/** Coverage of a rounded square or a circle, 0..1, softened over a pixel. */
export const roundRect = (size: number, radius: number) => (x: number, y: number) => {
  const cx = Math.min(Math.max(x, radius), size - radius);
  const cy = Math.min(Math.max(y, radius), size - radius);
  const d = Math.hypot(x - cx, y - cy) - radius;
  return Math.max(0, Math.min(1, 0.5 - d));
};
