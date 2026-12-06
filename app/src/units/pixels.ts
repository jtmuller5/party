import {Argb, lookKey, UnitJob, UnitLook} from './look';

/** The sprite: 16 pixels wide, 24 tall, outlined like the originals. */
export const COLS = 16;
export const ROWS = 24;

/** The character as a grid of colours, null where it is transparent. */
export type Grid = (Argb | null)[][];

/** A colour darkened by [f], alpha kept (Gus's `_shade`, rounding included). */
export function shade(c: Argb, f: number): Argb {
  const a = (c >>> 24) & 0xff;
  const r = (c >>> 16) & 0xff;
  const g = (c >>> 8) & 0xff;
  const b = c & 0xff;
  // Flutter holds each channel as x / 255 and this multiplies it back: keep that path,
  // so a value that lands on .5 rounds the same way.
  const ch = (v: number) => Math.round((v / 255) * 255 * f) & 0xff;
  return ((Math.round((a / 255) * 255) << 24) | (ch(r) << 16) | (ch(g) << 8) | ch(b)) >>> 0;
}

/**
 * A frame of the character: `idle` is the standing sprite (Gus's, pixel for pixel);
 * `work0`.. are its job's working poses, played in WORK_CYCLE's order.
 */
export type Pose = 'idle' | 'work0' | 'work1' | 'work2';

/**
 * Each job's work loop, one pose per tick (about five a second): hammering, a sword
 * swing, drawing the bow, casting, shaking a potion, stabbing.
 */
export const WORK_CYCLE: Record<UnitJob, Pose[]> = {
  machinist: ['work0', 'work0', 'work1', 'work2'],
  knight: ['work0', 'work0', 'idle', 'work1', 'work2', 'idle'],
  archer: ['idle', 'work0', 'work1', 'work1', 'work1', 'work2'],
  mage: ['work0', 'work1', 'work0', 'idle'],
  whiteMage: ['work0', 'work1', 'work0', 'idle'],
  chemist: ['work0', 'work1', 'work0', 'work1', 'idle', 'idle'],
  squire: ['work0', 'work0', 'work1', 'work2'],
};

