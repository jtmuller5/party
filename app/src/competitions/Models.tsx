import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {Pressable, ScrollView, Text, View} from 'react-native';
import {SlidersHorizontal} from 'lucide-react-native';

import {errorText} from '../api/client';
import {CompetitionSummary, HeadToHead, ModelFilters, ModelStats, competitionsApi, fmtScore, fmtTokens, pct} from '../api/competitions';
import {Sheet, SheetRow} from '../components/Sheet';
import {ErrorNote, Header, Loading} from '../components/ui';
import {usePref} from '../prefs';
import {useSafeAreaInsets} from '../safeArea';
import {usePartyData} from '../store';
import {useTheme} from '../theme';
import {Bar, Section} from './parts';

/**
 * MODELS ACROSS COMPETITIONS (2026-12-07): which model beats which, over every round of
 * every competition. Ranked by beat % (the share of the other entries it outscored in each
 * round), which does not depend on how a rubric spreads its scores, as an average does.
 */

export type Sort = 'beat' | 'score' | 'rounds' | 'cost';
type Period = 'all' | '7' | '30';
export type ModelView = {period: Period; project: string; slug: string; sort: Sort};
const DEFAULT_VIEW: ModelView = {period: 'all', project: '', slug: '', sort: 'beat'};
const SORTS: {k: Sort; label: string}[] = [
  {k: 'beat', label: 'Beat %'},
  {k: 'score', label: 'Average score'},
  {k: 'rounds', label: 'Rounds played'},
  {k: 'cost', label: 'Tokens per round (fewest first)'},
];
const PERIODS: {k: Period; label: string}[] = [
  {k: 'all', label: 'All time'},
  {k: '30', label: 'Last 30 days'},
  {k: '7', label: 'Last 7 days'},
];

export function filtersOf(v: ModelView): ModelFilters {
  const since = v.period === 'all' ? '' : String(Math.floor(Date.now() / 1000) - Number(v.period) * 86400);
  return {since, project: v.project, slug: v.slug};
}

export function sortModels(models: ModelStats[], sort: Sort): ModelStats[] {
  const cost = (m: ModelStats) => (m.tokens_per_round.prompt ?? Infinity) + (m.tokens_per_round.completion ?? 0);
  const key: Record<Sort, (m: ModelStats) => number> = {
    beat: m => -(m.beat ?? -1),
    score: m => -(m.avg_score ?? -1),
    rounds: m => -m.rounds,
    cost,
  };
  return [...models].sort((a, b) => key[sort](a) - key[sort](b) || b.rounds - a.rounds);
}

const activeCount = (v: ModelView) => [v.period !== 'all', !!v.project, !!v.slug, v.sort !== 'beat'].filter(Boolean).length;

export function useModels(view: ModelView) {
  const [data, setData] = useState<{models: ModelStats[]; competitions: number; rounds: number; traces?: string} | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try {
      const got = await competitionsApi.models(filtersOf(view));
      setData({models: Array.isArray(got?.models) ? got.models : [], competitions: got?.competitions ?? 0, rounds: got?.rounds ?? 0, traces: got?.traces});
      setError('');
    } catch (e) {
      setError(`Could not load the models: ${errorText(e)}`);
    }
  }, [view]);
  useEffect(() => {
    load();
  }, [load]);
  return {data, error, load};
}

