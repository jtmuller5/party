import React, {useState} from 'react';
import {Pressable, Text, TextInput, View} from 'react-native';
import {Play} from 'lucide-react-native';

import {AllTime, AllTimeRow, Competition} from '../api/competitions';
import {useTheme} from '../theme';
import {Section} from './parts';

/**
 * SEASONS FOR A BRACKET (2026-12-13: "I want to be able to continue a bracket so the competitors
 * keep getting better"). A bracket ends with its champion, so Keep going on a finished one starts
 * the next SEASON (skills/compete/bracket.py): every bot reviews its games, then a whole new
 * bracket seeded by this season's placement. The card names the season it starts and takes the
 * minutes of that review.
 */
export function seasonOf(c: Competition | null | undefined): number {
  return c?.bracket?.season ?? (c?.spec as {season?: number} | undefined)?.season ?? 1;
}

/** The review between seasons as the runner will use it: `season_review_min`, else twice `review_min`. */
export function seasonReviewMin(c: Competition | null | undefined): number {
  const spec = (c?.spec ?? {}) as {season_review_min?: number; review_min?: number};
  return spec.season_review_min || 2 * (spec.review_min ?? 30);
}

export function StartSeasonCard({
  c,
  acting,
  compact,
  onStart,
}: {
  c: Competition;
  acting: boolean;
  /** A small row (the outcome card is already handled); else a card with one line of help. */
  compact?: boolean;
  onStart: (reviewMin: number) => void;
}) {
  const t = useTheme();
  const next = seasonOf(c) + 1;
  const [minutes, setMinutes] = useState(String(seasonReviewMin(c)));
  const go = () => onStart(Math.min(240, Math.max(5, parseInt(minutes, 10) || seasonReviewMin(c))));
  const label = acting ? 'Starting…' : `Start season ${next}`;
  const field = (
    <View style={{flexDirection: 'row', alignItems: 'center', gap: 6, flexShrink: 1}}>
      <TextInput
        accessibilityLabel="Review minutes"
        value={minutes}
        onChangeText={v => setMinutes(v.replace(/[^0-9]/g, '').slice(0, 3))}
        keyboardType="number-pad"
        style={{width: 56, color: t.text, backgroundColor: compact ? t.surfaceHigh : t.surface, borderRadius: 10, paddingHorizontal: 8, paddingVertical: 6, fontSize: 15, textAlign: 'center'}}
      />
      <Text numberOfLines={1} style={{flexShrink: 1, color: t.muted, fontSize: 14}}>
        review minutes
      </Text>
    </View>
  );
  const button = (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Start season ${next}`}
      disabled={acting}
      onPress={go}
      style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 14, paddingVertical: 7, borderRadius: 16, backgroundColor: t.accent, opacity: pressed || acting ? 0.7 : 1})}>
      <Play color={t.onAccent} size={14} fill={t.onAccent} />
      <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', fontSize: 14}}>
        {label}
      </Text>
    </Pressable>
  );
  if (compact) {
    return (
      <View style={{flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginHorizontal: 4, marginBottom: 8}}>
        {field}
        {button}
      </View>
    );
  }
  return (
    <View style={{backgroundColor: t.surfaceHigh, borderRadius: 12, padding: 12, marginHorizontal: 4, marginBottom: 10}}>
      <Text style={{color: t.text, fontSize: 14, lineHeight: 19}}>
        {`Season ${next}: every bot reviews its games first, the eliminated ones too, then a new bracket seeded by season ${next - 1}'s placement.`}
      </Text>
      <View style={{flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginTop: 8}}>
        {field}
        {button}
      </View>
    </View>
  );
}

/** What the page shows the moment Start season N is pressed (the server's answer replaces it). */
export function seasonStarting(c: Competition): Partial<Competition> {
  const next = seasonOf(c) + 1;
  return {
    status: 'running',
    winner: null,
    bracket: c.bracket
      ? {...c.bracket, phase: 'reviewing', level: 0, level_name: null, champion: null, season: next, max_seasons: Math.max(next, c.bracket.max_seasons ?? 1)}
      : c.bracket,
  };
}

const pct = (x: number | null) => (x == null ? '–' : `${Math.round(x * 100)}%`);
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "1 title · 2 finals · 9-2 · 71%": one line, so it fits a cover screen at large text. */
export function allTimeLine(r: AllTimeRow): string {
  return [
    r.titles ? plural(r.titles, 'title', 'titles') : null,
    r.finals ? plural(r.finals, 'final', 'finals') : null,
    `${r.wins}-${r.losses}`,
    pct(r.win_rate),
  ]
    .filter(Boolean)
    .join(' · ');
}

/** All time, once there is more than one season: per competitor (best and last placement), then per model. */
export function AllTimeTable({allTime}: {allTime?: AllTime | null}) {
  const t = useTheme();
  if (!allTime || allTime.seasons < 2) return null;
  const row = (key: string, name: string, sub: string, line: string) => (
    <View key={key} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 6}}>
      <View style={{flex: 1, minWidth: 0, marginRight: 8}}>
        <Text numberOfLines={1} style={{color: t.text, fontSize: 15, fontWeight: '600'}}>
          {name}
        </Text>
        <Text numberOfLines={1} style={{color: t.faint, fontSize: 12}}>
          {sub}
        </Text>
      </View>
      <Text numberOfLines={1} style={{flexShrink: 1, color: t.muted, fontSize: 13}}>
        {line}
      </Text>
    </View>
  );
  return (
    <View style={{paddingHorizontal: 4, marginTop: 10}}>
      <Section text={`All time · ${allTime.seasons} seasons`} />
      {allTime.competitors.map(r =>
        row(r.label ?? r.model, r.label ?? r.model, [r.model, r.best ? `best ${r.best}` : null, r.last ? `last ${r.last}` : null].filter(Boolean).join(' · '), allTimeLine(r)),
      )}
      {allTime.models.length > 0 && (
        <>
          <Section text="By model" />
          {allTime.models.map(r => row(`${r.kind}/${r.model}`, r.model, plural(r.competitors ?? 0, 'competitor', 'competitors'), allTimeLine(r)))}
        </>
      )}
    </View>
  );
}
