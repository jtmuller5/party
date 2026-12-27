import {deflateSync} from 'zlib';

/**
 * PARTY'S LAUNCHER ICON: a party popper going off, its confetti in the colours the app
 * gives a project without an icon, on a dark ground. (A grid of app tiles until
 * 2026-12-27, a pixel knight before that.) `npm run icon` writes every density.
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

const CONE = '#fbbf24';
const STRIPE = '#f08a24';
const MOUTH = '#9a4a0c';

/**
 * The confetti, in the popper's own axes: [u] runs out of the mouth, [v] across it, both
 * as a share of the drawing's radius. A piece with no length is a dot; [turn] is in degrees.
 */
const CONFETTI: {u: number; v: number; color: string; r: number; len?: number; turn?: number}[] = [
  {u: 0.86, v: 0, color: '#ec4899', r: 0.09},
  {u: 0.62, v: -0.31, color: '#3b82f6', r: 0.07, len: 0.17, turn: -65},
  {u: 0.6, v: 0.36, color: '#22c55e', r: 0.07, len: 0.17, turn: 60},
  {u: 0.3, v: -0.62, color: '#ef4444', r: 0.085},
  {u: 0.3, v: 0.64, color: '#a855f7', r: 0.085},
];
/** The streamer out of the middle of the mouth: a wave, from [from] to [to] along u. */
const STREAMER = {from: 0.02, to: 0.56, swing: 0.09, r: 0.06, color: '#14b8a6'};

/**
 * The popper, inside a circle [radius] of the [size] square wide (a share of the square),
 * so a launcher's round mask never cuts it.
 */
export function drawPopper(r: Raster, size: number, radius = 0.3) {
  const R = size * radius;
  const c = size / 2;
  // A pixel in the popper's axes: it points up and to the right.
  const at = (f: (u: number, v: number) => boolean) => (x: number, y: number) => {
    const dx = (x - c) / R;
    const dy = (y - c) / R;
    return f((dx - dy) * Math.SQRT1_2, (dx + dy) * Math.SQRT1_2);
  };
  // Only the pixels within [reach] of (u, v) are looked at: a big icon draws in seconds.
  const paint = (f: (u: number, v: number) => boolean, color: string, u = -0.5, v = 0, reach = 0.62) => {
    const x = c + (u + v) * Math.SQRT1_2 * R;
    const y = c + (v - u) * Math.SQRT1_2 * R;
    const d = reach * R + 1;
    r.fill(at(f), hex(color), {x0: x - d, y0: y - d, x1: x + d, y1: y + d});
  };

  const tip = -0.9; // the middle of the cone's rounded tip
  const tipR = 0.08;
  const lip = -0.1; // where the mouth is
  const half = 0.44; // half the mouth's width
  const depth = 0.15; // how round the mouth looks
  // The sides run from the ends of the mouth to a tangent of the round tip: no knob there,
  // and no barbs at the mouth.
  const lean = Math.acos(tipR / Math.hypot(half, lip - tip)) - Math.atan2(lip - tip, half);
  const width = (u: number) => tipR / Math.cos(lean) + (u - tip) * Math.tan(lean);
  const mouth = (k: number) => (u: number, v: number) => ((u - lip) / (depth * k)) ** 2 + (v / (half * k)) ** 2 <= 1;
  const cone = (u: number, v: number) =>
    Math.hypot(u - tip, v) <= tipR || (u >= tip - tipR * Math.sin(lean) && u <= lip && Math.abs(v) <= width(u)) || mouth(1)(u, v);
  paint(cone, CONE);
  // Two bands round the cone, bowed like its mouth.
  for (const [from, to] of [[-0.8, -0.65], [-0.5, -0.33]]) {
    const bow = (u: number, v: number) => u + depth * (width(u) / half) * Math.sqrt(Math.max(0, 1 - (v / width(u)) ** 2));
    paint((u, v) => cone(u, v) && u < lip && bow(u, v) >= from + 0.05 && bow(u, v) <= to + 0.05, STRIPE);
  }
  paint(mouth(0.78), MOUTH);

  const {from, to, swing, r: thick, color} = STREAMER;
  const wave: [number, number][] = Array.from({length: 41}, (_, i) => {
    const k = i / 40;
    return [from - 0.1 + (to - from + 0.1) * k, swing * Math.sin(k * Math.PI * 2.5)];
  });
  paint((u, v) => Math.abs(v) <= swing + thick && wave.some(([a, b]) => Math.hypot(u - a, v - b) <= thick), color, (from + to) / 2, 0, 0.45);
  for (const p of CONFETTI) {
    const h = (p.len ?? 0) / 2;
    const a = ((p.turn ?? 0) * Math.PI) / 180;
    paint((u, v) => {
      const du = u - p.u;
      const dv = v - p.v;
      const along = Math.max(-h, Math.min(h, du * Math.cos(a) + dv * Math.sin(a)));
      return Math.hypot(du - along * Math.cos(a), dv - along * Math.sin(a)) <= p.r;
    }, p.color, p.u, p.v, h + p.r);
  }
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
