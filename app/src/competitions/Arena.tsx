import React, {useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {ChevronRight} from 'lucide-react-native';
import Svg, {Circle, Line, Polyline, Text as SvgText} from 'react-native-svg';

import {ArenaGame, ArenaState} from '../api/competitions';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {GamesScreen, Highlights, PlayedGame} from './Games';
import {Section} from './parts';

/**
 * AN ARENA COMPETITION (skills/compete/arena.py): every bot in every game, a free-for-all, rounds of
 * games with a review window for everyone between them. The page shows Highlights (the latest
 * round's games first), the standings (points, games, wins, kills), points over the rounds, and a
 * row per round that opens its games: each with its poster, the places, Watch (the MP4) and Replay.
 * A wide pane (720+) puts the standings and the chart side by side.
 */

// The categorical palette (dataviz skill, references/palette.md): fixed order, validated for colour
// vision deficiency on both surfaces. A competitor keeps its colour (by roster order), never its rank's.
const SERIES_LIGHT = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948'];
const SERIES_DARK = ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#008300', '#9085e9', '#e66767'];

export type Standing = {label: string; model: string; points: number; games: number; wins: number; kills: number; dq?: string};

export function standings(st: ArenaState): Standing[] {
  const rows: Record<string, Standing> = {};
  for (const [label, c] of Object.entries(st.competitors)) {
    rows[label] = {label, model: c.model, points: 0, games: 0, wins: 0, kills: 0, dq: c.dq};
  }
  for (const r of st.rounds ?? []) {
    for (const g of r.games) {
      for (const label of g.seats) {
        const x = rows[label];
        if (!x) continue;
        x.points += g.points[label] ?? 0;
        x.games += 1;
        x.wins += g.winner === label ? 1 : 0;
        x.kills += g.kills[label] ?? 0;
      }
    }
  }
  return Object.values(rows).sort(
    (a, b) => Number(!!a.dq) - Number(!!b.dq) || b.points - a.points || b.wins - a.wins || b.kills - a.kills || a.label.localeCompare(b.label),
  );
}

/** Points after each round, per competitor: [[round, cumulative]...]. */
export function pointsByRound(st: ArenaState): Record<string, number[]> {
  const out: Record<string, number[]> = {};
  const labels = Object.keys(st.competitors);
  for (const l of labels) out[l] = [];
  const sum: Record<string, number> = Object.fromEntries(labels.map(l => [l, 0]));
  for (const r of st.rounds ?? []) {
    if (!r.games.length) continue;
    for (const g of r.games) for (const l of g.seats) sum[l] = (sum[l] ?? 0) + (g.points[l] ?? 0);
    for (const l of labels) out[l].push(Math.round(sum[l] * 100) / 100);
  }
  return out;
}

const fmt = (n: number) => (Math.round(n * 10) / 10).toString();

function order(g: ArenaGame): string[] {
  return [...g.seats].sort((a, b) => (g.places[a] ?? 99) - (g.places[b] ?? 99));
}

/** A free-for-all as the games list shows it. */
export function arenaGame(g: ArenaGame, title?: string): PlayedGame {
  const placed = order(g)
    .map(l => `${g.places[l]}. ${l}${g.kills[l] ? ` (${g.kills[l]}k)` : ''}`)
    .join(' · ');
  return {
    dir: g.dir,
    title: title ?? `Game ${g.n}`,
    line: [g.winner ? `${g.winner} won` : 'No outright winner', g.reason].filter(Boolean).join(' · '),
    detail: placed,
    poster: g.poster,
    video: !!g.video,
  };
}

/** The newest round's games first: the latest play is the best play. */
export function arenaHighlights(st: ArenaState): PlayedGame[] {
  const out: PlayedGame[] = [];
  for (const r of [...(st.rounds ?? [])].reverse()) {
    for (const g of r.games) out.push(arenaGame(g, `Round ${r.round} · game ${g.n}`));
  }
  return out.slice(0, 12);
}

export function ArenaView({projectId, slug, state}: {projectId: string; slug: string; state: ArenaState}) {
  const t = useTheme();
  const nav = useNav();
  const [width, setWidth] = useState(0);
  const labels = Object.keys(state.competitors);
  const palette = t.dark ? SERIES_DARK : SERIES_LIGHT;
  const color = (label: string) => palette[labels.indexOf(label) % palette.length];
  const table = standings(state);
  const played = (state.rounds ?? []).filter(r => r.games.length);
  const openRound = (r: {round: number; games: ArenaGame[]}) =>
    nav.push(`arena-${slug}-r${r.round}`, () => (
      <GamesScreen
        projectId={projectId}
        slug={slug}
        title={`Round ${r.round}`}
        subtitle={`${r.games.length} ${r.games.length === 1 ? 'game' : 'games'} · ${state.players} bots in each`}
        groups={[{games: r.games.map(g => arenaGame(g))}]}
      />
    ));
  if (!played.length) {
    return (
      <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4, paddingBottom: 8}} onLayout={e => setWidth(e.nativeEvent.layout.width)}>
        {state.phase === 'building' ? 'The bots are being built. Then every game has all of them in it.' : 'No games played yet.'}
      </Text>
    );
  }
  const side = width >= 720;
  const standingsBlock = (
    <View style={{flex: side ? 1 : undefined, minWidth: 0, marginRight: side ? 16 : 0}}>
      <Section text="Standings" />
      {table.map((x, i) => (
        <View key={x.label} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 6, borderBottomWidth: 1, borderBottomColor: t.line}}>
          <Text numberOfLines={1} style={{width: 22, flexShrink: 0, color: t.faint, fontSize: 12}}>
            {x.dq ? '–' : String(i + 1)}
          </Text>
          <View style={{width: 10, height: 10, borderRadius: 5, backgroundColor: color(x.label), marginRight: 8, flexShrink: 0}} />
          <View style={{flex: 1, minWidth: 0}}>
            <View style={{flexDirection: 'row', alignItems: 'baseline'}}>
              <Text numberOfLines={1} style={{flexShrink: 0, maxWidth: '45%', color: x.dq ? t.faint : t.text, fontWeight: '700', fontSize: 15}}>
                {x.label}
              </Text>
              <Text numberOfLines={1} style={{flex: 1, minWidth: 0, color: t.faint, fontSize: 12, marginLeft: 8}}>
                {x.model}
              </Text>
            </View>
            <Text numberOfLines={2} style={{color: t.muted, fontSize: 12, marginTop: 1}}>
              {x.dq ? `DQ: ${x.dq}` : `${x.games} games · ${x.wins} ${x.wins === 1 ? 'win' : 'wins'} · ${x.kills} ${x.kills === 1 ? 'kill' : 'kills'}`}
            </Text>
          </View>
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.text, fontWeight: '800', fontSize: 15}}>
            {`${fmt(x.points)} pts`}
          </Text>
        </View>
      ))}
    </View>
  );
  const chartWidth = side ? Math.max(200, Math.floor((width - 16) / 2)) : Math.max(200, width);
  return (
    <View style={{paddingHorizontal: 4}} onLayout={e => setWidth(e.nativeEvent.layout.width)}>
      <Highlights projectId={projectId} slug={slug} games={arenaHighlights(state)} />
      <View style={{flexDirection: side ? 'row' : 'column'}}>
        {standingsBlock}
        <View style={{flex: side ? 1 : undefined, minWidth: 0}}>
          <Section text="Points over the rounds" />
          {width > 0 && <PointsChart series={pointsByRound(state)} order={table.map(x => x.label)} color={color} width={chartWidth} />}
        </View>
      </View>
      <Section text="Rounds" />
      {played.map(r => (
        <Pressable
          key={r.round}
          accessibilityRole="button"
          accessibilityLabel={`Round ${r.round}: ${r.games.length} games`}
          onPress={() => openRound(r)}
          style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: t.line, opacity: pressed ? 0.7 : 1})}>
          <View style={{flex: 1, minWidth: 0}}>
            <Text numberOfLines={1} style={{color: t.text, fontWeight: '700', fontSize: 15}}>
              {`Round ${r.round}`}
            </Text>
            <Text numberOfLines={2} style={{color: t.muted, fontSize: 12, marginTop: 1}}>
              {roundLine(r.games)}
            </Text>
          </View>
          <ChevronRight color={t.faint} size={18} style={{marginLeft: 6}} />
        </Pressable>
      ))}
    </View>
  );
}

