import React, {useEffect, useMemo, useRef, useState} from 'react';
import {AccessibilityInfo, Animated, Easing, Pressable, ScrollView, Text, View} from 'react-native';
import Svg, {Polygon} from 'react-native-svg';

import type {AgentRole} from '../api/parties';
import {roleLabel} from '../api/roster';
import {Figure} from './Figure';
import {Look, lookFrom} from './look';
import {ICONS} from './pieces';

/** The floor is stone by lamplight in the light theme and the dark one. */
export const NIGHT = '#16151b';
export const GOLD = '#e8c868';
export const INK = '#f3ead2';

/** Somebody on the floor: one of your agents, or whoever is in a party. */
export type Stander = {
  id: string;
  name: string;
  role: AgentRole | 'coordinator';
  /** 0 for one without levels. */
  level: number;
  working: boolean;
  look?: Look | null;
  /** In a party: how it is doing, in a word, a sign before its name, and whether it stands back. */
  status?: string;
  sign?: string;
  dim?: boolean;
};

export type Spot = {agent: Stander; col: number; row: number; x: number; y: number; lift: number};

/** A block gets higher with its agent's level, up to a point. */
export const liftOf = (level: number) => 6 + Math.min(Math.max(level, 1) - 1, 9) * 4;

/**
 * Where everybody stands on a floor [width] wide: diamonds of [tile] by half that, every
 * other row shifted by half a tile. A rank is three rows deep, so nobody hides the next one.
 */
export function formation(agents: Stander[], width: number): {tile: number; rows: number; spots: Spot[]} {
  const across = Math.max(2, Math.floor(width / 130));
  const tile = width / across;
  const spots: Spot[] = [];
  // The first row leaves room for the tallest figure.
  let row = 4;
  let col = 0;
  for (const agent of agents) {
    const shifted = row % 2 === 1;
    spots.push({agent, col, row, x: (col + (shifted ? 1 : 0.5)) * tile, y: (row * tile) / 4 + tile / 4, lift: liftOf(agent.level)});
    // A shifted row's last diamond is cut by the edge: one fewer stands there.
    if (++col >= (shifted ? across - 1 : across)) {
      col = 0;
      row += 3;
    }
  }
  return {tile, rows: Math.max(8, (spots[spots.length - 1]?.row ?? 0) + 5), spots};
}

const pts = (...p: [number, number][]) => p.map(([x, y]) => `${x},${y}`).join(' ');

/** YOUR AGENTS IN FORMATION, after Final Fantasy Tactics: each on its block of the floor. */
export function Formation({agents, chosen, onChoose}: {agents: Stander[]; chosen: string; onChoose: (id: string) => void}) {
  const [size, setSize] = useState({width: 0, height: 0});
  const {tile, rows, spots} = useMemo(() => formation(agents, size.width || 340), [agents, size.width]);
  const scroll = useRef<ScrollView>(null);
  const at = spots.find(s => s.agent.id === chosen);
  // Whoever is chosen is in view: a new one stands at the back.
  const middle = at && size.height ? Math.max(0, at.y - size.height / 2) : 0;
  useEffect(() => {
    if (chosen) scroll.current?.scrollTo({y: middle, animated: true});
  }, [chosen, middle]);
  // The floor goes on to the bottom of the page.
  const deep = Math.max(rows, Math.ceil((size.height * 4) / tile));
  const height = (rows * tile) / 4;
  return (
    <ScrollView
      ref={scroll}
      style={{flex: 1, backgroundColor: NIGHT}}
      onLayout={ev => {
        const l = ev.nativeEvent.layout;
        setSize({width: l.width, height: l.height});
      }}>
      {size.width > 0 && (
        <View style={{width: size.width, height: Math.max(height, size.height), overflow: 'hidden'}}>
          <Floor tile={tile} rows={deep} width={size.width} spots={spots} chosen={chosen} />
          {spots.map(s => (
            <Unit key={s.agent.id} spot={s} tile={tile} on={s.agent.id === chosen} onPress={() => onChoose(s.agent.id)} />
          ))}
        </View>
      )}
    </ScrollView>
  );
}

