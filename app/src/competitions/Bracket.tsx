import React, {useState} from 'react';
import {Linking, Pressable, Text, View} from 'react-native';
import {ChevronRight, Crown, Play} from 'lucide-react-native';

import {errorText, useConnection} from '../api/client';
import {BracketGame, BracketMatch, BracketTree, bracketApi} from '../api/competitions';
import {Sheet, SheetRow} from '../components/Sheet';
import {toast} from '../components/Toast';
import {useTheme} from '../theme';
import {Section} from './parts';

/**
 * A BRACKET COMPETITION'S TREE (skills/compete/bracket.py): one section per level, first round
 * first, a compact card per match (each side's label and model, the games won, the winner in
 * bold). A phone is too narrow for a drawn tree, so the levels stack. Tap a match for its games;
 * tap a game to watch its replay in the browser (the game's own viewer, served sandboxed by
 * Party's preview route, POST …/bracket/replay).
 */
export function BracketView({projectId, slug, tree}: {projectId: string; slug: string; tree: BracketTree}) {
  const t = useTheme();
  const [open, setOpen] = useState<BracketMatch | null>(null);
  const [shown, setShown] = useState<BracketMatch | null>(null);
  const levels = tree.tree ?? [];
  if (!levels.length) {
    return (
      <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4, paddingBottom: 8}}>
        {tree.phase === 'qualifying' ? 'Seeding the bracket: every bot plays the baselines.' : 'The bracket is drawn once every bot is built and seeded.'}
      </Text>
    );
  }
  const model = (label: string | null) => (label ? tree.competitors[label]?.model ?? '' : '');
  return (
    <View style={{paddingHorizontal: 4}}>
      {levels.map(lvl => (
        <View key={lvl.level}>
          <Section text={lvl.name} />
          {lvl.matches.map(m => (
            <MatchCard
              key={m.id}
              m={m}
              model={model}
              seedOf={label => (label ? tree.competitors[label]?.seed : undefined)}
              dq={label => !!(label && tree.competitors[label]?.dq)}
              onPress={
                m.games.length
                  ? () => {
                      setOpen(m);
                      setShown(m);
                    }
                  : undefined
              }
            />
          ))}
        </View>
      ))}
      <Sheet open={!!open} onClose={() => setOpen(null)} title={shown ? matchTitle(shown) : ''}>
        {shown && <MatchGames projectId={projectId} slug={slug} m={shown} />}
      </Sheet>
    </View>
  );
}

function matchTitle(m: BracketMatch): string {
  const a = m.a ?? 'bye';
  const b = m.b ?? 'bye';
  return `${a} ${m.wins[a] ?? 0}–${m.wins[b] ?? 0} ${b}`;
}

function MatchCard({
  m,
  model,
  seedOf,
  dq,
  onPress,
}: {
  m: BracketMatch;
  model: (label: string | null) => string;
  seedOf: (label: string | null) => number | undefined;
  dq: (label: string | null) => boolean;
  onPress?: () => void;
}) {
  const t = useTheme();
  const live = !m.done && m.games.length > 0;
  const side = (label: string | null) => {
    const won = m.done && m.winner === label && !!label;
    const lost = m.done && !!label && m.winner !== label;
    const seed = seedOf(label);
    return (
      <View style={{flexDirection: 'row', alignItems: 'center', minHeight: 26}}>
        <Text numberOfLines={1} style={{width: 22, flexShrink: 0, color: t.faint, fontSize: 11}}>
          {seed ? String(seed) : ''}
        </Text>
        <Text
          numberOfLines={1}
          style={{flexShrink: 0, maxWidth: '40%', color: lost ? t.faint : t.text, fontWeight: won ? '800' : '600', fontSize: 15}}>
          {label ?? (m.done ? 'bye' : '–')}
        </Text>
        <Text numberOfLines={1} style={{flex: 1, minWidth: 0, color: t.faint, fontSize: 12, marginLeft: 8}}>
          {[model(label), dq(label) ? 'DQ' : null].filter(Boolean).join(' · ')}
        </Text>
        {won && <Crown color={t.accent} size={14} style={{marginLeft: 4}} />}
        <Text numberOfLines={1} style={{flexShrink: 0, width: 24, textAlign: 'right', color: won ? t.text : t.muted, fontWeight: '800', fontSize: 15}}>
          {label && (m.games.length || m.done) && !m.bye ? String(m.wins[label] ?? 0) : ''}
        </Text>
      </View>
    );
  };
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${matchTitle(m)}${m.done ? `, ${m.winner} won` : live ? ', in play' : ''}`}
      disabled={!onPress}
      onPress={onPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        backgroundColor: t.surface,
        borderRadius: 12,
        paddingVertical: 6,
        paddingLeft: 10,
        paddingRight: 6,
        marginBottom: 8,
        opacity: pressed ? 0.7 : 1,
        borderWidth: live ? 1 : 0,
        borderColor: t.accent,
      })}>
      <View style={{flex: 1, minWidth: 0}}>
        {side(m.a)}
        {side(m.b)}
        {(m.bye || m.walkover || (m.how && m.how !== 'games') || live) && (
          <Text numberOfLines={1} style={{color: t.faint, fontSize: 11, marginLeft: 22}}>
            {live ? `in play · game ${m.games.length + 1}` : m.bye ? 'bye' : m.how}
          </Text>
        )}
      </View>
      {onPress ? <ChevronRight color={t.faint} size={18} style={{marginLeft: 4}} /> : <View style={{width: 22}} />}
    </Pressable>
  );
}

export function gameLine(g: BracketGame): string {
  return [g.winner ? `${g.winner} won` : 'Draw', g.reason, g.ticks ? `${g.ticks} ticks` : null].filter(Boolean).join(' · ');
}

function gameDetail(g: BracketGame): string {
  const s = (label: string) => {
    const x = g.stats?.[label];
    if (!x) return null;
    return `${label} ${x.hits ?? 0}/${x.shots ?? 0} hits, ${x.damage_dealt ?? 0} dmg${x.faults ? `, ${x.faults} faults` : ''}`;
  };
  return [`${g.A} as A`, s(g.A), s(g.B)].filter(Boolean).join(' · ');
}

function MatchGames({projectId, slug, m}: {projectId: string; slug: string; m: BracketMatch}) {
  const conn = useConnection();
  const watch = async (g: BracketGame) => {
    try {
      const link = await bracketApi.replay(projectId, slug, g.dir);
      if (!conn) return toast('Not connected');
      await Linking.openURL(`${conn.url}${link.url}`);
    } catch (e) {
      toast(`Could not open the replay: ${errorText(e)}`);
    }
  };
  return (
    <>
      {m.games.map(g => (
        <SheetRow key={g.n} icon={Play} label={`Game ${g.n}: ${gameLine(g)}`} detail={gameDetail(g)} onPress={() => watch(g)} />
      ))}
    </>
  );
}
