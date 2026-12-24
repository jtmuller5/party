import React, {memo} from 'react';
import {View} from 'react-native';
import Svg, {Circle, Ellipse, G, Line, Path, Polygon, Rect} from 'react-native-svg';

import {useTheme} from '../theme';
import {isDark, Look, Piece, shade} from './look';

const pts = (...p: [number, number][]) => p.map(([x, y]) => `${x},${y}`).join(' ');

/** How high each shape is, as a part of its radius. */
const TALL: Record<string, number> = {cube: 1.05, drum: 1.1, ball: 1.25, cone: 1.6, pyramid: 1.5, gem: 1.6, ring: 0.5};
/** Where a head sits on each body: on a flat top, and well down a point, like a robe. */
const NECK: Record<string, number> = {cube: 1, drum: 1, ball: 0.9, cone: 0.62, pyramid: 0.62, gem: 0.78};

/** One shape standing with the middle of its foot at (0, y). Light comes from the left. */
function Solid({x = 0, ...p}: Piece & {r: number; x?: number; y: number}) {
  return x ? (
    <G x={x}>
      <Shape {...p} />
    </G>
  ) : (
    <Shape {...p} />
  );
}

function Shape({shape, color, r, y}: Piece & {r: number; y: number}) {
  const h = (TALL[shape] ?? 1) * r;
  const top = shade(color, 1.28);
  const left = color;
  const right = shade(color, 0.68);
  const q = r / 2;
  switch (shape) {
    case 'cube':
      return (
        <G>
          <Polygon points={pts([-r, y - h], [0, y - h + q], [0, y + q], [-r, y])} fill={left} />
          <Polygon points={pts([r, y - h], [0, y - h + q], [0, y + q], [r, y])} fill={right} />
          <Polygon points={pts([-r, y - h], [0, y - h - q], [r, y - h], [0, y - h + q])} fill={top} />
        </G>
      );
    case 'drum': {
      const w = r * 0.86;
      const e = w / 2;
      return (
        <G>
          <Path d={`M${-w} ${y - h} V${y} A${w} ${e} 0 0 0 0 ${y + e} V${y - h} Z`} fill={left} />
          <Path d={`M${w} ${y - h} V${y} A${w} ${e} 0 0 1 0 ${y + e} V${y - h} Z`} fill={right} />
          <Ellipse cx={0} cy={y - h} rx={w} ry={e} fill={top} />
        </G>
      );
    }
    case 'cone': {
      const w = r * 0.8;
      const e = w / 2;
      return (
        <G>
          <Path d={`M0 ${y - h} L${-w} ${y} A${w} ${e} 0 0 0 0 ${y + e} Z`} fill={left} />
          <Path d={`M0 ${y - h} L${w} ${y} A${w} ${e} 0 0 1 0 ${y + e} Z`} fill={right} />
        </G>
      );
    }
    case 'pyramid':
      return (
        <G>
          <Polygon points={pts([0, y - h], [-r, y], [0, y + q])} fill={left} />
          <Polygon points={pts([0, y - h], [r, y], [0, y + q])} fill={right} />
        </G>
      );
    case 'gem': {
      const w = r * 0.8;
      const mid = y - h / 2;
      const e = w / 2;
      return (
        <G>
          <Polygon points={pts([0, y - h], [-w, mid], [0, mid + e])} fill={top} />
          <Polygon points={pts([0, y - h], [w, mid], [0, mid + e])} fill={left} />
          <Polygon points={pts([0, y + e / 2], [-w, mid], [0, mid + e])} fill={shade(color, 0.82)} />
          <Polygon points={pts([0, y + e / 2], [w, mid], [0, mid + e])} fill={right} />
        </G>
      );
    }
    case 'ring': {
      const w = r * 0.78;
      return (
        <G>
          <Ellipse cx={0} cy={y - h * 0.3} rx={w} ry={w / 2} fill="none" stroke={right} strokeWidth={r * 0.34} />
          <Ellipse cx={0} cy={y - h * 0.62} rx={w} ry={w / 2} fill="none" stroke={top} strokeWidth={r * 0.2} />
        </G>
      );
    }
    default: {
      const c = r * 0.7;
      return (
        <G>
          <Circle cx={0} cy={y - c * 0.85} r={c} fill={right} />
          <Circle cx={-c * 0.1} cy={y - c * 0.95} r={c * 0.86} fill={left} />
          <Circle cx={-c * 0.34} cy={y - c * 1.25} r={c * 0.3} fill={top} />
        </G>
      );
    }
  }
}

