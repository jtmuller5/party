import React, {memo, useCallback, useEffect, useRef, useState} from 'react';
import {AppState, FlatList, Platform, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {MessageSquarePlus, Settings as SettingsIcon} from 'lucide-react-native';

import {errorText} from '../api/client';
import {CompetitorRound, JudgeProgress, Step, competitionsApi, feedText, fmtScore, isLive, pickText, pulse, seconds, stateText} from '../api/competitions';
import {ErrorNote, Header, IconAction, Loading, Md} from '../components/ui';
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
  batch,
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
  /** Rolling rounds: the judging batch a judge's page is for. */
  batch?: number;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [round, setRound] = useState(first);
  const [d, setD] = useState<CompetitorRound | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [count, setCount] = useState(STEPS_PAGE);
  // The activity tile: closed by default, and closed again on another round. A judge's page
  // is its activity, so it opens there.
  const [stepsOpen, setStepsOpen] = useState(judge);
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
        ? await competitionsApi.judge(projectId, slug, round, label, STEPS_FETCHED, batch)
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
      const scoring = got.current && (got.status === 'judging' || got.state === 'judging') && got.state !== 'scored' && !(judge && got.activity.finished);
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
  }, [projectId, slug, round, label, boardLoad, judge, batch]);

  useEffect(() => {
    setD(null);
    seen.current = '';
    setCount(STEPS_PAGE);
    setStepsOpen(judge);
    load();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load, judge]);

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

  // The round's own story, top to bottom (2026-12-06: "move the judge feed back on top"):
  // the verdict, the final reply, then every other step in one tile, closed by default.
  const finalText = shown?.submission?.trim() || steps.find(x => x.kind === 'final')?.text || '';
  const building = !!live && shown?.state === 'building';
  const counts = a?.exists
    ? [`${a.turns} ${a.turns === 1 ? 'turn' : 'turns'}`, `${a.tool_calls} tool ${a.tool_calls === 1 ? 'call' : 'calls'}`].join(' · ')
    : '';
  const latest = steps.find(x => x.kind !== 'result') ?? steps[0];
  const openJudge = (name: string) =>
    nav.push(`judge-${slug}-${name}-${round}`, () => (
      <CompetitorScreen projectId={projectId} slug={slug} label={name} title={title} rounds={rounds} round={round} models={models} judge />
    ));

  const header = shown ? (
    <View style={{paddingTop: 8}}>
      {!!error && <Text style={{color: t.error, paddingBottom: 8}}>{error}</Text>}
      {!judge && (
        <>
          {/* 1. The judge's verdict, or how judging is going, or that it has not come yet. */}
          {shown.verdict ? (
            <>
              <Section text={shown.verdict.dq ? 'Judged · disqualified' : `Judged · ${fmtScore(shown.verdict.score)} / 10`} />
              <Verdict projectId={projectId} slug={slug} entry={shown.verdict} evidence={[]} title={title} showEvidence={false} />
            </>
          ) : judged?.length ? (
            <>
              <Section text="Being judged" />
              {judged.map(j => (
                <Pressable
                  key={j.name}
                  accessibilityRole="button"
                  accessibilityLabel={`${j.name}'s activity`}
                  onPress={() => openJudge(j.name)}
                  style={{paddingVertical: 4, marginBottom: 6}}>
                  <Text numberOfLines={3} style={{color: t.accent, fontSize: 13, fontWeight: '600'}}>
                    {`Being judged: ${j.name} has looked at ${j.seen} of its ${j.total} images · see its activity`}
                  </Text>
                </Pressable>
              ))}
            </>
          ) : (
            <Text style={{color: t.faint, fontSize: 13, marginBottom: 8}}>
              {shown.state === 'waiting' ? 'Not started in this round.' : 'Not judged yet.'}
            </Text>
          )}

          {/* 2. The final reply; while it builds, how it is doing instead. */}
          {building ? (
            <>
              <Section text="Building" />
              <Text numberOfLines={2} style={{color: beat === 'working…' ? t.accent : t.warn, fontSize: 13, fontWeight: '600', marginBottom: 8}}>
                {[beat === 'working…' ? 'Working…' : beat ? `${beat[0].toUpperCase()}${beat.slice(1)}` : null, counts || null].filter(Boolean).join(' · ')}
              </Text>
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
            </>
          ) : finalText ? (
            <>
              <Section text="Final reply" />
              <FinalReply text={finalText} />
            </>
          ) : null}
          {!shown.benched && (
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
        </>
      )}
      {judge && shown.progress && shown.progress.total > 0 && (
        <Text numberOfLines={3} style={{color: t.muted, fontSize: 13, marginBottom: 8}}>
          {`Screenshots opened: ${shown.progress.seen} of ${shown.progress.total} · ${shown.progress.entries.map(e => `${e.label} ${e.seen}/${e.total}`).join(' · ')}`}
        </Text>
      )}

      {/* 3. Every other step, in one tile. */}
      {!a?.exists ? (
        <Text style={{color: t.faint, fontSize: 13, marginVertical: 8}}>No activity log for this round.</Text>
      ) : (
        <Pressable
          accessibilityRole="button"
          accessibilityState={{expanded: stepsOpen}}
          accessibilityLabel={stepsOpen ? 'Hide the activity' : 'Show the activity'}
          onPress={() => setStepsOpen(o => !o)}
          style={({pressed}) => ({
            backgroundColor: pressed ? t.surfaceHigh : t.surface,
            borderRadius: 12,
            borderWidth: 1,
            borderColor: t.line,
            padding: 12,
            marginTop: 8,
            marginBottom: stepsOpen ? 4 : 8,
          })}>
          <View style={{flexDirection: 'row', alignItems: 'center'}}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '700'}}>
              {`Activity · ${counts}`}
            </Text>
            <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.accent, fontSize: 13, fontWeight: '600'}}>
              {stepsOpen ? 'Hide' : 'Show'}
            </Text>
          </View>
          {!stepsOpen && building && latest && (
            <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginTop: 4}}>
              {`${latest.kind === 'tool' ? latest.tool ?? 'Tool' : latest.kind === 'text' ? 'Said' : 'Final reply'}: ${latest.text}`}
            </Text>
          )}
          {a.last_step_at && (
            <Text numberOfLines={1} style={{color: t.faint, fontSize: 11, marginTop: 2}}>
              {[`last step ${ago(seconds(a.last_step_at))}`, a.partial ? 'counts from the end of a long log' : null].filter(Boolean).join(' · ')}
            </Text>
          )}
        </Pressable>
      )}
    </View>
  ) : null;

  const mine = (board.board?.posts ?? []).filter(x => x.author === label);
  const contribution = board.board?.contribution?.[label] ?? 0;
  const evidence = shown ? (shown.evidence.length ? shown.evidence : shown.verdict?.evidence ?? []) : [];
  const footer = shown ? (
    <View>
      {stepsOpen && steps.length > count && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Show older steps, ${steps.length - count} more`}
          onPress={() => setCount(c => c + STEPS_PAGE)}
          style={{paddingVertical: 10}}>
          <Text style={{color: t.accent, fontWeight: '600'}}>{`Show older (${steps.length - count} more)`}</Text>
        </Pressable>
      )}
      {/* 4. What it made, then what it posted. */}
      {shown.selfcheck.length > 0 && (
        <>
          <Section text={`Work in progress · ${shown.selfcheck.length}`} />
          <ImageGrid projectId={projectId} slug={slug} paths={shown.selfcheck} title={`${label} · self-check · ${title}`} />
        </>
      )}
      {evidence.length > 0 && (
        <>
          <Section text={`Evidence · ${evidence.length}`} />
          <ImageGrid projectId={projectId} slug={slug} paths={evidence} title={`${label} · ${title}`} />
        </>
      )}
      {/* The board category it reads this build besides universal. */}
      {!judge && !!pickText(board.board?.picks?.[label]) && (
        <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, marginTop: 12}}>
          {`Findings board: ${pickText(board.board?.picks?.[label])} (round ${board.board!.picks![label].round})`}
        </Text>
      )}
      {/* Feed mode: how many posts the feed routed to it, and how many were urgent. */}
      {!judge && !!feedText(board.board?.feed?.[label]) && (
        <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 12}}>
          {feedText(board.board?.feed?.[label])}
        </Text>
      )}
      {/* Its private lab notebook (kept across rounds), closed by default. */}
      {!judge && !!shown.notes?.trim() && <Notebook text={shown.notes} />}
      {/* Its posts on the findings board, every round, and what they earned it. */}
      {!!board.board && (mine.length > 0 || contribution > 0) && (
        <>
          <Section text={`Board posts · ${mine.length}`} />
          <Text numberOfLines={2} style={{color: contribution ? t.ok : t.muted, fontSize: 13, marginBottom: 4}}>
            {`Contribution: its posts were used ${contribution} ${contribution === 1 ? 'time' : 'times'} by others`}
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
          data={stepsOpen ? visible : []}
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
const CLAMP: Record<Step['kind'], number> = {final: 8, text: 3, tool: 3, result: 3, raw: 3};

/** One step of the agent's work: what it said, a tool call, a tool's answer, its final reply.
 * Clamped to a few lines; a tap shows all of it. */
export const StepRow = memo(function StepRow({step: s, compact}: {step: Step; compact?: boolean}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const head =
    s.kind === 'tool'
      ? s.tool ?? 'Tool'
      : s.kind === 'result'
      ? `${s.tool ? `${s.tool} ` : ''}result`
      : s.kind === 'final'
      ? 'Final reply'
      : s.kind === 'raw'
      ? 'Output'
      : 'Said';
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
      {/* What the agent said, opened: Markdown. Clipped, or a tool's call or answer: plain. */}
      {open && !compact && (s.kind === 'text' || s.kind === 'final') ? (
        <View style={{marginTop: 1}}>
          <Md text={s.text} />
        </View>
      ) : (
        <Text
          numberOfLines={compact ? 1 : open ? undefined : CLAMP[s.kind] ?? 3}
          style={{
            color: s.kind === 'result' ? t.muted : t.text,
            fontSize: compact ? 12 : s.kind === 'tool' || s.kind === 'result' ? 13 : 14,
            lineHeight: s.kind === 'tool' || s.kind === 'result' ? 18 : 20,
            fontFamily: s.kind === 'tool' || s.kind === 'raw' ? MONO : undefined,
            marginTop: 1,
          }}>
          {s.kind === 'text' || s.kind === 'final' ? plainMarkdown(s.text) : s.text}
        </Text>
      )}
    </Pressable>
  );
});

/** One judge's progress through one entry's screenshots. */
function progressFor(name: string, p: JudgeProgress, label: string) {
  const e = p.entries.find(x => x.label === label);
  return {name, seen: e?.seen ?? 0, total: e?.total ?? 0};
}

/** A competitor's final reply, as Markdown (2026-12-07: "add markdown formatting in the app for
 * the agent messages"): about eight lines high until tapped. Markdown has no line clamp, so the
 * closed reply is cut by height, with "Show all" when there is more. */
const FINAL_CLOSED_HEIGHT = 168;

function FinalReply({text}: {text: string}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const [height, setHeight] = useState(0);
  const more = height > FINAL_CLOSED_HEIGHT;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={open ? 'Final reply, shown in full' : 'Final reply'} onPress={() => setOpen(o => !o)}>
      <View style={{maxHeight: open ? undefined : FINAL_CLOSED_HEIGHT, overflow: 'hidden'}}>
        <View onLayout={e => setHeight(e.nativeEvent.layout.height)}>
          <Md text={text} />
        </View>
      </View>
      {more && (
        <Text numberOfLines={1} style={{color: t.accent, fontSize: 13, fontWeight: '600', marginTop: 2, marginBottom: 8}}>
          {open ? 'Show less' : 'Show all'}
        </Text>
      )}
    </Pressable>
  );
}

/** A competitor's lab notebook (notes/<label>.md: what it tried, its numbers, what failed and
 * what is next, private to it and kept across rounds), as one tile closed by default. */
export function Notebook({text}: {text: string}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const lines = text.trim().split('\n').length;
  return (
    <View
      style={{
        backgroundColor: t.surface,
        borderRadius: 12,
        borderWidth: 1,
        borderColor: t.line,
        padding: 12,
        marginTop: 12,
        marginBottom: 8,
      }}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{expanded: open}}
        accessibilityLabel={open ? 'Hide the lab notebook' : 'Show the lab notebook'}
        onPress={() => setOpen(o => !o)}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '700'}}>
            {`Lab notebook · ${lines} ${lines === 1 ? 'line' : 'lines'}`}
          </Text>
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.accent, fontSize: 13, fontWeight: '600'}}>
            {open ? 'Hide' : 'Show'}
          </Text>
        </View>
      </Pressable>
      {open && (
        <View style={{marginTop: 6}}>
          <Md text={text} />
        </View>
      )}
    </View>
  );
}

/** A clipped step's text without Markdown's markers, which read as noise until it is opened. */
export function plainMarkdown(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/__(.+?)__/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/^\s*[-*]\s+/gm, '• ');
}
