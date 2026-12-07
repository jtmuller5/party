import React, {useCallback, useEffect, useRef, useState} from 'react';
import {AppState, Platform, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {
  CompetitorRound,
  Step,
  competitionsApi,
  fmtScore,
  isLive,
  pulse,
  seconds,
  stateText,
} from '../api/competitions';
import {MessageSquarePlus} from 'lucide-react-native';

import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {FeedbackSheet, useFeedback} from './Feedback';
import {PostList, useBoard} from './Board';
import {ImageGrid, Section, Verdict} from './parts';

const STEPS_SHOWN = 25;
const MONO = Platform.OS === 'android' ? 'monospace' : 'Menlo';

const clock = (ts: string | null) => {
  const s = seconds(ts);
  return s ? new Date(s * 1000).toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit'}) : '';
};

/** "3m ago" from epoch seconds. */
function ago(s: number): string {
  const d = Date.now() / 1000 - s;
  if (d < 60) return 'just now';
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`;
  return `${Math.floor(d / 86400)}d ago`;
}

/**
 * ONE COMPETITOR, ONE ROUND (2026-12-06: "Am I not able to see what they are doing during
 * the round?"): what its agent is doing, newest first, read from its live log; the
 * self-check images it made along the way ("Work in progress"); and once judged, the
 * verdict and evidence. The round can be switched; the current one polls every 4 s while
 * it is being built.
 */
export default function CompetitorScreen({
  projectId,
  slug,
  label,
  model,
  title,
  rounds,
  round: first,
  models = {},
}: {
  projectId: string;
  slug: string;
  label: string;
  model?: string;
  /** The competition's title, for the images' pages. */
  title: string;
  rounds: number[];
  round: number;
  /** label → model, for the feedback's To picker. */
  models?: Record<string, string>;
}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const [round, setRound] = useState(first);
  const [d, setD] = useState<CompetitorRound | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [all, setAll] = useState(false);
  const [writing, setWriting] = useState(false);
  const feedback = useFeedback(projectId, slug);
  const board = useBoard(projectId, slug);
  const boardLoad = board.load;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    let fast = false;
    try {
      const got = await competitionsApi.round(projectId, slug, round, label);
      if (got.round !== round) return;
      setD(got);
      boardLoad();
      fast = got.current && isLive(got.status) && got.state !== 'scored';
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
    timer.current = setTimeout(load, fast ? 4000 : 30000);
  }, [projectId, slug, round, label, boardLoad]);

  useEffect(() => {
    setD(null);
    setAll(false);
    load();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  useEffect(() => {
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') load();
    });
    return () => sub.remove();
  }, [load]);

  const shown = d && d.round === round ? d : null;
  const a = shown?.activity;
  const live = shown && shown.current && isLive(shown.status) && shown.state !== 'scored';
  const beat = a?.exists ? pulse(a.updated_at, a.finished) : null;
  const subtitle = [`round ${round}`, shown ? stateText(shown) : null, live ? beat : null].filter(Boolean).join(' · ');
  const steps = a?.steps ?? [];

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={[label, shown?.model || model].filter(Boolean).join(' · ')}
        subtitle={subtitle}
        actions={<IconAction icon={MessageSquarePlus} label={`Message ${label}`} onPress={() => setWriting(true)} />}
      />
      {rounds.length > 1 && (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{flexGrow: 0, flexShrink: 0}} contentContainerStyle={{paddingHorizontal: 12, paddingVertical: 8, gap: 8}}>
          {rounds.map(r => (
            <Pressable
              key={r}
              accessibilityRole="radio"
              accessibilityState={{selected: r === round}}
              accessibilityLabel={`Round ${r}`}
              onPress={() => setRound(r)}
              style={{
                paddingHorizontal: 14,
                paddingVertical: 6,
                borderRadius: 16,
                backgroundColor: r === round ? t.accent : t.surfaceHigh,
              }}>
              <Text numberOfLines={1} style={{color: r === round ? t.onAccent : t.text, fontWeight: '600', fontSize: 13}}>
                {`Round ${r}`}
              </Text>
            </Pressable>
          ))}
        </ScrollView>
      )}
      {!shown ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView
          contentContainerStyle={{padding: 16, paddingTop: 8, paddingBottom: insets.bottom + 32}}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                await load();
                setRefreshing(false);
              }}
            />
          }>
          {!!error && <Text style={{color: t.error, paddingBottom: 8}}>{error}</Text>}
          <Section text="Activity" />
          {!a?.exists ? (
            <Text style={{color: t.faint, fontSize: 13, marginBottom: 8}}>
              {shown.state === 'waiting' ? 'Not started in this round.' : 'No activity log for this round.'}
            </Text>
          ) : (
            <>
              <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, marginBottom: 8}}>
                {[
                  `${a.turns} ${a.turns === 1 ? 'turn' : 'turns'}`,
                  `${a.tool_calls} tool ${a.tool_calls === 1 ? 'call' : 'calls'}`,
                  a.last_step_at ? `last step ${ago(seconds(a.last_step_at))}` : null,
                  a.partial ? 'counts from the end of a long log' : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </Text>
              {live && beat && (
                <Text numberOfLines={1} style={{color: beat === 'working…' ? t.accent : t.warn, fontSize: 13, fontWeight: '600', marginBottom: 8}}>
                  {beat === 'working…' ? 'Working…' : `${beat[0].toUpperCase()}${beat.slice(1)}`}
                </Text>
              )}
              {steps.length === 0 && <Text style={{color: t.faint, fontSize: 13}}>Nothing yet.</Text>}
              {(all ? steps : steps.slice(0, STEPS_SHOWN)).map((s, i) => (
                <StepRow key={`${i}-${s.ts}`} step={s} />
              ))}
              {steps.length > STEPS_SHOWN && (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={all ? 'Show fewer steps' : `Show all ${steps.length} steps`}
                  onPress={() => setAll(x => !x)}
                  style={{paddingVertical: 10}}>
                  <Text style={{color: t.accent, fontWeight: '600'}}>{all ? 'Show fewer' : `Show all ${steps.length}`}</Text>
                </Pressable>
              )}
            </>
          )}

          {shown.selfcheck.length > 0 && (
            <>
              <Section text={`Work in progress · ${shown.selfcheck.length}`} />
              <ImageGrid projectId={projectId} slug={slug} paths={shown.selfcheck} title={`${label} · self-check · ${title}`} />
            </>
          )}

          {shown.verdict ? (
            <>
              <Section text={shown.verdict.dq ? 'Judged · disqualified' : `Judged · ${fmtScore(shown.verdict.score)} / 10`} />
              <Verdict
                projectId={projectId}
                slug={slug}
                entry={shown.verdict}
                evidence={shown.evidence.length ? shown.evidence : shown.verdict.evidence ?? []}
                title={title}
              />
            </>
          ) : shown.evidence.length > 0 ? (
            <>
              <Section text={`Evidence · ${shown.evidence.length}`} />
              <ImageGrid projectId={projectId} slug={slug} paths={shown.evidence} title={`${label} · ${title}`} />
            </>
          ) : null}

          {/* Its posts on the findings board, every round, and what they earned it. */}
          {(() => {
            const mine = (board.board?.posts ?? []).filter(x => x.author === label);
            const n = board.board?.contribution?.[label] ?? 0;
            if (!board.board || (!mine.length && !n)) return null;
            return (
              <>
                <Section text={`Board posts · ${mine.length}`} />
                <Text numberOfLines={2} style={{color: n ? t.ok : t.muted, fontSize: 13, marginBottom: 4}}>
                  {`Contribution: ${n} confirmed ${n === 1 ? 'use' : 'uses'} of its posts by others`}
                </Text>
                <PostList posts={mine} models={models} onLike={board.toggle} empty="" />
              </>
            );
          })()}
        </ScrollView>
      )}
      <FeedbackSheet
        open={writing}
        onClose={() => setWriting(false)}
        projectId={projectId}
        slug={slug}
        targets={feedback.targets.includes(label) ? feedback.targets : [...feedback.targets, label]}
        models={{...models, ...(shown?.model || model ? {[label]: (shown?.model || model)!} : {})}}
        to={label}
        onSent={feedback.load}
      />
    </View>
  );
}

/** One step of the agent's work: what it said, a tool call, a tool's answer, its final reply. */
export function StepRow({step: s}: {step: Step}) {
  const t = useTheme();
  const head =
    s.kind === 'tool' ? s.tool ?? 'Tool' : s.kind === 'result' ? `${s.tool ? `${s.tool} ` : ''}result` : s.kind === 'final' ? 'Final reply' : 'Said';
  const color = s.error ? t.error : s.kind === 'tool' ? t.accent : s.kind === 'final' ? t.ok : t.muted;
  return (
    <View
      style={{
        paddingVertical: 6,
        paddingLeft: s.kind === 'result' ? 12 : 0,
        borderLeftWidth: s.kind === 'result' ? 2 : 0,
        borderLeftColor: t.line,
        marginBottom: 2,
      }}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Text numberOfLines={1} style={{flex: 1, color, fontSize: 12, fontWeight: '700'}}>
          {s.sub ? `${head} · subagent` : head}
        </Text>
        <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.faint, fontSize: 11}}>
          {clock(s.ts)}
        </Text>
      </View>
      <Text
        numberOfLines={s.kind === 'text' || s.kind === 'final' ? 8 : s.kind === 'tool' ? 3 : 4}
        style={{
          color: s.kind === 'result' ? t.muted : t.text,
          fontSize: s.kind === 'tool' || s.kind === 'result' ? 13 : 14,
          lineHeight: s.kind === 'tool' || s.kind === 'result' ? 18 : 20,
          fontFamily: s.kind === 'tool' ? MONO : undefined,
          marginTop: 1,
        }}>
        {s.text}
      </Text>
    </View>
  );
}