export function drawPixels(l: UnitLook, pose: Pose = 'idle'): Grid {
  const w = COLS;
  const h = ROWS;
  const g: Grid = Array.from({length: h}, () => Array<Argb | null>(w).fill(null));
  const rect = (x: number, y: number, rw: number, rh: number, c: Argb) => {
    for (let j = y; j < y + rh; j++) {
      for (let i = x; i < x + rw; i++) {
        if (i >= 0 && i < w && j >= 0 && j < h) g[j][i] = c;
      }
    }
  };
  const dot = (x: number, y: number, c: Argb) => rect(x, y, 1, 1, c);

  const outfit = l.outfit;
  const outfitDark = shade(outfit, 0.65);
  const skinDark = shade(l.skin, 0.8);
  const hairDark = shade(l.hair, 0.7);
  const boots = 0xff5a3a22;
  const pants = 0xff3a3340;
  const eye = 0xff1e1a2a;
  const robed = l.job === 'mage' || l.job === 'whiteMage' || l.job === 'chemist';
  // A white mage wears white, with her colour in the trim.
  const white = l.job === 'whiteMage';
  const robe = white ? 0xfff2efe6 : outfit;
  const robeDark = white ? 0xffc9c3b4 : outfitDark;
  const work = pose.startsWith('work') ? Number(pose[4]) : -1;
  // Drawn after the head, for what a pose raises over it.
  let over: (() => void) | null = null;
  // Light with no ink line round it (a spark, a spell), laid on after the outline.
  let glints: Glint[] = [];
  // The body dips a pixel as a blow lands.
  let dip = false;

  // Cape first, so the body covers it.
  if (l.cape) {
    rect(3, 12, 10, 8, shade(l.trim, 0.75));
    rect(4, 19, 8, 1, shade(l.trim, 0.6));
  }

  // Body. The head sits on rows 4-11, the body 12-18, legs and boots below.
  if (robed) {
    rect(4, 12, 8, 7, robe);
    rect(3, 17, 10, 3, robe);
    rect(10, 12, 2, 8, robeDark);
    rect(12, 17, 1, 3, robeDark);
    if (white) {
      // The red triangles along the hem.
      for (const x of [3, 6, 9, 12]) {
        dot(x, 19, outfit);
        dot(x + 1, 19, outfit);
        dot(x, 18, outfit);
      }
    } else {
      rect(7, 12, 2, 6, l.trim); // the front panel
    }
    rect(4, 20, 3, 1, boots);
    rect(9, 20, 3, 1, boots);
  } else {
    rect(4, 12, 8, 5, outfit);
    rect(10, 12, 2, 5, outfitDark);
    rect(4, 16, 8, 1, l.trim); // belt
    dot(7, 16, 0xfff0d070);
    rect(5, 17, 2, 3, pants);
    rect(9, 17, 2, 3, pants);
    rect(4, 20, 3, 1, boots);
    rect(9, 20, 3, 1, boots);
    if (l.job === 'knight') {
      // Armour over the shirt.
      const steel = 0xffb8c0cc;
      rect(4, 12, 8, 3, steel);
      rect(10, 12, 2, 3, shade(steel, 0.75));
      rect(3, 12, 2, 2, steel);
      rect(11, 12, 2, 2, shade(steel, 0.75));
    }
  }
  if (work < 0) {
    // Arms and hands.
    rect(3, 13, 1, 4, robed ? robeDark : outfitDark);
    rect(12, 13, 1, 4, robed ? robeDark : outfitDark);
    dot(3, 17, l.skin);
    dot(12, 17, skinDark);

    // What each job carries.
    switch (l.job) {
      case 'machinist':
        rect(13, 15, 2, 1, 0xff7a7f88); // a gun
        dot(13, 16, 0xff4a3a2a);
        break;
      case 'archer':
        rect(1, 11, 1, 9, 0xff8b5a2b); // a bow
        dot(2, 10, 0xff8b5a2b);
        dot(2, 20, 0xff8b5a2b);
        break;
      case 'knight':
        rect(13, 8, 1, 10, 0xffd8dde6); // a sword
        rect(12, 17, 3, 1, 0xffd8b45a);
        break;
      case 'mage':
        rect(13, 9, 1, 12, 0xff7a5230); // a staff
        rect(12, 8, 3, 2, 0xffe05a3a);
        break;
      case 'whiteMage':
        rect(13, 10, 1, 11, 0xffd8b45a); // a staff
        rect(12, 9, 3, 1, 0xff7ad0f0);
        break;
      case 'chemist':
        rect(13, 16, 2, 2, 0xff6ad0e0); // a potion
        dot(13, 15, 0xfff0ead8);
        break;
      case 'squire':
        rect(13, 13, 1, 6, 0xffd8dde6); // a dagger
        dot(13, 17, 0xff8b5a2b);
        break;
    }
  } else {
    const w = workPose(l.job, work, {rect, dot, arm: robed ? robeDark : outfitDark, skin: l.skin, skinDark});
    dip = w.dip;
    over = w.over ?? null;
    glints = w.glints ?? [];
  }

  const finish = () => {
    (over as (() => void) | null)?.();
    const done = outlined(dip ? dipped(g) : g);
    for (const [x, y, c] of glints) if (done[y][x] == null) done[y][x] = c;
    return done;
  };

  // Head.
  rect(4, 5, 8, 7, l.skin);
  rect(10, 5, 2, 7, skinDark);
  rect(5, 11, 6, 1, skinDark); // chin shadow

  if (l.job === 'mage') {
    // A black mage: no face, a shadow with two yellow eyes, under a straw hat.
    rect(4, 6, 8, 6, 0xff14121c);
    rect(6, 8, 1, 2, 0xfff2d040);
    rect(9, 8, 1, 2, 0xfff2d040);
    const straw = 0xffd8b040;
    const strawDark = shade(straw, 0.75);
    rect(1, 5, 14, 1, straw);
    rect(2, 6, 12, 1, strawDark);
    rect(4, 3, 8, 2, straw);
    rect(5, 1, 6, 2, straw);
    rect(7, 0, 3, 1, straw);
    rect(10, 1, 1, 4, strawDark);
    return finish();
  }

  // Face.
  rect(6, 8, 1, 2, eye);
  rect(9, 8, 1, 2, eye);
  dot(5, 10, 0x55e07070); // blush
  dot(10, 10, 0x55e07070);

  // Hair.
  rect(4, 3, 8, 3, l.hair);
  rect(3, 4, 1, 4, l.hair);
  rect(12, 4, 1, 4, hairDark);
  rect(10, 3, 2, 3, hairDark);
  dot(5, 6, l.hair);
  dot(8, 6, l.hair);
  switch (l.hairStyle) {
    case 'short':
      break;
    case 'long':
      rect(3, 8, 1, 5, l.hair);
      rect(12, 8, 1, 5, hairDark);
      break;
    case 'spiky':
      dot(4, 2, l.hair);
      dot(6, 1, l.hair);
      rect(6, 2, 2, 1, l.hair);
      dot(9, 1, hairDark);
      rect(9, 2, 2, 1, hairDark);
      dot(12, 3, hairDark);
      break;
    case 'tied':
      rect(12, 5, 2, 2, hairDark);
      rect(13, 7, 1, 3, hairDark);
      break;
  }

  // Headgear, by job.
  switch (l.job) {
    case 'knight': {
      const steel = 0xffc4ccd6;
      const steelDark = shade(steel, 0.7);
      rect(3, 2, 10, 4, steel);
      rect(10, 2, 3, 4, steelDark);
      rect(3, 6, 1, 4, steel);
      rect(12, 6, 1, 4, steelDark);
      rect(4, 6, 8, 1, steelDark); // the visor's edge
      rect(7, 0, 2, 2, 0xffc23a3a); // plume
      break;
    }
    case 'archer': {
      const hood = shade(outfit, 0.8);
      rect(3, 2, 10, 4, hood);
      rect(3, 6, 1, 6, hood);
      rect(12, 6, 1, 6, shade(hood, 0.75));
      rect(10, 2, 3, 4, shade(hood, 0.75));
      rect(4, 11, 8, 1, hood); // the cowl under the chin
      break;
    }
    case 'whiteMage': {
      // The white hood, pointed, with the robe's red at its edge.
      const hood = 0xfff2efe6;
      const hoodDark = 0xffc9c3b4;
      rect(3, 2, 10, 4, hood);
      rect(5, 1, 6, 1, hood);
      rect(7, 0, 2, 1, hood);
      rect(10, 1, 3, 5, hoodDark);
      rect(3, 6, 1, 6, hood);
      rect(12, 6, 1, 6, hoodDark);
      rect(4, 5, 8, 1, outfit);
      break;
    }
    case 'chemist':
      rect(4, 4, 8, 1, l.trim); // a headband
      dot(12, 5, l.trim);
      dot(13, 6, l.trim);
      break;
    case 'machinist': {
      const cap = shade(l.trim, 0.9);
      rect(4, 2, 8, 2, cap);
      rect(3, 4, 6, 1, shade(cap, 0.7)); // the brim, worn to one side
      break;
    }
    default:
      break;
  }
  return finish();
}