function roundLine(games: ArenaGame[]): string {
  const wins: Record<string, number> = {};
  for (const g of games) if (g.winner) wins[g.winner] = (wins[g.winner] ?? 0) + 1;
  const top = Object.entries(wins).sort((a, b) => b[1] - a[1]);
  const lead = top.length ? `${top.map(([l, n]) => `${l} ${n}`).join(', ')} won` : 'no outright winners';
  return `${games.length} ${games.length === 1 ? 'game' : 'games'} · ${lead}`;
}

/**
 * Cumulative points after each round, one 2px line per competitor (its own colour, markers at each
 * round). The standings beside it are the legend and the table view; with four or fewer lines the
 * ends are labelled directly too. One y axis, from 0.
 */
export function PointsChart({
  series,
  order: labels,
  color,
  width,
}: {
  series: Record<string, number[]>;
  order: string[];
  color: (label: string) => string;
  width: number;
}) {
  const t = useTheme();
  const n = Math.max(0, ...Object.values(series).map(s => s.length));
  if (!n) return null;
  const top = Math.max(1, ...Object.values(series).flat());
  const H = 160;
  const padL = 30;
  const padR = labels.length <= 4 ? 34 : 10;
  const padT = 8;
  const padB = 20;
  const w = Math.max(120, width - padL - padR);
  const h = H - padT - padB;
  const x = (i: number) => padL + (n === 1 ? w / 2 : (w * i) / (n - 1));
  const y = (v: number) => padT + h - (h * v) / top;
  const ticks = [0, top / 2, top];
  return (
    <View accessible accessibilityLabel={`Points over ${n} ${n === 1 ? 'round' : 'rounds'}: ${labels.map(l => `${l} ${fmt(series[l]?.at(-1) ?? 0)}`).join(', ')}`}>
      <Svg width={width} height={H}>
        {ticks.map(v => (
          <React.Fragment key={v}>
            <Line x1={padL} x2={padL + w} y1={y(v)} y2={y(v)} stroke={t.line} strokeWidth={1} />
            <SvgText x={padL - 6} y={y(v) + 4} fontSize={10} fill={t.faint} textAnchor="end">
              {fmt(v)}
            </SvgText>
          </React.Fragment>
        ))}
        {Array.from({length: n}, (_, i) => (
          <SvgText key={i} x={x(i)} y={H - 4} fontSize={10} fill={t.faint} textAnchor="middle">
            {`R${i + 1}`}
          </SvgText>
        ))}
        {[...labels].reverse().map(l => {
          const s = series[l] ?? [];
          if (!s.length) return null;
          const pts = s.map((v, i) => `${x(i)},${y(v)}`).join(' ');
          return (
            <React.Fragment key={l}>
              {s.length > 1 && <Polyline points={pts} fill="none" stroke={color(l)} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />}
              {s.map((v, i) => (
                <Circle key={i} cx={x(i)} cy={y(v)} r={4} fill={color(l)} stroke={t.bg} strokeWidth={2} />
              ))}
              {labels.length <= 4 && (
                <SvgText x={x(s.length - 1) + 8} y={y(s[s.length - 1]) + 4} fontSize={11} fill={t.muted}>
                  {l}
                </SvgText>
              )}
            </React.Fragment>
          );
        })}
      </Svg>
    </View>
  );
}
