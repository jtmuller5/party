import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {ChevronDown, ChevronRight} from 'lucide-react-native';

import {ApiError, errorText} from '../api/client';
import {competitionsApi, CompetitionSummary, endedLine, fmtScore, ModelStats as ModelStatsT, seconds} from '../api/competitions';
import {usePref} from '../prefs';
import {ErrorNote} from '../components/ui';
import {usePartyData} from '../store';
import {useTheme} from '../theme';
import {ProjectIcon} from '../units/ProjectIcon';
import {useNav} from '../nav';
import {ModelScreen, ModelView, ModelsView} from './Models';
import {CompetitionRow} from './CompetitionsSection';

/**
 * THE COMPETITIONS TAB (2026-12-06, replacing Chats: "a competitions tab that will show me
 * all active competitions"): every project's competitions that are still going, being set
 * up, ready, running or judged, newest first, each with its project's icon.
 */

const STILL_GOING = new Set(['setup', 'ready', 'running', 'judging', 'awaiting_judge']);

/** The competitions, read now and every 15 s: `list` those still going, `finished` the
 * rest (done, stopped, ended, failed), both newest first. */
export function useActiveCompetitions() {
  const [list, setList] = useState<CompetitionSummary[] | null>(null);
  const [finished, setFinished] = useState<CompetitionSummary[]>([]);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try {
      const got = await competitionsApi.all(false);
      const all = Array.isArray(got) ? got : [];
      setList(all.filter(c => STILL_GOING.has(c.status)));
      setFinished(all.filter(c => !STILL_GOING.has(c.status)));
      setError('');
    } catch (e) {
      // Never the server's bare words ("Not Found"): what it means, and Retry beside it.
      setError(
        e instanceof ApiError && e.status === 404
          ? 'This server does not know about competitions yet: it is older than the app. Update or restart the server, then retry.'
          : `Could not load the competitions: ${errorText(e)}`,
      );
      // Keep what was shown; with nothing yet, show nothing rather than "None running".
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, [load]);
  return {list, finished, error, load};
}

export type ActiveCompetitionsData = ReturnType<typeof useActiveCompetitions>;

export function ActiveCompetitions({
  data,
  onOpen,
  onOpenModel,
}: {
  data: ActiveCompetitionsData;
  onOpen: (c: CompetitionSummary) => void;
  /** Where a model's page opens (the wide layout's page pane); by default it is pushed. */
  onOpenModel?: (m: ModelStatsT, all: ModelStatsT[], view: ModelView) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  // Competitions, or how the models do across them (2026-12-07): one control, remembered.
  const [pane, setPane] = usePref<{v: 'competitions' | 'models'}>('competitions-tab-pane', {v: 'competitions'});
  const openModel =
    onOpenModel ?? ((m: ModelStatsT, all: ModelStatsT[], view: ModelView) => nav.push(`model-${m.key}`, () => <ModelScreen model={m} all={all} view={view} />));
  const {projects} = usePartyData();
  const [refreshing, setRefreshing] = useState(false);
  const list = data.list ?? [];
  const finished = data.finished ?? [];
  const [pref, setPref] = usePref('competitions-finished-open', {open: false});
  // Nothing running but some finished: the finished ones are what there is to see.
  const open = pref.open || (data.list !== null && list.length === 0 && finished.length > 0);
  return (
    <ScrollView
      contentContainerStyle={{paddingHorizontal: 12, paddingTop: 8, paddingBottom: 24}}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={async () => {
            setRefreshing(true);
            await data.load();
            setRefreshing(false);
          }}
        />
      }>
      <View accessibilityRole="tablist" style={{flexDirection: 'row', backgroundColor: t.surfaceHigh, borderRadius: 12, padding: 3, marginHorizontal: 4, marginBottom: 10}}>
        {(['competitions', 'models'] as const).map(k => (
          <Pressable
            key={k}
            accessibilityRole="tab"
            accessibilityState={{selected: pane.v === k}}
            accessibilityLabel={k === 'competitions' ? 'Competitions' : 'Models'}
            onPress={() => setPane({v: k})}
            style={{flex: 1, minHeight: 36, alignItems: 'center', justifyContent: 'center', borderRadius: 10, backgroundColor: pane.v === k ? t.surface : 'transparent'}}>
            <Text numberOfLines={1} style={{color: pane.v === k ? t.text : t.muted, fontWeight: '700', fontSize: 14}}>
              {k === 'competitions' ? 'Competitions' : 'Models'}
            </Text>
          </Pressable>
        ))}
      </View>
      {pane.v === 'models' ? (
        <ModelsView competitions={[...list, ...finished]} onOpen={openModel} />
      ) : (
        <>
      {!!data.error && <ErrorNote text={data.error} onRetry={data.load} />}
      {!data.error && data.list !== null && list.length === 0 && (
        <View style={{padding: 24, alignItems: 'center'}}>
          <Text style={{color: t.muted, textAlign: 'center'}}>
            {finished.length
              ? `Nothing is running. ${finished.length} finished ${finished.length === 1 ? 'competition is' : 'competitions are'} below; open one to keep it going.`
              : 'No competition is running. Start one from a project’s page.'}
          </Text>
        </View>
      )}
      {list.map(c => {
        const p = projects.find(x => x.id === c.project_id);
        return (
          <CompetitionRow
            key={`${c.project_id}/${c.slug}`}
            competition={c}
            onPress={() => onOpen(c)}
            avatar={p ? <ProjectIcon project={p} size={40} /> : undefined}
          />
        );
      })}
      {finished.length > 0 && (
        <View style={{marginTop: 8}}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={open ? 'Hide finished competitions' : 'Show finished competitions'}
            onPress={() => setPref({open: !open})}
            style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 8, paddingHorizontal: 4}}>
            {open ? <ChevronDown size={18} color={t.muted} /> : <ChevronRight size={18} color={t.muted} />}
            <Text numberOfLines={1} style={{flex: 1, marginLeft: 6, color: t.muted, fontSize: 14}}>
              {`Finished · ${finished.length}`}
            </Text>
          </Pressable>
          {open &&
            finished.map(c => {
              const p = projects.find(x => x.id === c.project_id);
              return (
                <FinishedRow
                  key={`${c.project_id}/${c.slug}`}
                  competition={c}
                  project={p?.name ?? c.project_name ?? ''}
                  avatar={p ? <ProjectIcon project={p} size={40} /> : undefined}
                  onPress={() => onOpen(c)}
                />
              );
            })}
        </View>
      )}
        </>
      )}
    </ScrollView>
  );
}