/** One arm, at the height of the shoulders. [side] is -1 on the left and 1 on the right. */
function Arm({shape, color, side, x, y}: Piece & {side: number; x: number; y: number}) {
  if (shape === 'none') return null;
  const at = side * x;
  if (shape === 'limb') {
    const dark = side < 0 ? color : shade(color, 0.72);
    return (
      <G>
        <Line x1={at * 0.86} y1={y - 4} x2={at * 1.1} y2={y + 17} stroke={dark} strokeWidth={10} strokeLinecap="round" />
        <Circle cx={at * 1.12} cy={y + 20} r={7.5} fill={shade(color, 1.28)} />
      </G>
    );
  }
  if (shape === 'wing') {
    return (
      <G>
        <Polygon points={pts([at * 0.7, y + 10], [at * 1.55, y - 22], [at * 1.3, y + 8])} fill={side < 0 ? shade(color, 1.28) : color} />
        <Polygon points={pts([at * 0.7, y + 10], [at * 1.3, y + 8], [at * 1.12, y + 22])} fill={side < 0 ? color : shade(color, 0.68)} />
      </G>
    );
  }
  return <Solid shape={shape} color={color} r={12} x={at * 1.18} y={y + 16} />;
}

/** The face, around (0, y) on a head of radius [r]. */
function Face({face, r, y, on}: {face: string; r: number; y: number; on: string}) {
  const ink = isDark(on) ? '#f6f1e4' : '#1d1a24';
  const e = r * 0.34;
  const w = r * 0.1;
  const eyes = (size = 0.13) => [-e, e].map(x => <Circle key={x} cx={x} cy={y} r={r * size} fill={ink} />);
  const line = (d: string) => <Path d={d} stroke={ink} strokeWidth={w} strokeLinecap="round" fill="none" />;
  const m = y + r * 0.34;
  switch (face) {
    case 'none':
      return null;
    case 'happy':
      return (
        <G>
          {eyes()}
          {line(`M${-r * 0.24} ${m - r * 0.05} Q0 ${m + r * 0.24} ${r * 0.24} ${m - r * 0.05}`)}
        </G>
      );
    case 'angry':
      return (
        <G>
          {eyes(0.12)}
          {line(`M${-e * 1.6} ${y - r * 0.32} L${-e * 0.5} ${y - r * 0.15}`)}
          {line(`M${e * 1.6} ${y - r * 0.32} L${e * 0.5} ${y - r * 0.15}`)}
          {line(`M${-r * 0.18} ${m + r * 0.05} L${r * 0.18} ${m + r * 0.05}`)}
        </G>
      );
    case 'sleepy':
      return (
        <G>
          {[-e, e].map(x => (
            <Path key={x} d={`M${x - r * 0.15} ${y} Q${x} ${y + r * 0.15} ${x + r * 0.15} ${y}`} stroke={ink} strokeWidth={w} strokeLinecap="round" fill="none" />
          ))}
          {line(`M${-r * 0.08} ${m} L${r * 0.08} ${m}`)}
        </G>
      );
    case 'wow':
      return (
        <G>
          {eyes(0.16)}
          <Ellipse cx={0} cy={m + r * 0.04} rx={r * 0.1} ry={r * 0.14} fill={ink} />
        </G>
      );
    case 'cyclops':
      return (
        <G>
          <Circle cx={0} cy={y} r={r * 0.32} fill="#f6f1e4" stroke="#1d1a24" strokeWidth={r * 0.05} />
          <Circle cx={0} cy={y} r={r * 0.15} fill="#1d1a24" />
        </G>
      );
    case 'visor':
      return (
        <G>
          <Rect x={-r * 0.56} y={y - r * 0.17} width={r * 1.12} height={r * 0.34} rx={r * 0.17} fill="#1d1a24" />
          <Rect x={-r * 0.38} y={y - r * 0.06} width={r * 0.34} height={r * 0.12} rx={r * 0.06} fill="#7fe3f0" />
        </G>
      );
    default:
      return (
        <G>
          {eyes()}
          {line(`M${-r * 0.13} ${m} L${r * 0.13} ${m}`)}
        </G>
      );
  }
}

