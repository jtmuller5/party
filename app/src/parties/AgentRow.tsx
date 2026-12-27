import React, {memo, useEffect, useRef, useState} from 'react';
import {AccessibilityInfo, Animated, Easing, Pressable, ScrollView, Text, View} from 'react-native';

import {agentStatus, atWork, AuthorRole, Party, PartyAgent} from '../api/parties';
import {useTheme} from '../theme';
import type {Look} from './look';
import {leadRunsOn, lookOf, RoleFace, runsOn} from './pieces';

const WIDE = 76;
const FACE = 54;
const RING = FACE + 10;

type Face = {id: string; name: string; role: AuthorRole; look?: Look; working: boolean; status: string; chat: string | null; /** One of your own, by its id there. */ own?: string | null; model?: string};

/** The coordinator and the agents, those at work first. Within each half nobody moves. */
export function facesOf(party: Party, agents: PartyAgent[]): Face[] {
  const all: Face[] = [
    {id: 'coordinator', name: 'Coordinator', role: 'coordinator', working: party.coordinator_busy, status: party.coordinator_busy ? 'Working' : 'Waiting', chat: party.coordinator_chat, model: leadRunsOn(party)},
    ...[...agents]
      .sort((a, b) => a.created_at - b.created_at)
      .map(a => ({id: a.id, name: a.name, role: a.role, look: lookOf(a), working: atWork(a), status: agentStatus(a.status), chat: a.chat_id, own: a.roster_id, model: runsOn(a)})),
  ];
  return [...all.filter(f => f.working), ...all.filter(f => !f.working)];
}

/** WHO IS IN THE PARTY, as a row of faces: whoever starts work slides to the left and glows. */
export function AgentRow({party, agents, onOpen, onPage}: {party: Party; agents: PartyAgent[]; onOpen: (face: Face) => void; /** A long press. */ onPage: (f: Face) => void}) {
  const t = useTheme();
  const still = useStill();
  const faces = facesOf(party, agents);
  // Drawn in one order that never changes, so that a move is a slide and not a redraw.
  const drawn = [...faces].sort((a, b) => (a.id < b.id ? -1 : 1));
  return (
    <View style={{borderBottomWidth: 1, borderBottomColor: t.line}}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{paddingHorizontal: 8, paddingVertical: 10}}>
        <View style={{width: faces.length * WIDE}}>
          {/* Holds the row's height, whatever the size of the text. */}
          <View style={{opacity: 0}} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <View style={{height: RING}} />
            <Text numberOfLines={1} style={{fontSize: 12, marginTop: 4}}>
              {' '}
            </Text>
          </View>
          {drawn.map(f => (
            <Avatar key={f.id} face={f} at={faces.indexOf(f)} still={still} onPress={() => onOpen(f)} onLongPress={() => onPage(f)} />
          ))}
        </View>
      </ScrollView>
    </View>
  );
}

// The same face in the same place is not drawn again: there can be thirty, each a drawing.
const Avatar = memo(OneAvatar, (a, b) => a.at === b.at && a.still === b.still && JSON.stringify(a.face) === JSON.stringify(b.face));

function OneAvatar({face: f, at, still, onPress, onLongPress}: {face: Face; at: number; still: boolean; onPress: () => void; onLongPress: () => void}) {
  const t = useTheme();
  const x = useRef(new Animated.Value(at * WIDE)).current;
  useEffect(() => {
    if (still) {
      x.setValue(at * WIDE);
      return;
    }
    const slide = Animated.spring(x, {toValue: at * WIDE, friction: 9, tension: 50, useNativeDriver: true});
    slide.start();
    return () => slide.stop();
  }, [at, still, x]);
  return (
    <Animated.View style={{position: 'absolute', left: 0, top: 0, width: WIDE, transform: [{translateX: x}]}}>
      <Pressable accessibilityRole="button" accessibilityLabel={`${f.name}'s session, ${f.status.toLowerCase()}`} accessibilityHint="Long press for its page" onPress={onPress} onLongPress={onLongPress} style={{alignItems: 'center'}}>
        <View style={{width: RING, height: RING, alignItems: 'center', justifyContent: 'center'}}>
          {f.working && <Glow still={still} />}
          <RoleFace role={f.role} look={f.look} size={FACE} model={f.model} dim={!f.working} />
        </View>
        <Text numberOfLines={1} style={{maxWidth: WIDE - 6, marginTop: 4, fontSize: 12, fontWeight: f.working ? '700' : '400', color: f.working ? t.text : t.muted}}>
          {f.name}
        </Text>
      </Pressable>
    </Animated.View>
  );
}

/** The ring of one at work: a firm line, and a soft one around it that breathes. */
function Glow({still}: {still: boolean}) {
  const t = useTheme();
  const v = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (still) return;
    const step = (toValue: number) => Animated.timing(v, {toValue, duration: 900, easing: Easing.inOut(Easing.quad), useNativeDriver: true});
    const loop = Animated.loop(Animated.sequence([step(0.15), step(1)]));
    loop.start();
    return () => {
      loop.stop();
      v.setValue(1);
    };
  }, [still, v]);
  const ring = (out: number, width: number) => ({position: 'absolute' as const, left: -out, right: -out, top: -out, bottom: -out, borderRadius: RING, borderWidth: width, borderColor: t.accent});
  return (
    <>
      <Animated.View style={{position: 'absolute', left: 0, right: 0, top: 0, bottom: 0, opacity: v}}>
        <View style={{...ring(5, 5), opacity: 0.18}} />
        <View style={{...ring(3, 4), opacity: 0.35}} />
      </Animated.View>
      <View style={ring(0, 2.5)} />
    </>
  );
}

/** Whether the phone asks for less motion. */
function useStill(): boolean {
  const [still, setStill] = useState(false);
  useEffect(() => {
    let live = true;
    AccessibilityInfo.isReduceMotionEnabled()
      .then(on => live && setStill(on))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);
  return still;
}