/** How a finished competition came out, in a line. */
export function finishedResult(c: CompetitionSummary): string {
  const top = c.top;
  if (c.status === 'failed') return top ? `Failed · best ${top.label} ${fmtScore(top.score)}` : 'Failed';
  if (c.status === 'ended') return top ? `${endedLine(c)} · best ${top.label} ${fmtScore(top.score)}` : endedLine(c);
  if (!top) return c.status === 'stopped' ? 'Stopped before any scores' : 'No scores';
  const won = c.status === 'done' && c.winner && c.winner === top.label;
  const reached = c.target == null || top.score >= c.target;
  if (won && reached) return `Winner: ${[top.label, top.model].filter(Boolean).join(' · ')} · ${fmtScore(top.score)}`;
  const best = `Best ${top.label} ${fmtScore(top.score)}`;
  if (c.status === 'stopped') return `Stopped · ${best}`;
  return reached ? best : `${best} · target not reached`;
}

/** "Dec 6", or "today 9:14 PM": when it ended (its last change). */
function endedAt(c: CompetitionSummary): string {
  const s = seconds(c.updated ?? null);
  if (!s) return '';
  const d = new Date(s * 1000);
  return new Date().toDateString() === d.toDateString()
    ? `today ${d.toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit'})}`
    : d.toLocaleDateString(undefined, {day: 'numeric', month: 'short'});
}

function FinishedRow({competition: c, project, avatar, onPress}: {competition: CompetitionSummary; project: string; avatar?: React.ReactNode; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Finished competition ${c.title}`}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingVertical: 8, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      {avatar}
      <View style={{flex: 1, marginLeft: avatar ? 10 : 0}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '500'}}>
            {c.title}
          </Text>
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.faint, fontSize: 12}}>
            {endedAt(c)}
          </Text>
        </View>
        <Text numberOfLines={1} style={{color: c.status === 'done' && c.winner ? t.ok : t.muted, fontSize: 13, marginTop: 2}}>
          {[project || null, finishedResult(c)].filter(Boolean).join(' · ')}
        </Text>
      </View>
    </Pressable>
  );
}

/** The tab's subtitle: how many are running, and how many otherwise still going. */
export function activeLine(list: CompetitionSummary[] | null): string | undefined {
  if (!list) return undefined;
  const running = list.filter(c => c.status === 'running' || c.status === 'judging' || c.status === 'awaiting_judge').length;
  const other = list.length - running;
  if (!list.length) return 'None running';
  return [running ? `${running} running` : null, other ? `${other} being set up` : null].filter(Boolean).join(' · ');
}
