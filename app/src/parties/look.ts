/**
 * HOW ONE OF YOUR AGENTS LOOKS: a body, arms and a head, each a shape in a colour, and a
 * face. One you have not dressed gets a look drawn from its id, the same on every phone.
 */
import {DartRandom, stableHash} from '../units/random';

export type Piece = {shape: string; color: string};
export type Part = 'body' | 'arms' | 'head';
export type Look = Record<Part, Piece> & {face: string};

type Option = {value: string; label: string};
const o = (value: string, label: string): Option => ({value, label});
export const PARTS: Record<Part, Option[]> = {
  body: [o('cube', 'Cube'), o('drum', 'Drum'), o('cone', 'Cone'), o('pyramid', 'Pyramid'), o('ball', 'Ball'), o('gem', 'Gem')],
  arms: [o('limb', 'Limbs'), o('ball', 'Floating hands'), o('cube', 'Blocks'), o('gem', 'Crystals'), o('ring', 'Rings'), o('wing', 'Wings'), o('none', 'No arms')],
  head: [o('ball', 'Ball'), o('cube', 'Cube'), o('drum', 'Drum'), o('gem', 'Gem'), o('cone', 'Cone')],
};
export const FACES: Option[] = [o('dots', 'Calm'), o('happy', 'Happy'), o('angry', 'Fierce'), o('sleepy', 'Sleepy'), o('wow', 'Surprised'), o('cyclops', 'One eye'), o('visor', 'Visor'), o('none', 'No face')];

export const COLORS: {color: string; label: string}[] = [
  {color: '#1fa39b', label: 'Teal'},
  {color: '#3b6fc4', label: 'Blue'},
  {color: '#8a5bb8', label: 'Purple'},
  {color: '#d0508a', label: 'Pink'},
  {color: '#c4452f', label: 'Red'},
  {color: '#e08a2c', label: 'Orange'},
  {color: '#e3bf45', label: 'Gold'},
  {color: '#4c9a52', label: 'Green'},
  {color: '#f0ead8', label: 'Ivory'},
  {color: '#8b5a2b', label: 'Brown'},
  {color: '#7d8794', label: 'Steel'},
  {color: '#3c414d', label: 'Slate'},
];

export function drawnLook(seed: string): Look {
  const r = new DartRandom(stableHash(seed));
  const pick = <T,>(from: readonly T[]) => from[r.nextInt(from.length)];
  const main = pick(COLORS).color;
  const second = pick(COLORS.filter(c => c.color !== main)).color;
  // Not the body's colour, or the two run into one.
  const third = pick(COLORS.filter(c => c.color !== main)).color;
  // Drawn ones have arms and a face; to leave them off is yours to choose.
  const some = (from: Option[]) => pick(from.filter(x => x.value !== 'none')).value;
  return {body: {shape: some(PARTS.body), color: main}, arms: {shape: some(PARTS.arms), color: second}, head: {shape: some(PARTS.head), color: pick([second, third])}, face: some(FACES)};
}

/** An agent's look: its own, else one drawn from its id. A shape this app does not know is
 * replaced by the drawn one. */
export function lookFrom(id: string, own: Look | null | undefined): Look {
  const drawn = drawnLook(id);
  if (!own) return drawn;
  const part = (p: Part) => (PARTS[p].some(x => x.value === own[p]?.shape) ? own[p] : {...own[p], shape: drawn[p].shape});
  return {body: part('body'), arms: part('arms'), head: part('head'), face: FACES.some(x => x.value === own.face) ? own.face : drawn.face};
}

/** Whether something drawn on this colour has to be light to be seen. */
export function isDark(hex: string): boolean {
  const n = parseInt(hex.slice(1), 16);
  return 0.3 * (n >> 16) + 0.59 * ((n >> 8) & 255) + 0.11 * (n & 255) < 95;
}

/** A colour, darker below 1 and lighter above. */
export function shade(hex: string, f: number): string {
  const n = parseInt(hex.slice(1), 16);
  const part = (v: number) => Math.round(f <= 1 ? v * f : v + (255 - v) * (f - 1));
  return `#${[n >> 16, (n >> 8) & 255, n & 255].map(v => part(v).toString(16).padStart(2, '0')).join('')}`;
}
