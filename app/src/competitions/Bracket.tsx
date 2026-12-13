import React, {useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {ChevronRight, Crown, ListVideo} from 'lucide-react-native';

import {BracketGame, BracketLevel, BracketMatch, BracketTree} from '../api/competitions';
import {SheetRow} from '../components/Sheet';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {GamesScreen, Highlights, PlayedGame} from './Games';
import {Section} from './parts';

/**
 * A BRACKET COMPETITION'S TREE (skills/compete/bracket.py): Highlights first (the final's games,
 * then the semifinals'...), then one section per level, a compact card per match (each side's
 * label and model, the games won, the winner in bold). A phone is too narrow for a drawn tree, so
 * the levels stack; a wide pane (600+ dp of it, the Fold open, the Mac) puts them side by side.
 * Tap a match for its page of games: each with its poster, Watch (the MP4) and Replay (the
 * game's own viewer), both through Party's preview route (POST …/bracket/replay).
 */
export function BracketView({projectId, slug, tree}: {projectId: string; slug: string; tree: BracketTree}) {
  const t = useTheme();
  const current = tree.season ?? 1;
  const [pick, setPick] = useState<number | null>(null);
  const shown = pick ?? current;
  const past = (tree.seasons ?? []).filter(s => s.season !== current);
  // Seasons (skills/compete/bracket.py): a switcher once there is more than one, each with its own Highlights.
  const view: BracketTree =
    shown === current
      ? tree
      : (() => {
          const s = past.find(x => x.season === shown);
          return s
            ? {...tree, phase: 'champion', level: s.levels ?? 0, levels: s.levels, champion: s.champion ?? null, tree: s.tree ?? [],
               qualifier: s.qualifier ?? undefined, competitors: {...tree.competitors, ...(s.competitors ?? {})}}
            : tree;
        })();
  const numbers = [...past.map(s => s.season), current].sort((a, b) => a - b);
  return (
    <View>
      {numbers.length > 1 && (
        <View accessibilityRole="tablist" style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, paddingHorizontal: 4, paddingBottom: 8}}>
          {numbers.map(n => (
            <Pressable
              key={n}
              accessibilityRole="tab"
              accessibilityState={{selected: n === shown}}
              accessibilityLabel={`Season ${n}`}
              onPress={() => setPick(n)}
              style={{paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16, backgroundColor: n === shown ? t.accent : t.surfaceHigh}}>
              <Text numberOfLines={1} style={{color: n === shown ? t.onAccent : t.text, fontSize: 14, fontWeight: '600'}}>
                {`Season ${n}`}
              </Text>
            </Pressable>
          ))}
        </View>
      )}
      <OneSeason key={shown} projectId={projectId} slug={slug} tree={view} season={shown} />
    </View>
  );
}