const Floor = React.memo(function Floor({tile, rows, width, spots, chosen}: {tile: number; rows: number; width: number; spots: Spot[]; chosen: string}) {
  const height = (rows * tile) / 4 + tile;
  const half = tile / 2;
  const q = tile / 4;
  const taken = new Map(spots.map(s => [`${s.row}:${s.col}`, s]));
  const blocks = [];
  for (let row = -1; row < rows; row++) {
    const shifted = Math.abs(row % 2) === 1;
    for (let col = shifted ? -1 : 0; col * tile < width; col++) {
      const spot = taken.get(`${row}:${col}`);
      const lift = spot?.lift ?? 0;
      const x = (col + (shifted ? 1 : 0.5)) * tile;
      const y = row * q + q - lift;
      // Uneven stone, the same on every visit.
      const g = 46 + (((row + 2) * 31 + (col + 2) * 17) % 5) * 3 + (spot ? 22 : 0);
      const stone = (k: number) => `rgb(${Math.round(g * k)},${Math.round(g * k * 0.97)},${Math.round(g * k * 1.04)})`;
      const on = !!spot && spot.agent.id === chosen;
      blocks.push(
        <React.Fragment key={`${row}:${col}`}>
          {lift > 0 && <Polygon points={pts([x - half, y], [x, y + q], [x, y + q + lift], [x - half, y + lift])} fill={stone(0.72)} />}
          {lift > 0 && <Polygon points={pts([x + half, y], [x, y + q], [x, y + q + lift], [x + half, y + lift])} fill={stone(0.5)} />}
          <Polygon points={pts([x - half, y], [x, y - q], [x + half, y], [x, y + q])} fill={stone(1)} stroke={on ? GOLD : NIGHT} strokeWidth={on ? 3 : 1} />
        </React.Fragment>,
      );
    }
  }
  return (
    <Svg width={width} height={height} style={{position: 'absolute', left: 0, top: 0}}>
      {blocks}
    </Svg>
  );
});

function Unit({spot: s, tile, on, onPress}: {spot: Spot; tile: number; on: boolean; onPress: () => void}) {
  const a = s.agent;
  const width = tile * 0.78;
  const height = (width * 102) / 108;
  const bob = useBob(a.working);
  const Icon = ICONS[a.role];
  const ink = on ? NIGHT : INK;
  // Its feet stand on the middle of the block.
  const foot = s.y - s.lift + tile * 0.14;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={[a.name, a.role === 'coordinator' ? null : roleLabel(a.role), a.level ? `level ${a.level}` : null, a.status?.toLowerCase() ?? (a.working ? 'working' : null)].filter(Boolean).join(', ')}
      accessibilityState={{selected: on}}
      onPress={onPress}
      style={{position: 'absolute', left: s.x - tile / 2, top: foot - height, width: tile, alignItems: 'center'}}>
      <Animated.View style={{opacity: a.dim ? 0.55 : 1, transform: [{translateY: bob}]}}>
        <Figure look={lookFrom(a.id, a.look)} width={width} height={height} />
      </Animated.View>
      <View style={{flexDirection: 'row', alignItems: 'center', maxWidth: tile - 8, marginTop: 4, paddingHorizontal: 7, paddingVertical: 2, borderRadius: 8, backgroundColor: on ? GOLD : 'rgba(12,11,16,0.78)'}}>
        <Icon color={ink} size={13} strokeWidth={2.5} />
        <Text numberOfLines={1} style={{flexShrink: 1, marginLeft: 4, color: ink, fontSize: 12, fontWeight: '700'}}>
          {[a.sign, a.name, a.level || null].filter(Boolean).join(' ')}
        </Text>
      </View>
    </Pressable>
  );
}

/** Up and down while an agent is at work, unless the phone asks for less motion. */
function useBob(working: boolean) {
  const v = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (!working) return;
    let live = true;
    const step = (toValue: number) => Animated.timing(v, {toValue, duration: 520, easing: Easing.inOut(Easing.quad), useNativeDriver: true});
    const loop = Animated.loop(Animated.sequence([step(-6), step(0)]));
    AccessibilityInfo.isReduceMotionEnabled()
      .then(still => {
        if (live && !still) loop.start();
      })
      .catch(() => {});
    return () => {
      live = false;
      loop.stop();
      v.setValue(0);
    };
  }, [working, v]);
  return v;
}
