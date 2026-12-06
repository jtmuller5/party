/**
 * Dart's `Random(seed)` from the Dart VM, bit for bit, so a project draws the same
 * character here as it did in Gus (Flutter). Multiply-with-carry on a 64-bit state,
 * seeded through Thomas Wang's 64-bit mix and cranked four times. BigInt because the state is 64 bits wide;
 * a sprite takes a handful of draws, so speed does not matter.
 */
const MASK32 = 0xffffffffn;
const MASK64 = 0xffffffffffffffffn;
const A = 0xffffda61n;
const POW2_32 = 0x100000000;

function mix64(seed: bigint): bigint {
  let n = seed & MASK64;
  n = (~n + (n << 21n)) & MASK64;
  n = n ^ (n >> 24n);
  n = (n * 265n) & MASK64;
  n = n ^ (n >> 14n);
  n = (n * 21n) & MASK64;
  n = n ^ (n >> 28n);
  n = (n + (n << 31n)) & MASK64;
  return n;
}

export class DartRandom {
  private lo: bigint;
  private hi: bigint;

  constructor(seed: number) {
    let hash = mix64(BigInt(seed));
    if (hash === 0n) hash = 0x5a17n;
    this.lo = hash & MASK32;
    this.hi = hash >> 32n;
    // Dart cranks it four times to spread the seed's bits further.
    for (let i = 0; i < 4; i++) this.next();
  }

  private next(): number {
    const state = (A * this.lo + this.hi) & MASK64;
    this.lo = state & MASK32;
    this.hi = state >> 32n;
    return Number(this.lo);
  }

  /** A number in [0, max), as Dart's `nextInt`. */
  nextInt(max: number): number {
    if (max <= 0 || max > POW2_32) throw new RangeError(`max ${max}`);
    if ((max & -max) === max && max < POW2_32) {
      // Powers of two take the low bits.
      return this.next() & (max - 1);
    }
    let rnd32: number;
    let result: number;
    do {
      rnd32 = this.next();
      result = rnd32 % max;
    } while (rnd32 - result + max > POW2_32);
    return result;
  }

  /** A number in [0, 1), as Dart's `nextDouble`: 26 bits then 27. */
  nextDouble(): number {
    const hi26 = this.next() & ((1 << 26) - 1);
    const lo27 = this.next() & ((1 << 27) - 1);
    return (hi26 * 134217728 + lo27) / 9007199254740992;
  }
}

/** FNV-1a over UTF-16 code units, kept to 31 bits (Gus's `_stableHash`). */
export function stableHash(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = h >>> 0;
    // (h * 0x01000193) & 0x7fffffff without losing bits past 2^53.
    h = Number((BigInt(h) * 0x01000193n) & 0x7fffffffn);
  }
  return h;
}