/** The Models view of the Competitions tab: a caveat, Filter and sort, and the ranked list. */
export function ModelsView({competitions, onOpen}: {competitions: CompetitionSummary[]; onOpen: (m: ModelStats, all: ModelStats[], view: ModelView) => void}) {
  const t = useTheme();
  const [view, setView] = usePref<ModelView>('competition-models-view', DEFAULT_VIEW);
  const {data, error, load} = useModels(view);
  const [sheet, setSheet] = useState(false);
  const {projects} = usePartyData();
  const models = useMemo(() => sortModels(data?.models ?? [], view.sort), [data, view.sort]);
  const n = activeCount(view);
  return (
    <View>
      <View style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingBottom: 6}}>
        <Text numberOfLines={2} style={{flex: 1, color: t.faint, fontSize: 12}}>
          {data ? `${data.rounds} rounds in ${data.competitions} ${data.competitions === 1 ? 'competition' : 'competitions'}. Few so far: read these as indications.` : ' '}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={n ? `Filter and sort, ${n} on` : 'Filter and sort'}
          onPress={() => setSheet(true)}
          hitSlop={8}
          style={{flexDirection: 'row', alignItems: 'center', flexShrink: 0, marginLeft: 8}}>
          <SlidersHorizontal color={n ? t.accent : t.muted} size={18} />
          {!!n && (
            <Text numberOfLines={1} style={{color: t.accent, fontWeight: '700', fontSize: 12, marginLeft: 3}}>
              {n}
            </Text>
          )}
        </Pressable>
      </View>
      {error ? (
        <ErrorNote text={error} onRetry={load} />
      ) : !data ? (
        <View style={{paddingVertical: 24}}>
          <Loading />
        </View>
      ) : models.length === 0 ? (
        <Text style={{color: t.muted, padding: 24, textAlign: 'center'}}>No judged rounds here yet.</Text>
      ) : (
        models.map((m, i) => <ModelRow key={m.key} model={m} rank={i + 1} onPress={() => onOpen(m, models, view)} />)
      )}
      {!!data?.traces && (
        <Text style={{color: t.faint, fontSize: 12, paddingHorizontal: 4, paddingTop: 12}}>
          {`Every round's traces (logs, prompts, diffs, evidence, a manifest per competition) are kept on the server in ${data.traces}. Download a competition's from its ⋮ menu.`}
        </Text>
      )}
      <Sheet
        open={sheet}
        onClose={() => setSheet(false)}
        title="Filter and sort"
        action={
          n ? (
            <Pressable accessibilityRole="button" accessibilityLabel="Reset" onPress={() => setView(DEFAULT_VIEW)} hitSlop={8}>
              <Text style={{color: t.accent, fontWeight: '600', fontSize: 15}}>Reset</Text>
            </Pressable>
          ) : undefined
        }>
        <SheetHeading text="Sort by" />
        {SORTS.map(o => (
          <SheetRow key={o.k} label={o.label} selected={view.sort === o.k} onPress={() => setView({...view, sort: o.k})} />
        ))}
        <SheetHeading text="Period" />
        {PERIODS.map(o => (
          <SheetRow key={o.k} label={o.label} selected={view.period === o.k} onPress={() => setView({...view, period: o.k})} />
        ))}
        <SheetHeading text="Project" />
        <SheetRow label="Every project" selected={!view.project} onPress={() => setView({...view, project: '', slug: ''})} />
        {[...new Set(competitions.map(c => c.project_id).filter(Boolean))].map(pid => (
          <SheetRow
            key={pid}
            label={projects.find(p => p.id === pid)?.name ?? competitions.find(c => c.project_id === pid)?.project_name ?? String(pid)}
            selected={view.project === pid}
            onPress={() => setView({...view, project: String(pid), slug: ''})}
          />
        ))}
        <SheetHeading text="Competition" />
        <SheetRow label="Every competition" selected={!view.slug} onPress={() => setView({...view, slug: ''})} />
        {competitions
          .filter(c => !view.project || c.project_id === view.project)
          .map(c => (
            <SheetRow
              key={`${c.project_id}/${c.slug}`}
              label={c.title}
              selected={view.slug === c.slug && (!view.project || view.project === c.project_id)}
              onPress={() => setView({...view, project: c.project_id ?? view.project, slug: c.slug})}
            />
          ))}
      </Sheet>
    </View>
  );
}

function SheetHeading({text}: {text: string}) {
  const t = useTheme();
  return (
    <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', paddingHorizontal: 16, paddingTop: 12, paddingBottom: 2}}>
      {text}
    </Text>
  );
}

function GroupChip({group}: {group: string}) {
  const t = useTheme();
  if (!group) return null;
  return (
    <View style={{borderRadius: 6, backgroundColor: t.surfaceHigh, paddingHorizontal: 6, paddingVertical: 1, flexShrink: 0, marginLeft: 6}}>
      <Text numberOfLines={1} style={{color: t.muted, fontSize: 11, fontWeight: '700'}}>
        {group}
      </Text>
    </View>
  );
}