function OneSeason({projectId, slug, tree, season}: {projectId: string; slug: string; tree: BracketTree; season: number}) {
  const t = useTheme();
  const nav = useNav();
  const [width, setWidth] = useState(0);
  const levels = tree.tree ?? [];
  const qualifier = tree.qualifier?.games ?? [];
  if (!levels.length) {
    return (
      <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4, paddingBottom: 8}}>
        {tree.phase === 'qualifying' ? 'Seeding the bracket: every bot plays the baselines.' : 'The bracket is drawn once every bot is built and seeded.'}
      </Text>
    );
  }
  const model = (label: string | null) => (label ? tree.competitors[label]?.model ?? '' : '');
  const openMatch = (lvl: BracketLevel, m: BracketMatch) =>
    nav.push(`match-${slug}-s${season}-${m.id}`, () => (
      <GamesScreen
        projectId={projectId}
        slug={slug}
        title={matchTitle(m)}
        subtitle={[lvl.name, m.done ? (m.winner ? `${m.winner} won` : null) : 'in play', m.how && m.how !== 'games' ? m.how : null]
          .filter(Boolean)
          .join(' · ')}
        groups={[{games: m.games.map(g => matchGame(g))}]}
      />
    ));
  const openQualifier = () =>
    nav.push(`qualifier-${slug}-s${season}`, () => (
      <GamesScreen
        projectId={projectId}
        slug={slug}
        title="Qualifier"
        subtitle={`${qualifier.length} games against the baselines`}
        groups={Object.entries(groupBy(qualifier, g => g.label ?? '')).map(([label, games]) => ({
          name: `${label}${model(label) ? ` · ${model(label)}` : ''}`,
          games: games.map(g => ({...matchGame(g), title: `vs ${g.baseline ?? '?'} · game ${g.n}`})),
        }))}
      />
    ));
  // Wide (the Fold open, the Mac): the levels side by side, as a drawn bracket reads. Narrow: stacked.
  const columns = width >= 640 && levels.length > 1;
  const card = (lvl: BracketLevel, m: BracketMatch) => (
    <MatchCard
      key={m.id}
      m={m}
      model={model}
      seedOf={label => (label ? tree.competitors[label]?.seed : undefined)}
      dq={label => !!(label && tree.competitors[label]?.dq)}
      onPress={m.games.length ? () => openMatch(lvl, m) : undefined}
    />
  );
  return (
    <View style={{paddingHorizontal: 4}} onLayout={e => setWidth(e.nativeEvent.layout.width)}>
      <Highlights projectId={projectId} slug={slug} games={bracketHighlights(tree)} />
      {columns ? (
        <View style={{flexDirection: 'row'}}>
          {levels.map((lvl, i) => (
            <View key={lvl.level} style={{flex: 1, minWidth: 0, marginRight: i < levels.length - 1 ? 8 : 0}}>
              <Section text={lvl.name} />
              <View style={{flex: 1, justifyContent: 'space-around'}}>{lvl.matches.map(m => card(lvl, m))}</View>
            </View>
          ))}
        </View>
      ) : (
        levels.map(lvl => (
          <View key={lvl.level}>
            <Section text={lvl.name} />
            {lvl.matches.map(m => card(lvl, m))}
          </View>
        ))
      )}
      {qualifier.length > 0 && (
        <SheetRow icon={ListVideo} label="Qualifier games" detail={`${qualifier.length} games against the baselines`} onPress={openQualifier} />
      )}
    </View>
  );
}

function groupBy<T>(xs: T[], key: (x: T) => string): Record<string, T[]> {
  const out: Record<string, T[]> = {};
  for (const x of xs) (out[key(x)] ??= []).push(x);
  return out;
}

/** A bracket game as the games list shows it. */
export function matchGame(g: BracketGame): PlayedGame {
  return {dir: g.dir, title: `Game ${g.n}`, line: gameLine(g), detail: gameDetail(g), poster: g.poster, video: !!g.video};
}

/** The final's games first, then the semifinals', and so on: every played match game, newest level first. */
export function bracketHighlights(tree: BracketTree): PlayedGame[] {
  const out: PlayedGame[] = [];
  for (const lvl of [...(tree.tree ?? [])].reverse()) {
    for (const m of lvl.matches) {
      if (m.bye || !m.games.length) continue;
      const a = m.a ?? '?';
      const b = m.b ?? '?';
      for (const g of m.games) out.push({...matchGame(g), title: `${lvl.name} · game ${g.n}`, line: `${a} v ${b} · ${gameLine(g)}`});
    }
  }
  return out.slice(0, 12);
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

export function gameDetail(g: BracketGame): string {
  const s = (label: string) => {
    const x = g.stats?.[label];
    if (!x) return null;
    return `${label} ${x.hits ?? 0}/${x.shots ?? 0} hits, ${x.damage_dealt ?? 0} dmg${x.faults ? `, ${x.faults} faults` : ''}`;
  };
  return [`${g.A} as A`, s(g.A), s(g.B)].filter(Boolean).join(' · ');
}