type Painter = {
  rect: (x: number, y: number, w: number, h: number, c: Argb) => void;
  dot: (x: number, y: number, c: Argb) => void;
  /** The sleeve's colour. */
  arm: Argb;
  skin: Argb;
  skinDark: Argb;
};

/** A pixel of light: x, y, colour. */
type Glint = [number, number, Argb];

const WOOD = 0xff8b5a2b;
const IRON = 0xff7a7f88;
const BLADE = 0xffd8dde6;
const GOLD = 0xffd8b45a;

/** The colours glints come in: the only pixels a pose may leave without an outline. */
export const GLINTS = {
  spark: 0xfff0d070,
  shine: 0xfffffbe8,
  frost: 0xffa8ecff,
  fire: 0xffff9a4a,
  swoosh: 0x88fffbe8,
} as const;
const {spark: SPARK, shine: SHINE, frost: FROST, fire: FIRE, swoosh: SWOOSH} = GLINTS;

/** A four-pointed twinkle: a bright centre and [c] round it. */
const star = (x: number, y: number, c: Argb): Glint[] => [
  [x, y, SHINE],
  [x - 1, y, c],
  [x + 1, y, c],
  [x, y - 1, c],
  [x, y + 1, c],
];

type Work = {dip: boolean; over?: () => void; glints?: Glint[]};

/**
 * A job's working pose [frame], in place of the idle arms and what the hand holds.
 * `over` is drawn after the head (a tool raised in front of the hair or the hat), `dip`
 * lowers the body a pixel (a blow landing), `glints` are unoutlined light.
 */