/** How far above its foot a head's face is, as a part of its radius. */
const FACE_AT: Record<string, number> = {ball: 0.62, cube: 0.12, drum: 0.2, gem: 0.62, cone: 0.24};

function Head({look, r, y}: {look: Look; r: number; y: number}) {
  return (
    <G>
      <Solid {...look.head} r={r} y={y} />
      <Face face={look.face} r={r} y={y - (FACE_AT[look.head.shape] ?? 0.5) * r} on={look.head.color} />
    </G>
  );
}

const BODY = 32;
const HEAD = 29;
const same = (a: {look: Look; width?: number; height?: number; size?: number}, b: typeof a) =>
  a.width === b.width && a.height === b.height && a.size === b.size && JSON.stringify(a.look) === JSON.stringify(b.look);

/** The whole figure, standing on the lower edge of [width] by [height]. Every figure is
 * drawn at one scale, so a tall one is taller. */
export const Figure = memo(function Figure({look, width, height}: {look: Look; width: number; height: number}) {
  const tall = (TALL[look.body.shape] ?? 1) * BODY;
  const neck = -tall * (NECK[look.body.shape] ?? 1);
  const shoulder = neck * 0.72;
  // A pointed body is narrow at the shoulders.
  const reach = ['cone', 'pyramid'].includes(look.body.shape) ? 25 : 34;
  return (
    <Svg width={width} height={height} viewBox="-54 -84 108 102" preserveAspectRatio="xMidYMax meet">
      {look.arms.shape === 'wing' && [-1, 1].map(side => <Arm key={side} {...look.arms} side={side} x={reach} y={shoulder} />)}
      <Solid {...look.body} r={BODY} y={0} />
      {look.arms.shape !== 'wing' && [-1, 1].map(side => <Arm key={side} {...look.arms} side={side} x={reach} y={shoulder} />)}
      <Head look={look} r={HEAD * 0.86} y={neck + 3} />
    </Svg>
  );
}, same);

/** Its head and face alone, on a tile: who it is in lists and in the forum. */
export const Portrait = memo(function Portrait({look, size}: {look: Look; size: number}) {
  const t = useTheme();
  const tall = (TALL[look.head.shape] ?? 1) * HEAD;
  const below = look.head.shape === 'ball' ? 0 : HEAD / 2;
  const side = Math.max(2 * HEAD, tall + HEAD / 2 + below) + 8;
  const middle = (-tall - (['cube', 'drum'].includes(look.head.shape) ? HEAD / 2 : 0) + below) / 2;
  return (
    <View style={{width: size, height: size, borderRadius: size * 0.24, overflow: 'hidden', backgroundColor: t.surfaceHigh}}>
      <Svg width={size} height={size} viewBox={`${-side / 2} ${middle - side / 2} ${side} ${side}`}>
        <Head look={look} r={HEAD} y={0} />
      </Svg>
    </View>
  );
}, same);

/** One shape alone, for the pickers. */
export function ShapeIcon({part, piece, face, size}: {part: 'body' | 'arms' | 'head' | 'face'; piece: Piece; /** Of a face: which. */ face?: string; size: number}) {
  return (
    <Svg width={size} height={size} viewBox={part === 'arms' ? '-46 -34 92 72' : '-36 -58 72 80'}>
      {part === 'arms' ? (
        piece.shape === 'none' ? <Line x1={-14} y1={0} x2={14} y2={0} stroke={piece.color} strokeWidth={5} /> : [-1, 1].map(s => <Arm key={s} {...piece} side={s} x={26} y={-6} />)
      ) : part === 'face' ? (
        <Head look={{body: piece, arms: piece, head: piece, face: face ?? 'none'}} r={32} y={0} />
      ) : (
        <Solid {...piece} r={32} y={0} />
      )}
    </Svg>
  );
}
