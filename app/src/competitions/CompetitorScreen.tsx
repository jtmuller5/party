import React, {memo, useCallback, useEffect, useRef, useState} from 'react';
import {AppState, FlatList, Platform, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {MessageSquarePlus, Settings as SettingsIcon} from 'lucide-react-native';

import {errorText} from '../api/client';
import {CompetitorRound, JudgeProgress, Step, competitionsApi, fmtScore, isLive, pulse, seconds, stateText} from '../api/competitions';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {PostList, useBoard} from './Board';
import {FeedbackSheet, useFeedback} from './Feedback';
import {ImageGrid, Section, Verdict} from './parts';
import {CompetitorSettingsScreen} from './Settings';
import {confirmBail, confirmStartFrom} from './actions';
import {useNav} from '../nav';

/** Steps drawn at first, and how many more each "Show older" adds. */
export const STEPS_PAGE = 60;
/** Asked of the server: enough for a few pages of a long run. */
const STEPS_FETCHED = 300;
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

/** The fields whose change is worth drawing again: a poll that brings nothing new draws nothing. */
const signature = (d: CompetitorRound) =>
  [d.state, d.activity.size, d.activity.finished, d.selfcheck.length, d.evidence.length, d.verdict?.score ?? '', d.status].join('|');

/** Steps the page already has keep their objects, so their rows are not drawn again. */
function keepSteps(prev: Step[] | undefined, next: Step[]): Step[] {
  if (!prev?.length) return next;
  const old = new Map(prev.map(s => [s.n, s]));
  return next.map(s => old.get(s.n) ?? s);
}

/**
 * ONE COMPETITOR, ONE ROUND (2026-12-06: "Am I not able to see what they are doing during
 * the round?"): what its agent is doing, newest first, read from its live log; the
 * self-check images it made along the way ("Work in progress"); and once judged, the
 * verdict and evidence. The round can be switched.
 *
 * KEPT LIGHT FOR A SLOW PHONE (2026-12-06: "super laggy" on a finished run of 185 steps and
 * 32 screenshots, 100% janky frames on the test phone): the steps are a virtualized list,
 * the newest 60 until Show older, each row memoized and clamped to a few lines; the grids
 * load server-made thumbnails; and a finished run is not polled.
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
  judge = false,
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
  /** A judge's page: `label` is the judge's name, its feed and its way through the evidence. */
  judge?: boolean;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [round, setRound] = useState(first);
  const [d, setD] = useState<CompetitorRound | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [count, setCount] = useState(STEPS_PAGE);
  const [writing, setWriting] = useState(false);
  const feedback = useFeedback(projectId, slug);
  const board = useBoard(projectId, slug);
  const boardLoad = board.load;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const seen = useRef('');
  // While this competitor's round is judged: how far each judge is through its screenshots.
  const [judged, setJudged] = useState<{name: string; seen: number; total: number}[] | null>(null);

  const load = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    let next: number | null = null;
    try {
      const got = judge
        ? await competitionsApi.judge(projectId, slug, round, label, STEPS_FETCHED)
        : await competitionsApi.round(projectId, slug, round, label, STEPS_FETCHED);
      if (got.round !== round) return;
      const sig = signature(got);
      if (sig !== seen.current) {
        seen.current = sig;
        setD(prev => ({...got, activity: {...got.activity, steps: keepSteps(prev?.round === round ? prev.activity.steps : undefined, got.activity.steps)}}));
        boardLoad();
      }
      // Its agent at work: every 4 s. Its run finished (or a past round): never; pull down, a
      // round chip or coming back to the app loads it again.
      const building = got.current && isLive(got.status) && (got.state === 'building' || got.state === 'waiting') && !got.activity.finished;
      const scoring = got.current && got.status === 'judging' && got.state !== 'scored' && !(judge && got.activity.finished);
      if (!judge && scoring) {
        try {
          const j = await competitionsApi.judging(projectId, slug, round);
          setJudged(j.active ? j.judges.filter(x => x.exists).map(x => progressFor(x.name, x.progress, label)) : null);
        } catch {
          setJudged(null);
        }
      } else if (!judge) {
        setJudged(null);
      }
      next = building || scoring ? 4000 : null;
      setError(null);
    } catch (e) {
      setError(errorText(e));
      next = 30000;
    }
    if (next) timer.current = setTimeout(load, next);
  }, [projectId, slug, round, label, boardLoad, judge]);

  useEffect(() => {
    setD(null);
    seen.current = '';
    setCount(STEPS_PAGE);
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
  const visible = steps.slice(0, count);

  const header = shown ? (
    <View style={{paddingTop: 8}}>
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
          {!!judged?.length && (
            <Text numberOfLines={3} style={{color: t.accent, fontSize: 13, fontWeight: '600', marginBottom: 8}}>
              {`Being judged: ${judged.map(j => `${j.name} has looked at ${j.seen} of its ${j.total} images`).join('; ')}`}
            </Text>
          )}
          {judge && shown.progress && shown.progress.total > 0 && (
            <Text numberOfLines={3} style={{color: t.muted, fontSize: 13, marginBottom: 8}}>
              {`Screenshots opened: ${shown.progress.seen} of ${shown.progress.total} · ${shown.progress.entries.map(e => `${e.label} ${e.seen}/${e.total}`).join(' · ')}`}
            </Text>
          )}
          {!judge && live && shown.state === 'building' && (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`Bail: stop ${label}'s build now`}
              onPress={() =>
                confirmBail(projectId, slug, round, label, () => {
                  seen.current = '';
                  load();
                })
              }
              style={({pressed}) => ({
                alignSelf: 'flex-start',
                flexDirection: 'row',
                alignItems: 'center',
                paddingHorizontal: 14,
                paddingVertical: 7,
                borderRadius: 16,
                borderWidth: 1,
                borderColor: t.error,
                marginBottom: 8,
                opacity: pressed ? 0.7 : 1,
              })}>
              <Text numberOfLines={1} style={{color: t.error, fontWeight: '700', fontSize: 14}}>
                Bail: hand in what it has
              </Text>
            </Pressable>
          )}
          {!judge && !shown.benched && (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`Everyone starts next round from ${label}`}
              onPress={() => confirmStartFrom(projectId, slug, label)}
              style={{paddingVertical: 6, marginBottom: 6}}>
              <Text numberOfLines={2} style={{color: t.accent, fontWeight: '600', fontSize: 13}}>
                {`Everyone starts next round from ${label}`}
              </Text>
            </Pressable>
          )}
          {live && beat && (
            <Text numberOfLines={1} style={{color: beat === 'working…' ? t.accent : t.warn, fontSize: 13, fontWeight: '600', marginBottom: 8}}>
              {beat === 'working…' ? 'Working…' : `${beat[0].toUpperCase()}${beat.slice(1)}`}
            </Text>
          )}
          {steps.length === 0 && <Text style={{color: t.faint, fontSize: 13}}>Nothing yet.</Text>}
        </>
      )}
    </View>
  ) : null;

  const mine = (board.board?.posts ?? []).filter(x => x.author === label);
  const contribution = board.board?.contribution?.[label] ?? 0;
  const footer = shown ? (
    <View>
      {steps.length > count && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Show older steps, ${steps.length - count} more`}
          onPress={() => setCount(c => c + STEPS_PAGE)}
          style={{paddingVertical: 10}}>
          <Text style={{color: t.accent, fontWeight: '600'}}>{`Show older (${steps.length - count} more)`}</Text>
        </Pressable>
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
      {!!board.board && (mine.length > 0 || contribution > 0) && (
        <>
          <Section text={`Board posts · ${mine.length}`} />
          <Text numberOfLines={2} style={{color: contribution ? t.ok : t.muted, fontSize: 13, marginBottom: 4}}>
            {`Contribution: ${contribution} confirmed ${contribution === 1 ? 'use' : 'uses'} of its posts by others`}
          </Text>
          <PostList posts={mine} models={models} onLike={board.toggle} empty="" />
        </>
      )}
    </View>
  ) : null;

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={judge ? [`Judge ${label}`, shown?.model || model].filter(Boolean).join(' · ') : [label, shown?.model || model].filter(Boolean).join(' · ')}
        subtitle={subtitle}
        actions={
          <>
            {!judge && (
              <IconAction
                icon={SettingsIcon}
                label="Settings"
                onPress={() =>
                  nav.push(`competitor-settings-${label}`, () => (
                    <CompetitorSettingsScreen
                      projectId={projectId}
                      slug={slug}
                      label={label}
                      onSaved={() => {
                        seen.current = '';
                        load();
                      }}
                    />
                  ))
                }
              />
            )}
            <IconAction icon={MessageSquarePlus} label={judge ? 'Message the judge' : `Message ${label}`} onPress={() => setWriting(true)} />
          </>
        }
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
              style={{paddingHorizontal: 14, paddingVertical: 6, borderRadius: 16, backgroundColor: r === round ? t.accent : t.surfaceHigh}}>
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
        <FlatList
          data={visible}
          keyExtractor={s => String(s.n ?? `${s.ts}-${s.kind}`)}
          renderItem={renderStep}
          ListHeaderComponent={header}
          ListFooterComponent={footer}
          initialNumToRender={12}
          maxToRenderPerBatch={10}
          windowSize={7}
          removeClippedSubviews={Platform.OS === 'android'}
          contentContainerStyle={{paddingHorizontal: 16, paddingBottom: insets.bottom + 32}}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                seen.current = '';
                await load();
                setRefreshing(false);
              }}
            />
          }
        />
      )}
      <FeedbackSheet
        open={writing}
        onClose={() => setWriting(false)}
        projectId={projectId}
        slug={slug}
        targets={judge || feedback.targets.includes(label) ? feedback.targets : [...feedback.targets, label]}
        models={{...models, ...(shown?.model || model ? {[label]: (shown?.model || model)!} : {})}}
        to={judge ? 'judge' : label}
        onSent={feedback.load}
      />
    </View>
  );
}

const renderStep = ({item}: {item: Step}) => <StepRow step={item} />;

/** How many lines a step shows until tapped: its final reply more than the rest. */
const CLAMP: Record<Step['kind'], number> = {final: 8, text: 3, tool: 3, result: 3};

/** One step of the agent's work: what it said, a tool call, a tool's answer, its final reply.
 * Clamped to a few lines; a tap shows all of it. */
export const StepRow = memo(function StepRow({step: s, compact}: {step: Step; compact?: boolean}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const head =
    s.kind === 'tool' ? s.tool ?? 'Tool' : s.kind === 'result' ? `${s.tool ? `${s.tool} ` : ''}result` : s.kind === 'final' ? 'Final reply' : 'Said';
  const color = s.error ? t.error : s.kind === 'tool' ? t.accent : s.kind === 'final' ? t.ok : t.muted;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${head}${open ? ', shown in full' : ''}`}
      onPress={() => setOpen(o => !o)}
      style={{
        paddingVertical: compact ? 2 : 6,
        paddingLeft: s.kind === 'result' ? (compact ? 8 : 12) : 0,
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
        numberOfLines={compact ? 1 : open ? undefined : CLAMP[s.kind] ?? 3}
        style={{
          color: s.kind === 'result' ? t.muted : t.text,
          fontSize: compact ? 12 : s.kind === 'tool' || s.kind === 'result' ? 13 : 14,
          lineHeight: s.kind === 'tool' || s.kind === 'result' ? 18 : 20,
          fontFamily: s.kind === 'tool' ? MONO : undefined,
          marginTop: 1,
        }}>
        {s.text}
      </Text>
    </Pressable>
  );
});

/** One judge's progress through one entry's screenshots. */
function progressFor(name: string, p: JudgeProgress, label: string) {
  const e = p.entries.find(x => x.label === label);
  return {name, seen: e?.seen ?? 0, total: e?.total ?? 0};
}