function workPose(job: UnitJob, frame: number, p: Painter): Work {
  const {rect, dot, arm, skin, skinDark} = p;
  const leftArm = () => {
    rect(3, 13, 1, 4, arm);
    dot(3, 17, skin);
  };
  const rightArm = () => {
    rect(12, 13, 1, 4, arm);
    dot(12, 17, skinDark);
  };
  /** The right arm up beside the head, its hand at (13, y). */
  const rightUp = (y: number) => {
    dot(12, 13, arm);
    rect(13, y + 1, 1, 12 - y, arm);
    dot(13, y, skinDark);
  };
  /** The left arm up beside the head, its hand at (2, y). */
  const leftUp = (y: number) => {
    dot(3, 13, arm);
    rect(2, y + 1, 1, 12 - y, arm);
    dot(2, y, skin);
  };
  switch (job) {
    case 'machinist':
      leftArm();
      if (frame === 0) {
        // The hammer high over the head...
        rightUp(10);
        return {
          dip: false,
          over: () => {
            rect(13, 3, 1, 7, WOOD);
            rect(12, 1, 3, 2, IRON);
          },
        };
      }
      // ...and down on the anvil, with sparks.
      rightArm();
      dot(13, 17, WOOD);
      rect(13, 18, 2, 2, IRON);
      return {
        dip: true,
        glints:
          frame === 1
            ? [
                [12, 21, SPARK],
                [14, 21, SHINE],
                [12, 18, SPARK],
              ]
            : [[14, 17, SPARK]],
      };
    case 'knight':
      leftArm();
      if (frame === 0) {
        // The sword raised high...
        rightUp(10);
        return {
          dip: false,
          over: () => {
            rect(13, 1, 1, 8, BLADE);
            rect(12, 9, 3, 1, GOLD);
          },
        };
      }
      // ...brought down, the point at the ground, the cut still shining in the air.
      rightArm();
      rect(12, 18, 3, 1, GOLD);
      rect(13, 19, 1, 4, BLADE);
      const cut: Glint[] = [];
      for (let y = 2; y <= 16; y++) cut.push([14, y, SWOOSH]);
      return {dip: true, glints: frame === 1 ? cut : []};
    case 'archer': {
      const string = 0xffe8e0c8;
      rect(1, 11, 1, 9, WOOD);
      dot(2, 10, WOOD);
      dot(2, 20, WOOD);
      if (frame === 1) {
        // Drawn: the bow arm out, the string pulled to the right hand at the chest, the
        // arrow on the string.
        rect(2, 13, 2, 1, arm);
        dot(2, 14, skin);
        rect(2, 11, 1, 2, string);
        dot(3, 14, string);
        dot(3, 16, string);
        rect(2, 17, 1, 3, string);
        rect(5, 15, 7, 1, arm); // the right arm across the chest
        dot(4, 15, skinDark);
        rect(2, 15, 2, 1, BLADE);
        dot(1, 15, IRON);
        return {dip: false};
      }
      leftArm();
      rect(2, 11, 1, 9, string);
      if (frame === 0) {
        // An arrow from the quiver.
        rightArm();
        rect(13, 12, 1, 5, 0xffd8b07a);
        dot(13, 11, BLADE);
        dot(14, 16, 0xffe8e0c8); // the fletching
        return {dip: false};
      }
      // Loosed: the right hand flung back, the string humming.
      dot(12, 13, arm);
      rect(13, 11, 1, 2, arm);
      dot(13, 10, skinDark);
      return {dip: false, glints: [[1, 9, SHINE]]};
    }
    case 'mage':
    case 'whiteMage': {
      const white = job === 'whiteMage';
      const glow = white ? FROST : FIRE;
      // Both arms up, the staff raised, and the spell glittering round the body.
      leftUp(9);
      rightUp(11);
      const a: Glint[] = [...star(1, 8, glow), ...star(14, 17, glow), [11, 1, glow]];
      const b: Glint[] = [...star(1, 15, glow), ...star(14, 13, glow), [14, 1, glow], [12, 0, SHINE]];
      return {
        dip: false,
        over: () => {
          if (white) {
            rect(13, 4, 1, 7, GOLD);
            rect(12, 3, 3, 1, 0xff7ad0f0);
          } else {
            rect(13, 4, 1, 7, 0xff7a5230);
            rect(12, 2, 3, 2, 0xffe05a3a);
          }
          dot(13, 11, skinDark);
        },
        glints: frame === 0 ? a : b,
      };
    }
    case 'chemist':
      leftArm();
      // The potion shaken: up by the shoulder, then down at the hip, bubbles rising.
      if (frame === 0) {
        dot(12, 13, arm);
        rect(12, 14, 1, 1, skinDark);
        rect(13, 13, 2, 2, 0xff6ad0e0);
        dot(13, 12, 0xfff0ead8);
        return {dip: false, glints: [[14, 10, FROST], [13, 8, SHINE]]};
      }
      rightArm();
      rect(13, 17, 2, 2, 0xff6ad0e0);
      dot(13, 16, 0xfff0ead8);
      return {dip: true, glints: [[14, 14, FROST]]};
    default:
      // The squire's dagger: drawn back high, then stabbed down.
      leftArm();
      if (frame === 0) {
        rightUp(10);
        return {
          dip: false,
          over: () => {
            rect(13, 4, 1, 5, BLADE);
            rect(12, 9, 3, 1, WOOD);
          },
        };
      }
      rightArm();
      rect(12, 18, 3, 1, WOOD);
      rect(13, 19, 1, 3, BLADE);
      return {dip: true, glints: frame === 1 ? [[14, 13, SHINE], [14, 16, SHINE]] : []};
  }
}

