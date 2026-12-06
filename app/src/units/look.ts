import {DartRandom, stableHash} from './random';

/**
 * A PIXEL CHARACTER FOR A PROJECT, drawn rather than shipped as art (after Final Fantasy
 * Tactics' Units screen). Ported from Gus's `unit_sprite.dart`, output for output.
 *
 * Everything comes from the project: its id seeds the hair, skin and face, its colour
 * dresses the character, and its kind picks the job, which picks the outfit. The same
 * project is the same character on every phone and every launch, and a new project gets
 * one without anyone drawing it. What the user changed in the editor (`look` on the
 * project, see docs/api.md) is laid over it.
 *
 * Colours are ARGB integers (0xAARRGGBB), as Flutter's `Color` holds them.
 */
export type Argb = number;

export const JOBS = ['machinist', 'archer', 'knight', 'chemist', 'mage', 'whiteMage', 'squire'] as const;
export type UnitJob = (typeof JOBS)[number];

export const JOB_LABELS: Record<UnitJob, string> = {
  machinist: 'Machinist',
  archer: 'Archer',
  knight: 'Knight',
  chemist: 'Chemist',
  mage: 'Black Mage',
  whiteMage: 'White Mage',
  squire: 'Squire',
};

export const HAIR_STYLES = ['short', 'long', 'spiky', 'tied'] as const;
export type HairStyle = (typeof HAIR_STYLES)[number];

export type UnitLook = {
  job: UnitJob;
  skin: Argb;
  hair: Argb;
  hairStyle: HairStyle;
  outfit: Argb;
  trim: Argb;
  cape: boolean;
};

/** What the editor saves (`look` in the API): any subset, hex colours. */
export type LookEdit = {
  job?: string;
  skin?: string;
  hair?: string;
  hair_style?: string;
  outfit?: string;
  trim?: string;
  cape?: boolean;
};

// The palettes, which the editor offers too.
export const SKINS: Argb[] = [0xfff6d2b0, 0xffeebf94, 0xffd9a06e, 0xffb47a4c, 0xff8a5634];
export const HAIRS: Argb[] = [
  0xff3a2618, 0xff6b4224, 0xffa8743a, 0xffe0c070, 0xffb2452c, 0xff2a2a33, 0xffdcdcdc, 0xff4d5f9e,
];
export const OUTFITS: Argb[] = [0xff3b6fc4, 0xffb8432f, 0xff3f8f4f, 0xff8a5bb8];
export const TRIMS: Argb[] = [0xffd8b45a, 0xfff0ead8, 0xff8b5a2b, 0xff6c7a89];

/** More outfit colours than the four a character can be drawn with (the editor's). */
export const EDITOR_OUTFITS: Argb[] = [
  0xff3b6fc4, 0xffb8432f, 0xff3f8f4f, 0xff8a5bb8, 0xffe0a030, 0xff2f9e9e, 0xffd0508a, 0xff4a4f5c, 0xfff0ead8,
];

/**
 * The job a project's kind makes it. Folders of files are the casters, split three ways
 * by a roll of the project's id, so a screen that is mostly files is not one costume.
 */
export function jobForKind(kind: string, roll: number): UnitJob {
  switch (kind) {
    case 'app':
      return 'machinist';
    case 'site':
      return 'archer';
    case 'service':
      return 'knight';
    case 'files':
      return (['mage', 'whiteMage', 'chemist'] as const)[roll % 3];
    default:
      return 'squire';
  }
}

/** '#rrggbb' to an opaque colour, or null when it is not one. */
export function parseHex(hex: string): Argb | null {
  const h = hex.replace('#', '');
  if (h.length !== 6 || !/^[0-9a-fA-F]{6}$/.test(h)) return null;
  return (0xff000000 | parseInt(h, 16)) >>> 0;
}

export function hexOf(c: Argb): string {
  return '#' + (c & 0xffffff).toString(16).padStart(6, '0');
}

/** The character as drawn from the project alone. */
export function drawnLook(id: string, kind: string, color: string): UnitLook {
  const r = new DartRandom(stableHash(id));
  const job = jobForKind(kind, r.nextInt(3));
  const outfit = parseHex(color ?? '') ?? OUTFITS[r.nextInt(OUTFITS.length)];
  const skin = SKINS[r.nextInt(SKINS.length)];
  const hair = HAIRS[r.nextInt(HAIRS.length)];
  const hairStyle = HAIR_STYLES[r.nextInt(HAIR_STYLES.length)];
  const trim = TRIMS[r.nextInt(TRIMS.length)];
  const cape = job !== 'mage' && r.nextInt(3) === 0;
  return {job, skin, hair, hairStyle, outfit, trim, cape};
}

/**
 * This look with an editor's changes over it. Unknown or bad values are ignored, so an
 * old phone reading a newer edit still draws a character.
 */
export function withEdit(l: UnitLook, e: LookEdit | null | undefined): UnitLook {
  if (!e) return l;
  const colour = (v: unknown) => (typeof v === 'string' ? parseHex(v) : null);
  return {
    job: (JOBS as readonly string[]).includes(e.job as string) ? (e.job as UnitJob) : l.job,
    skin: colour(e.skin) ?? l.skin,
    hair: colour(e.hair) ?? l.hair,
    hairStyle: (HAIR_STYLES as readonly string[]).includes(e.hair_style as string)
      ? (e.hair_style as HairStyle)
      : l.hairStyle,
    outfit: colour(e.outfit) ?? l.outfit,
    trim: colour(e.trim) ?? l.trim,
    cape: typeof e.cape === 'boolean' ? e.cape : l.cape,
  };
}

/** Every field, for saving a look the editor made. */
export function toEdit(l: UnitLook): Required<LookEdit> {
  return {
    job: l.job,
    skin: hexOf(l.skin),
    hair: hexOf(l.hair),
    hair_style: l.hairStyle,
    outfit: hexOf(l.outfit),
    trim: hexOf(l.trim),
    cape: l.cape,
  };
}

/** A project's character: drawn from its id, kind and colour, then its edit over it. */
export function lookOf(p: {id: string; kind: string; color: string; look?: LookEdit | null}): UnitLook {
  const drawn = drawnLook(p.id, p.kind, p.color);
  return p.look && Object.keys(p.look).length ? withEdit(drawn, p.look) : drawn;
}

/** A key that is the same for the same look, for caching its pixels. */
export function lookKey(l: UnitLook): string {
  return `${l.job}|${l.skin}|${l.hair}|${l.hairStyle}|${l.outfit}|${l.trim}|${l.cape ? 1 : 0}`;
}