/** One model: its name and provider, beat % with a bar, then rounds, wins, score, DQs, cost. */
export function ModelRow({model: m, rank, onPress}: {model: ModelStats; rank: number; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${m.label}, beat ${pct(m.beat)}`}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingVertical: 9, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <Text numberOfLines={1} allowFontScaling={false} style={{width: 24, color: t.faint, fontWeight: '700', fontSize: 13}}>
        {rank}
      </Text>
      <View style={{flex: 1}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
            {m.label}
          </Text>
          <GroupChip group={m.group} />
          <View style={{flex: 1}} />
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.text, fontSize: 15, fontWeight: '700'}}>
            {pct(m.beat)}
          </Text>
        </View>
        <Bar value={(m.beat ?? 0) * 10} />
        <Text numberOfLines={2} style={{color: t.muted, fontSize: 12, marginTop: 4}}>
          {[
            `${m.rounds} ${m.rounds === 1 ? 'round' : 'rounds'}`,
            `${m.wins} ${m.wins === 1 ? 'win' : 'wins'}`,
            `avg ${fmtScore(m.avg_score)}`,
            `DQ ${pct(m.dq_rate)}`,
            m.arena ? `arena: place ${m.arena.avg_place}, ${m.arena.avg_points} pts, ${pct(m.arena.win_rate)} wins` : null,
            m.tokens_per_round.prompt != null ? `${fmtTokens(m.tokens_per_round.prompt)} tokens a round` : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </Text>
      </View>
    </Pressable>
  );
}

/**
 * ONE MODEL: how it did in each competition (round by round: score, rank, DQs), what a round
 * costs it, and how it fares head to head against another model.
 */
export function ModelScreen({model: m, all, view}: {model: ModelStats; all: ModelStats[]; view: ModelView}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const [rival, setRival] = useState<ModelStats | null>(null);
  const [picking, setPicking] = useState(false);
  const [h2h, setH2h] = useState<HeadToHead | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!rival) return;
    setH2h(null);
    competitionsApi
      .headToHead(m.key, rival.key, filtersOf(view))
      .then(x => {
        setH2h(x);
        setError('');
      })
      .catch(e => setError(errorText(e)));
  }, [rival, m.key, view]);
  const others = all.filter(x => x.key !== m.key);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={m.label} subtitle={`beat ${pct(m.beat)} · ${m.rounds} rounds · ${m.competitions} ${m.competitions === 1 ? 'competition' : 'competitions'}`} />
      <ScrollView contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 48}}>
        <Text style={{color: t.muted, fontSize: 13, lineHeight: 19}}>
          {[
            `Rank ${m.avg_rank} on average`,
            `${m.wins} round ${m.wins === 1 ? 'win' : 'wins'}${m.competitions_won ? `, ${m.competitions_won} competition${m.competitions_won === 1 ? '' : 's'} won` : ''}`,
            `average ${fmtScore(m.avg_score)} (best ${fmtScore(m.best_score)})`,
            `${m.dqs} ${m.dqs === 1 ? 'DQ' : 'DQs'}`,
            m.improvement != null ? `improved on itself in ${pct(m.improvement)} of rounds` : null,
            m.arena ? `in arenas: place ${m.arena.avg_place} on average, ${m.arena.avg_points} points a game, won ${pct(m.arena.win_rate)} of ${m.arena.games} games` : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </Text>
        <Text style={{color: t.faint, fontSize: 12, marginTop: 4}}>Rubrics differ between competitions: compare beat % before scores.</Text>

        <Section text="Cost a round" />
        <Text style={{color: t.text, fontSize: 14}}>
          {m.tokens_per_round.rounds_measured
            ? `${fmtTokens(m.tokens_per_round.prompt)} prompt · ${fmtTokens(m.tokens_per_round.completion)} completion tokens${m.minutes_per_round != null ? ` · ${m.minutes_per_round} min` : ''}`
            : 'Not measured yet'}
        </Text>

        <Section text="Head to head" />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={rival ? `Against ${rival.label}` : 'Pick a model to compare'}
          onPress={() => setPicking(true)}
          style={{paddingVertical: 6}}>
          <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', fontSize: 14}}>
            {rival ? `Against ${rival.label} · change` : 'Pick a model to compare'}
          </Text>
        </Pressable>
        {!!error && <Text style={{color: t.error}}>{error}</Text>}
        {rival && h2h && (
          <View style={{marginTop: 4}}>
            <Text style={{color: t.text, fontSize: 14, fontWeight: '600'}}>
              {h2h.meetings
                ? `${m.label} beat ${rival.label} in ${h2h.a_wins} of ${h2h.meetings} rounds${h2h.ties ? ` (${h2h.ties} tied)` : ''}`
                : 'They have not met in a round yet.'}
            </Text>
            {h2h.rounds.map((x, i) => (
              <Text key={i} numberOfLines={1} style={{color: t.muted, fontSize: 12, marginTop: 2}}>
                {`${x.title} R${x.round}: ${x.a.dq ? 'DQ' : fmtScore(x.a.score)} vs ${x.b.dq ? 'DQ' : fmtScore(x.b.score)}`}
              </Text>
            ))}
          </View>
        )}

        {m.per_competition.map(c => (
          <View key={`${c.project_id}/${c.slug}`}>
            <Section text={`${c.title}${c.won ? ' · won' : ''}`} />
            <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginBottom: 4}}>
              {c.project_name}
            </Text>
            {c.rounds.map(r => (
              <View key={`${r.round}-${r.label}`} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 3}}>
                <Text numberOfLines={1} style={{width: 40, color: t.muted, fontSize: 13}}>
                  {`R${r.round}`}
                </Text>
                <View style={{flex: 1}}>
                  <Bar value={r.dq ? 0 : r.score} dq={r.dq} />
                </View>
                <Text numberOfLines={1} style={{flexShrink: 0, width: 92, textAlign: 'right', color: r.dq ? t.error : t.text, fontSize: 13}}>
                  {r.dq ? `DQ · ${r.rank}/${r.entries}` : `${fmtScore(r.score)} · ${r.rank}/${r.entries}`}
                </Text>
              </View>
            ))}
          </View>
        ))}
      </ScrollView>
      <Sheet open={picking} onClose={() => setPicking(false)} title="Compare with">
        {others.map(o => (
          <SheetRow
            key={o.key}
            label={o.label}
            detail={`beat ${pct(o.beat)} · ${o.rounds} rounds`}
            selected={rival?.key === o.key}
            onPress={() => {
              setRival(o);
              setPicking(false);
            }}
          />
        ))}
      </Sheet>
    </View>
  );
}
