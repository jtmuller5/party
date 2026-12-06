/**
 * The sprites are Gus's, pixel for pixel. sprites-dart.json was written by running Gus's
 * own unit_sprite.dart under the Dart VM (sprites-dart.main.dart.txt, 2026-12-02), so a
 * change here that alters a character fails until it is meant.
 */
import ref from './fixtures/sprites-dart.json';
import {DartRandom, stableHash} from '../src/units/random';
import {drawnLook, lookOf, toEdit, withEdit} from '../src/units/look';
import {drawPixels, spriteRuns, COLS, ROWS} from '../src/units/pixels';

const hex8 = (c: number | null) => (c == null ? '' : c.toString(16).padStart(8, '0'));

test("Dart's Random, bit for bit", () => {
  for (const [seed, want] of Object.entries(ref.random)) {
    const r = new DartRandom(Number(seed));
    const got = [r.nextInt(3), r.nextInt(5), r.nextInt(8), r.nextInt(4), r.nextInt(4), r.nextInt(16), r.nextDouble(), r.nextInt(1000000)];
    expect(got).toEqual(want);
  }
});

test('FNV-1a stays in 31 bits', () => {
  expect(stableHash('')).toBe(0x811c9dc5);
  expect(stableHash('gus')).toBeLessThan(2 ** 31);
});

test.each(ref.cases.map(c => [c.id, c] as const))('%s draws as it did in Gus', (_id, c) => {
  const look = lookOf({id: c.id, kind: c.kind, color: c.color, look: c.edit as any});
  expect(toEdit(look)).toEqual(c.look);
  const grid = drawPixels(look).map(row => row.map(hex8).join(','));
  expect(grid).toEqual(c.grid);
});

test('a bad edit is ignored, a good one wins', () => {
  const drawn = drawnLook('p1', 'app', '#22c55e');
  expect(withEdit(drawn, {job: 'dragoon', hair: 'red', cape: 'yes' as any})).toEqual(drawn);
  expect(withEdit(drawn, {job: 'knight'}).job).toBe('knight');
});

test('runs cover exactly the coloured pixels', () => {
  for (const c of ref.cases) {
    const look = lookOf({id: c.id, kind: c.kind, color: c.color, look: c.edit as any});
    const g = drawPixels(look);
    const filled = g.flat().filter(x => x != null).length;
    const runs = spriteRuns(look);
    expect(runs.reduce((n, r) => n + r.w, 0)).toBe(filled);
    expect(runs.length).toBeLessThan(filled);
    for (const r of runs) {
      expect(r.x + r.w).toBeLessThanOrEqual(COLS);
      expect(r.y).toBeLessThan(ROWS);
      for (let i = r.x; i < r.x + r.w; i++) expect(g[r.y][i]).toBe(r.color);
    }
  }
});