/**
 * The body a pixel lower, knees bent: rows 0-17 move down one and row 18 is dropped, so
 * the feet stay on the ground.
 */
function dipped(g: Grid): Grid {
  const empty = Array<Argb | null>(g[0].length).fill(null);
  return [empty, ...g.slice(0, 18), ...g.slice(19)];
}

/** The dark line around every sprite: any empty pixel touching a coloured one. */
function outlined(g: Grid): Grid {
  const line = 0xff1a1310;
  const h = g.length;
  const w = g[0].length;
  const out = g.map(r => [...r]);
  const on = (i: number, j: number) => i >= 0 && i < w && j >= 0 && j < h && g[j][i] != null;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (g[y][x] != null) continue;
      if (on(x - 1, y) || on(x + 1, y) || on(x, y - 1) || on(x, y + 1)) out[y][x] = line;
    }
  }
  return out;
}

/** One horizontal run of same-coloured pixels: what a sprite draws as one rect. */
export type Run = {x: number; y: number; w: number; color: Argb};

const runCache = new Map<string, Run[]>();

/** A grid's same-coloured horizontal runs, only over the pixels [keep] allows. */
function toRuns(g: Grid, keep: (x: number, y: number) => boolean = () => true): Run[] {
  const runs: Run[] = [];
  for (let y = 0; y < ROWS; y++) {
    let x = 0;
    while (x < COLS) {
      const c = g[y][x];
      if (c == null || !keep(x, y)) {
        x++;
        continue;
      }
      let end = x + 1;
      while (end < COLS && g[y][end] === c && keep(end, y)) end++;
      runs.push({x, y, w: end - x, color: c});
      x = end;
    }
  }
  return runs;
}

/**
 * The sprite as runs, cached per look and pose: thirty sprites re-render on every
 * selection, and merging each row's same-coloured neighbours draws about a third as many
 * rects.
 */
export function spriteRuns(l: UnitLook, pose: Pose = 'idle'): Run[] {
  const key = `${lookKey(l)}|${pose}`;
  const hit = runCache.get(key);
  if (hit) return hit;
  const runs = toRuns(drawPixels(l, pose));
  if (runCache.size > 500) runCache.clear();
  runCache.set(key, runs);
  return runs;
}

/**
 * A look's work loop, split for drawing: `base` is every pixel all its poses share, drawn
 * once; each layer holds only what its pose adds, and is shown while the loop is on it.
 * A frame is exactly `base` plus its layer.
 */
export type WorkFrames = {base: Run[]; layers: {pose: Pose; runs: Run[]}[]; cycle: Pose[]};

const workCache = new Map<string, WorkFrames>();

export function workFrames(l: UnitLook): WorkFrames {
  const key = lookKey(l);
  const hit = workCache.get(key);
  if (hit) return hit;
  const cycle = WORK_CYCLE[l.job];
  const poses = [...new Set(cycle)];
  const grids = poses.map(p => drawPixels(l, p));
  const shared = (x: number, y: number) => grids.every(g => g[y][x] === grids[0][y][x]);
  const out: WorkFrames = {
    base: toRuns(grids[0], shared),
    layers: poses.map((pose, i) => ({pose, runs: toRuns(grids[i], (x, y) => !shared(x, y))})),
    cycle,
  };
  if (workCache.size > 200) workCache.clear();
  workCache.set(key, out);
  return out;
}

/** '#rrggbb' and an opacity, for SVG. */
export function svgColor(c: Argb): {fill: string; opacity: number} {
  return {fill: '#' + (c & 0xffffff).toString(16).padStart(6, '0'), opacity: ((c >>> 24) & 0xff) / 255};
}
