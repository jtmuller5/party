import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Alert, AppState, Pressable, RefreshControl, ScrollView, Text, TextInput, View} from 'react-native';
import Clipboard from '@react-native-clipboard/clipboard';
import {toast} from '../components/Toast';
import {CirclePlus, Download, EllipsisVertical, Hand, Play, Rocket, MessageSquare, Settings as SettingsIcon, UserMinus, UserPlus, Users, FileText, ListChecks, MessageSquarePlus, OctagonPause, OctagonX, Compass} from 'lucide-react-native';

import {errorText} from '../api/client';
import {
  Competition,
  CompetitionEvent,
  Entry,
  Live,
  competitionsApi,
  fmtDelta,
  fmtScore,
  eventSentence,
  eventsByRound,
  isLive,
  pickText,
  pulse,
  resultLine,
  shortResult,
  seconds,
  stateText,
  statusLine,
  endedLine,
  Research,
} from '../api/competitions';
import {ErrorNote, Header, IconAction, Loading, Md} from '../components/ui';
import {Sheet, SheetRow} from '../components/Sheet';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import CompetitorScreen from './CompetitorScreen';
import HumanJudgingScreen from './HumanJudging';
import {FeedbackSheet, NotesList, useFeedback} from './Feedback';
import {BoardViewSheet, PostList, Sort, filterPosts, sortPosts, useBoard} from './Board';
import {JudgingPanel} from './Judging';
import {BracketView} from './Bracket';
import {ArenaView} from './Arena';
import {AllTimeTable, StartSeasonCard, seasonStarting} from './Seasons';
import {AddCompetitorSheet, joinLine} from './Roster';
import {CompetitionSettingsSheet, CompetitorSettingsScreen} from './Settings';
import {confirmBail, confirmEnd, confirmStartFrom, downloadTraces, setBenched} from './actions';
import {Bar, Section} from './parts';

const EVENTS_SHOWN = 8;

/** "5:02 PM" today, "Dec 5, 5:02 PM" before. */
const clockOf = (v: CompetitionEvent['ts']) => {
  const s = seconds(v ?? null);
  if (!s) return '';
  const d = new Date(s * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? d.toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit'})
    : d.toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
};


/**
 * A COMPETITION'S BOARD (Kaggle's leaderboard): its status in the app bar's subtitle
 * ("round 2/3 · running"), the entries ranked best first (a tap opens one: axes, nudges,
 * evidence), the scores round by round, and what happened, newest first. The brief and the
 * rubric are behind the app bar's one action. Polls every 4 s while it runs or is judged.
 */
export default function CompetitionScreen({projectId, slug, title}: {projectId: string; slug: string; title: string}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [c, setC] = useState<Competition | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  // The ⋮ menu and the brief/rubric sheet are two sheets with their own state: sharing one
  // drew the rubric for a frame while a dismissed menu slid away (2026-12-06).
  const [menu, setMenu] = useState(false);
  const [doc, setDoc] = useState<null | 'brief' | 'rubric' | 'research'>(null);
  const [adding, setAdding] = useState(false);
  const [setting, setSetting] = useState(false);
  // A board row's long-press menu: everything one can do to that competitor (2026-12-06).
  const [rowMenu, setRowMenu] = useState<string | null>(null);
  const shownRow = useLast(rowMenu);
  const [writeTo, setWriteTo] = useState<string | undefined>(undefined);
  const shownDoc = useLast(doc);
  const menuTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (menuTimer.current) clearTimeout(menuTimer.current);
  }, []);
  /** Close the menu, then open the brief or rubric once it is gone. */
  const openDoc = (d: 'brief' | 'rubric' | 'research') => afterMenu(() => setDoc(d));
  const afterMenu = (f: () => void) => {
    setMenu(false);
    if (menuTimer.current) clearTimeout(menuTimer.current);
    menuTimer.current = setTimeout(f, SHEET_CLOSE_MS);
  };
  const [allEvents, setAllEvents] = useState(false);
  const [writing, setWriting] = useState(false);
  const feedback = useFeedback(projectId, slug);
  const feedbackLoad = feedback.load;
  const board = useBoard(projectId, slug);
  const boardLoad = board.load;
  const [tab, setTab] = useState<'board' | 'events' | null>(null);
  const [sort, setSort] = useState<Sort>('used');
  const [category, setCategory] = useState<string | null>(null);
  const [viewing, setViewing] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    let live = false;
    try {
      const got = await competitionsApi.get(projectId, slug);
      setC(got);
      feedbackLoad();
      boardLoad();
      live = isLive(got.status);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
    timer.current = setTimeout(load, live ? 4000 : 30000);
  }, [projectId, slug, feedbackLoad, boardLoad]);

  useEffect(() => {
    load();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  // Android holds timers in the background: coming forward reloads (as LoopScreen does).
  useEffect(() => {
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') load();
    });
    return () => sub.remove();
  }, [load]);

  const name = c?.title ?? title;
  const entries = c?.leaderboard?.entries ?? [];
  const events = c?.events ?? [];
  // Who is who: "P1 (opus)" in the sentences, wherever the roster says.
  const models: Record<string, string> = {};
  const roster = (c?.spec as {roster?: unknown} | undefined)?.roster;
  if (Array.isArray(roster)) for (const r of roster) if (r && r.label && r.model) models[String(r.label)] = String(r.model);
  for (const x of c?.live ?? []) if (x.model) models[x.label] = x.model;
  for (const e of c?.leaderboard?.entries ?? []) if (e.model && !models[e.label]) models[e.label] = e.model;
  const posts = board.board?.posts ?? [];
  const categories = board.board?.categories ?? [];
  const shownTab = tab ?? (posts.length ? 'board' : 'events');
  // Newest round first; until Show all, only the first EVENTS_SHOWN events.
  let budget = allEvents ? Infinity : EVENTS_SHOWN;
  const groups = eventsByRound(events)
    .map(g => {
      const shown = g.events.slice(0, Math.max(0, budget));
      budget -= shown.length;
      return {round: g.round, events: shown};
    })
    .filter(g => g.events.length > 0);
  const runner = c?.runner;
  const moving = !!c && (c.status === 'running' || c.status === 'judging');
  // The runner died under a running competition (a restart, a crash): say so, offer Start.
  const dead = moving && !!runner && !runner.alive;
  const runnerNote = dead ? 'runner not running' : runner?.alive && runner.stopping ? 'stopping after this round' : null;
  const startable = !!c && !runner?.alive && (dead || c.status === 'ready' || c.status === 'stopped' || c.status === 'failed');
  const [acting, setActing] = useState(false);
  // A round about to start (after Keep going or Start): shown as starting until the runner
  // writes it (or the competition stops moving).
  const [starting, setStarting] = useState<number | null>(null);
  useEffect(() => {
    if (starting === null || !c) return;
    if (c.round >= starting || (!isLive(c.status) && !acting)) setStarting(null);
  }, [c, starting, acting]);
  const isStarting = starting !== null && !!c && c.round < starting && c.status === 'running';
  const [more, setMore] = useState('1');
  const done = c?.status === 'done';
  // Ended by you (End competition): finished like done, with no winner named; Keep going resumes it.
  const isEnded = c?.status === 'ended';
  const finished = done || isEnded;
  /** Best ball by hand, pending: everyone starts the next round from this one. */
  const startFrom = (c?.spec as {start_from?: string} | undefined)?.start_from;
  const winner = done ? (c?.leaderboard?.entries ?? []).find(e => e.label === c?.winner) ?? (c?.leaderboard?.entries ?? []).find(e => !e.dq) : undefined;
  // HANDLED (2026-12-07: "After I press it once it should move to a smaller button"): once
  // this winner is being shipped, the outcome shrinks to the leaderboard's heading. A new
  // winner (after Keep going) brings the big card back.
  const shipping = c?.shipping;
  const handled = !!winner && !!shipping && shipping.label === winner.label && (shipping.sha ?? null) === (winner.sha ?? null);
  const shipIt = () =>
    act(
      async () => {
        const got = await competitionsApi.shipWinner(projectId, slug);
        openLoopChat(nav, got.chat_id, `Ship ${got.label}`);
        return got;
      },
      winner ? {shipping: {label: winner.label, sha: winner.sha ?? null, branch: winner.branch ?? null, chat: null}} : undefined,
    );
  // A finished bracket keeps going by SEASONS (Seasons.tsx): a review for everyone, then a new bracket.
  const isBracket = c?.format === 'bracket';
  const startSeason = (reviewMin: number) => c && act(() => competitionsApi.keepGoing(projectId, slug, 1, reviewMin), seasonStarting(c));
  const keepGoing = (n: number) =>
    act(
      () => competitionsApi.keepGoing(projectId, slug, n),
      {status: 'running', winner: null, max_rounds: Math.max(c?.max_rounds ?? 0, c?.round ?? 0) + n},
      (c?.round ?? 0) + 1,
    );
  /**
   * Do something to the competition and show it AT ONCE (2026-12-06: "the UI should instantly
   * update" after Keep going): `optimistic` is drawn before the request (a round about to
   * start: `startsRound`), the fresh competition the server sends back replaces it, and a
   * failure puts back what was there and says why.
   */
  const act = async (f: () => Promise<unknown>, optimistic?: Partial<Competition>, startsRound?: number) => {
    setMenu(false);
    setActing(true);
    const before = c;
    if (optimistic && c) setC({...c, ...optimistic});
    if (startsRound) setStarting(startsRound);
    try {
      const got = await f();
      const freshC = (got as {competition?: Competition} | undefined)?.competition;
      if (freshC) setC(freshC);
    } catch (e) {
      if (before) setC(before);
      setStarting(null);
      Alert.alert('Party', errorText(e));
    } finally {
      setActing(false);
      load();
    }
  };
  /** Use the competition an action brought back, else load it. */
  const apply = (x?: Competition | null) => (x ? setC(x) : load());
  const boardRound = c?.leaderboard?.round ?? 0;
  // The round being built: every competitor's state in it, above the last judged board.
  // Rolling: each competitor has its own round, so the rows show while it runs.
  const rolling = !!c?.rolling;
  const inProgress =
    !!c &&
    (c.live?.length ?? 0) > 0 &&
    (isStarting ||
      (c.format === 'bracket'
        ? // a bracket builds only in its build and review windows; the tree shows the matches
          isLive(c.status) && (c.bracket?.phase === 'building' || c.bracket?.phase === 'reviewing')
        : c.format === 'arena'
        ? // an arena too: its builds are the build and the review windows; the games show the rest
          isLive(c.status) && (c.arena?.phase === 'building' || c.arena?.phase === 'reviewing')
        : rolling
        ? c.round > 0 && isLive(c.status)
        : c.round > 0 && (!c.leaderboard || boardRound < c.round)));
  // While a round is starting, everyone is waiting for it.
  const liveRows = isStarting
    ? (c?.live ?? []).filter(x => !x.benched).map(x => ({...x, round: starting!, state: 'waiting' as const, sha: null, score: null, dq: false, since: null}))
    : c?.live ?? [];
  const liveRound = isStarting ? starting! : c?.round ?? 0;
  const rounds = c?.rounds?.length ? c.rounds : c && c.round > 0 ? Array.from({length: c.round}, (_, i) => i + 1) : [];
  const openCompetitor = (label: string, model: string | undefined, round: number) =>
    nav.push(`competitor-${slug}-${label}`, () => (
      <CompetitorScreen projectId={projectId} slug={slug} label={label} model={model} title={name} rounds={rounds} round={round} models={models} />
    ));
  const openJudge = (judgeName: string, round: number, batch?: number) =>
    nav.push(`judge-${slug}-${judgeName}-${round}${batch ? `-b${batch}` : ''}`, () => (
      <CompetitorScreen projectId={projectId} slug={slug} label={judgeName} title={name} rounds={rounds} round={round} models={models} judge batch={batch} />
    ));
  const openJudging = (round: number) =>
    nav.push(`human-${slug}-${round}`, () => <HumanJudgingScreen projectId={projectId} slug={slug} round={round} title={name} onDone={load} />);
  const judgeNames = (((c?.spec as {judges?: {name?: string}[]} | undefined)?.judges ?? []).map(j => j?.name).filter(Boolean) as string[]);
  // Rolling: an entry is its competitor's latest, with its own round.
  const openEntry = (e: Entry) => openCompetitor(e.label, e.model, (rolling ? e.round : null) || boardRound || c?.round || 1);

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={name}
        subtitle={
          c
            ? isStarting
              ? `round ${starting}/${c.max_rounds ?? starting} · starting`
              : [statusLine(c), runnerNote].filter(Boolean).join(' · ')
            : undefined
        }
        actions={
          c ? (
            <>
              <IconAction icon={MessageSquarePlus} label="Feedback" onPress={() => setWriting(true)} />
              <IconAction icon={EllipsisVertical} label="More" onPress={() => setMenu(true)} />
            </>
          ) : undefined
        }
      />
      {!c ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView
          contentContainerStyle={{paddingHorizontal: 12, paddingTop: 12, paddingBottom: insets.bottom + 32}}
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
          {!!error && <Text style={{color: t.error, paddingHorizontal: 4, paddingBottom: 8}}>{error}</Text>}
          {!!c.unweighted_axes?.length && (
            <Banner
              tone="warn"
              text={`The judges scored ${c.unweighted_axes.join(', ')} with no weight: ${
                c.unweighted_axes.length === 1 ? 'that axis counts' : 'those axes count'
              } for nothing. Name the rubric's axes in competition.yaml (axes: {name: weight}).`}
            />
          )}
          {!!c.awaiting && (
            <Banner
              tone="ok"
              text={`Round ${c.awaiting.round} is ready for you to judge: ${c.awaiting.entries} entries. The next round starts when you submit.`}
              action={`Judge round ${c.awaiting.round}`}
              onPress={() => openJudging(c.awaiting!.round)}
            />
          )}
          {c.status === 'setup' && (
            <Banner
              tone="info"
              text="Setting up: a chat in this project is writing the brief, the rubric and the harness. Start it once it says ready."
              action={c.setup_chat ? 'Open the setup chat' : undefined}
              onPress={c.setup_chat ? () => openLoopChat(nav, c.setup_chat!, `Set up ${name}`) : undefined}
            />
          )}
          {startable && (
            <Banner
              tone={dead || c.status === 'failed' ? 'warn' : 'ok'}
              text={
                dead
                  ? 'The runner is not running, so nothing moves. Start it again: it picks up the round where it stopped.'
                  : c.status === 'failed'
                  ? 'The runner stopped on an error (see the events). Start it again to carry on.'
                  : c.status === 'stopped'
                  ? 'Stopped. Start it to carry on from the next round.'
                  : 'Ready to start.'
              }
              action={acting ? 'Starting…' : 'Start'}
              onPress={
                acting
                  ? undefined
                  : () =>
                      dead
                        ? act(() => competitionsApi.start(projectId, slug))
                        : act(() => competitionsApi.start(projectId, slug), {status: 'running', winner: null}, c.round + 1)
              }
            />
          )}
          {/* FINISHED (2026-12-06: "Can I give more feedback and add rounds?"): how it came out,
              the winner's branch and a way to ship it, and Keep going for more rounds. */}
          {done && !handled && (
            <View style={{backgroundColor: t.accentSoft, borderRadius: 12, padding: 12, marginHorizontal: 4, marginBottom: 10}}>
              <Text style={{color: t.text, fontSize: 15, fontWeight: '700', lineHeight: 21}}>{resultLine(c)}</Text>
              {!!winner?.branch && (
                <>
                  <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 8}}>
                    <Text numberOfLines={2} style={{flex: 1, color: t.text, fontSize: 13}}>
                      {`Winner's branch: ${winner.branch}${winner.sha ? ` · ${winner.sha}` : ''}`}
                    </Text>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="Copy the branch"
                      hitSlop={8}
                      onPress={() => {
                        Clipboard.setString(winner.branch ?? '');
                        toast('Branch copied');
                      }}
                      style={{flexShrink: 0, marginLeft: 8}}>
                      <Text style={{color: t.accent, fontWeight: '700', fontSize: 13}}>Copy</Text>
                    </Pressable>
                  </View>
                  <Text style={{color: t.muted, fontSize: 12, marginTop: 4}}>
                    To ship it, ask a chat in this project to open a PR from this branch, or tap Ship the winner.
                  </Text>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel="Ship the winner"
                    disabled={acting}
                    onPress={shipIt}
                    style={({pressed}) => ({alignSelf: 'flex-start', marginTop: 8, paddingHorizontal: 14, paddingVertical: 7, borderRadius: 16, backgroundColor: t.accent, opacity: pressed || acting ? 0.7 : 1})}>
                    <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', fontSize: 14}}>Ship the winner</Text>
                  </Pressable>
                </>
              )}
            </View>
          )}
          {isBracket && done && !runner?.alive && <StartSeasonCard c={c} acting={acting} compact={handled} onStart={startSeason} />}
          {!isBracket && done && !runner?.alive && handled && (
            <View style={{flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginHorizontal: 4, marginBottom: 8}}>
              <Text numberOfLines={1} style={{color: t.text, fontSize: 14, fontWeight: '600'}}>
                Keep going:
              </Text>
              <TextInput
                accessibilityLabel="More rounds"
                value={more}
                onChangeText={v => setMore(v.replace(/[^0-9]/g, '').slice(0, 2))}
                keyboardType="number-pad"
                style={{width: 44, color: t.text, backgroundColor: t.surfaceHigh, borderRadius: 8, paddingHorizontal: 6, paddingVertical: 4, fontSize: 14, textAlign: 'center'}}
              />
              <Text numberOfLines={1} style={{color: t.muted, fontSize: 14}}>
                {(parseInt(more, 10) || 1) === 1 ? 'more round' : 'more rounds'}
              </Text>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Keep going"
                disabled={acting}
                hitSlop={8}
                onPress={() => keepGoing(Math.max(1, parseInt(more, 10) || 1))}
                style={({pressed}) => ({width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: t.accent, opacity: pressed || acting ? 0.7 : 1})}>
                <Play color={t.onAccent} size={16} fill={t.onAccent} />
              </Pressable>
            </View>
          )}
          {((!isBracket && done && !handled) || isEnded) && !runner?.alive && (
            <View style={{backgroundColor: t.surfaceHigh, borderRadius: 12, padding: 12, marginHorizontal: 4, marginBottom: 10}}>
              {isEnded && (
                <Text style={{color: t.text, fontSize: 15, fontWeight: '700', lineHeight: 21, marginBottom: 4}}>
                  {`${endedLine(c)}. Everything judged so far is kept.`}
                </Text>
              )}
              <Text style={{color: t.text, fontSize: 14, lineHeight: 19}}>
                Keep going: more rounds on the same branches, with each competitor's last verdict and your feedback.
              </Text>
              <View style={{flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginTop: 8}}>
                <TextInput
                  accessibilityLabel="More rounds"
                  value={more}
                  onChangeText={v => setMore(v.replace(/[^0-9]/g, '').slice(0, 2))}
                  keyboardType="number-pad"
                  style={{width: 56, color: t.text, backgroundColor: t.surface, borderRadius: 10, paddingHorizontal: 10, paddingVertical: 7, fontSize: 15, textAlign: 'center'}}
                />
                <Text numberOfLines={1} style={{color: t.muted, fontSize: 14}}>
                  {(parseInt(more, 10) || 1) === 1 ? 'more round' : 'more rounds'}
                </Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Keep going"
                  disabled={acting}
                  onPress={() => keepGoing(Math.max(1, parseInt(more, 10) || 1))}
                  style={({pressed}) => ({paddingHorizontal: 14, paddingVertical: 7, borderRadius: 16, backgroundColor: t.accent, opacity: pressed || acting ? 0.7 : 1})}>
                  <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', fontSize: 14}}>{acting ? 'Starting…' : 'Keep going'}</Text>
                </Pressable>
              </View>
            </View>
          )}
          {!!startFrom && (
            <Banner
              tone="info"
              text={`Next round starts everyone from ${models[startFrom] ? `${startFrom} (${models[startFrom]})` : startFrom}: the others' own work is kept as a tag.`}
              action={acting ? 'Undoing…' : 'Undo'}
              onPress={acting ? undefined : () => act(() => competitionsApi.clearStartFrom(projectId, slug))}
            />
          )}
          {!!c.judging?.active && c.judging.judges.length > 0 && (
            <JudgingPanel judging={c.judging} onOpen={j => openJudge(j.name, c.judging!.round, c.judging!.batch)} />
          )}
          {!!c.goal && (
            <Text style={{color: t.muted, fontSize: 14, lineHeight: 20, paddingHorizontal: 4, paddingBottom: 6}}>{c.goal}</Text>
          )}
          <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, paddingHorizontal: 4, paddingBottom: 8}}>
            {[c.target ? `target ${fmtScore(c.target)}` : null, `${c.entries} ${c.entries === 1 ? 'entry' : 'entries'}`, c.status === 'done' && c.winner ? `winner ${c.winner}` : null]
              .filter(Boolean)
              .join(' · ')}
          </Text>

          {inProgress && (
            <>
              <View style={{paddingHorizontal: 4}}>
                <Section
                  text={
                    isStarting
                      ? `Round ${liveRound} · starting`
                      : rolling
                      ? 'In progress · each at its own pace'
                      : isLive(c.status)
                      ? `Round ${liveRound} · in progress`
                      : `Round ${liveRound}`
                  }
                />
              </View>
              {liveRows.map(x => (
                <LiveRow
                  key={x.label}
                  live={x}
                  running={isLive(c.status)}
                  ownRound={rolling && !isStarting}
                  pick={pickText(board.board?.picks?.[x.label])}
                  onPress={() => openCompetitor(x.label, x.model, rolling && !isStarting ? x.round : liveRound)}
                  onLongPress={() => setRowMenu(x.label)}
                />
              ))}
            </>
          )}
          {c.format === 'arena' && !!c.arena_state && (
            <View style={{marginTop: inProgress ? 10 : 0}}>
              <ArenaView projectId={projectId} slug={slug} state={c.arena_state} />
            </View>
          )}
          {c.format === 'bracket' && !!c.bracket_tree && (
            <View style={{marginTop: inProgress ? 10 : 0}}>
              <BracketView projectId={projectId} slug={slug} tree={c.bracket_tree} />
              <AllTimeTable allTime={c.leaderboard?.all_time} />
            </View>
          )}
          {!(inProgress && entries.length === 0) && (
            <View style={{paddingHorizontal: 4, marginTop: inProgress ? 10 : 0}}>
              <View style={{flexDirection: 'row', alignItems: 'center'}}>
                <View style={{flex: 1}}>
                  <Section text={inProgress && boardRound ? `Leaderboard · after round ${boardRound}` : 'Leaderboard'} />
                </View>
                {done && handled && (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`Shipping ${shipping!.label}: open its chat`}
                    disabled={!shipping!.chat}
                    hitSlop={8}
                    onPress={() => shipping!.chat && openLoopChat(nav, shipping!.chat, `Ship ${shipping!.label}`)}
                    style={({pressed}) => ({flexShrink: 0, marginLeft: 8, borderRadius: 12, borderWidth: 1, borderColor: t.accent, paddingHorizontal: 10, paddingVertical: 3, opacity: pressed || !shipping!.chat ? 0.6 : 1})}>
                    <Text numberOfLines={1} style={{color: t.accent, fontWeight: '700', fontSize: 12}}>
                      {`Shipping ${shipping!.label} →`}
                    </Text>
                  </Pressable>
                )}
              </View>
              {done && handled && (
                <Text numberOfLines={2} style={{color: t.text, fontSize: 14, fontWeight: '600', marginBottom: 6}}>
                  {shortResult(c)}
                </Text>
              )}
            </View>
          )}
          {inProgress && entries.length === 0 ? null : entries.length === 0 ? (
            <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4, paddingBottom: 8}}>
              {c.status === 'setup' ? 'Not started yet. The board fills in after the first round is judged.' : 'No scores yet. The board fills in after the first judging pass.'}
            </Text>
          ) : (
            entries.map(e => (
              <EntryRow
                key={e.label}
                entry={e}
                target={c.target}
                onPress={() => openEntry(e)}
                onLongPress={() => setRowMenu(e.label)}
                roster={c.live?.find(x => x.label === e.label)}
              />
            ))
          )}

          {/* Afterwards, how a round was judged stays one tap away. */}
          {!c.judging?.active && boardRound > 0 && judgeNames.length > 0 && (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`How round ${boardRound} was judged`}
              onPress={() => openJudge(judgeNames[0], boardRound)}
              style={{paddingHorizontal: 4, paddingVertical: 8}}>
              <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', fontSize: 13}}>
                {`How round ${boardRound} was judged (${judgeNames.join(', ')})`}
              </Text>
            </Pressable>
          )}
          <History c={c} />

          {/* The board and the events share one place: a full-width segmented control picks
              (2026-12-06: small chips read as missing, "I still don't see the findings board"). */}
          <View
            accessibilityRole="tablist"
            style={{flexDirection: 'row', backgroundColor: t.surfaceHigh, borderRadius: 12, padding: 3, marginHorizontal: 4, marginTop: 16}}>
            {(['board', 'events'] as const).map(k => (
              <Pressable
                key={k}
                accessibilityRole="tab"
                accessibilityState={{selected: shownTab === k}}
                accessibilityLabel={k === 'board' ? 'Board' : 'Events'}
                onPress={() => setTab(k)}
                style={{
                  flex: 1,
                  minHeight: 40,
                  alignItems: 'center',
                  justifyContent: 'center',
                  borderRadius: 10,
                  backgroundColor: shownTab === k ? t.surface : 'transparent',
                  elevation: shownTab === k ? 1 : 0,
                }}>
                <Text numberOfLines={1} style={{color: shownTab === k ? t.text : t.muted, fontWeight: '700', fontSize: 14}}>
                  {k === 'board' ? `Findings board · ${posts.length}` : `Events · ${events.length}`}
                </Text>
              </Pressable>
            ))}
          </View>
          {shownTab === 'board' && posts.length > 1 ? (
            <View style={{flexDirection: 'row', justifyContent: 'flex-end', paddingHorizontal: 4, paddingTop: 8}}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Sort and category"
                onPress={() => setViewing(true)}
                hitSlop={8}
                style={{flexShrink: 1}}>
                <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', fontSize: 13}}>
                  {[sort === 'used' ? 'Most used first' : 'Newest first', category ?? (categories.length > 1 ? 'all categories' : null)]
                    .filter(Boolean)
                    .join(' · ')}
                </Text>
              </Pressable>
            </View>
          ) : (
            <View style={{height: 8}} />
          )}
          <BoardViewSheet
            open={viewing}
            onClose={() => setViewing(false)}
            sort={sort}
            onSort={s => {
              setSort(s);
              setViewing(false);
            }}
            category={category}
            onCategory={x => {
              setCategory(x);
              setViewing(false);
            }}
            categories={categories}
          />
          {shownTab === 'board' ? (
            <PostList
              posts={sortPosts(filterPosts(posts, category), sort)}
              models={models}
              onLike={board.toggle}
              empty={boardEmpty(c)}
            />
          ) : (
            <>
            {events.length === 0 && <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4}}>Nothing has happened yet.</Text>}
            {groups.map(g => (
              <View key={`round-${g.round}`}>
                <Text numberOfLines={1} style={{color: t.text, fontSize: 13, fontWeight: '700', paddingHorizontal: 4, paddingTop: 8, paddingBottom: 2}}>
                  {g.round > 0 ? `Round ${g.round}` : 'Before the first round'}
                </Text>
                {g.events.map((e, i) => (
                  <EventRow key={`${g.round}-${i}-${e.ts}`} event={e} models={models} />
                ))}
              </View>
            ))}
            {events.length > EVENTS_SHOWN && (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={allEvents ? 'Show fewer events' : `Show all ${events.length} events`}
                onPress={() => setAllEvents(a => !a)}
                style={{paddingHorizontal: 4, paddingVertical: 10}}>
                <Text style={{color: t.accent, fontWeight: '600'}}>{allEvents ? 'Show fewer' : `Show all ${events.length}`}</Text>
              </Pressable>
            )}
            </>
          )}
          <NotesList notes={feedback.notes ?? []} models={models} projectId={projectId} slug={slug} onChanged={feedback.load} />
        </ScrollView>
      )}
      <FeedbackSheet
        open={writing}
        onClose={() => {
          setWriting(false);
          setWriteTo(undefined);
        }}
        to={writeTo}
        projectId={projectId}
        slug={slug}
        targets={feedback.targets}
        models={models}
        onSent={feedback.load}
        ended={finished}
      />
      <Sheet open={menu} onClose={() => setMenu(false)} title={name}>
            {runner?.alive && !runner.stopping && (
              <SheetRow
                icon={OctagonPause}
                label="Stop after this round"
                detail="Finishes and judges the round in progress, then stops"
                onPress={() => act(() => competitionsApi.stop(projectId, slug))}
              />
            )}
            {!!c && c.status !== 'setup' && !finished && (
              <SheetRow
                icon={OctagonX}
                label="End competition"
                detail="Stops everything now; builds in progress are not judged"
                danger
                onPress={() => afterMenu(() => confirmEnd(projectId, slug, () => act(() => competitionsApi.end(projectId, slug), {status: 'ended', ended: {round: c.round}})))}
              />
            )}
            {isBracket && c?.status !== 'setup' && !finished && (
              <SheetRow
                icon={CirclePlus}
                label="Add a season"
                detail={`${c?.bracket?.max_seasons ?? 1} now; another whole bracket after this one`}
                onPress={() => act(() => competitionsApi.addRound(projectId, slug))}
              />
            )}
            {!isBracket && c?.status !== 'setup' && (
              <SheetRow
                icon={CirclePlus}
                label={finished ? 'Add a round and go on' : 'Add a round'}
                detail={finished ? 'Starts the next round now' : `${c?.max_rounds ?? 0} now; the runner reads it every round`}
                onPress={() =>
                  finished && c && !runner?.alive
                    ? act(
                        () => competitionsApi.keepGoing(projectId, slug, 1),
                        {status: 'running', winner: null, max_rounds: Math.max(c.max_rounds ?? 0, c.round) + 1},
                        c.round + 1,
                      )
                    : act(() => competitionsApi.addRound(projectId, slug))
                }
              />
            )}
            {done && handled && (
              <SheetRow
                icon={Rocket}
                label="Ship the winner again"
                detail={`A new chat for a PR from ${shipping!.label}'s branch`}
                onPress={shipIt}
              />
            )}
            <SheetRow
              icon={SettingsIcon}
              label="Settings"
              detail={`${(c?.spec as {timeout_min?: number})?.timeout_min ?? 60} min a round · target ${fmtScore(c?.target)} · best ball ${(c?.spec as {best_ball?: boolean})?.best_ball ? 'on' : 'off'}`}
              onPress={() => afterMenu(() => setSetting(true))}
            />
            {c?.status !== 'setup' && (
              <SheetRow
                icon={UserPlus}
                label="Add a competitor"
                detail={c?.join && c.format && c.format !== 'standard' ? joinLine(c.join) : finished ? 'Joins when you keep going' : `Joins from round ${(c?.round ?? 0) + 1}`}
                onPress={() => afterMenu(() => setAdding(true))}
              />
            )}
            {(c?.round ?? 0) > 0 && (
              <SheetRow
                icon={Download}
                label="Download traces"
                detail="Every round's logs, prompts and evidence, zipped"
                onPress={() => afterMenu(() => downloadTraces(projectId, slug))}
              />
            )}
            <SheetRow icon={FileText} label="Brief" detail="The problem the entries solve" onPress={() => openDoc('brief')} />
            <SheetRow icon={ListChecks} label="Rubric" detail="What disqualifies an entry, and how it is scored" onPress={() => openDoc('rubric')} />
            {!!c?.research && (
              <SheetRow
                icon={Compass}
                label="Research map"
                detail={`${c.research.approaches} approaches, one starting point each`}
                onPress={() => openDoc('research')}
              />
            )}
      </Sheet>
      <Sheet
        open={rowMenu !== null}
        onClose={() => setRowMenu(null)}
        title={shownRow ? (models[shownRow] ? `${shownRow} · ${models[shownRow]}` : shownRow) : ''}>
        {(() => {
          const label = shownRow ?? '';
          const row = c?.live?.find(x => x.label === label);
          // Rolling: the row's own round, not the competition's furthest one.
          const rowRound = rolling && row ? row.round : c?.round ?? 0;
          const traceRound = rolling && row ? (c?.judged?.[label] ?? 0) : boardRound;
          const building = !!c && c.status === 'running' && row?.state === 'building' && row.round === rowRound;
          const closeThen = (f: () => void) => {
            setRowMenu(null);
            if (menuTimer.current) clearTimeout(menuTimer.current);
            menuTimer.current = setTimeout(f, SHEET_CLOSE_MS);
          };
          return (
            <>
              {building && (
                <SheetRow
                  icon={Hand}
                  label="Bail: stop its build now"
                  detail="Its work so far is handed in and judged"
                  danger
                  onPress={() => closeThen(() => confirmBail(projectId, slug, rowRound, label, apply))}
                />
              )}
              <SheetRow
                icon={SettingsIcon}
                label="Settings"
                detail="Model, lean mode, limits"
                onPress={() =>
                  closeThen(() =>
                    nav.push(`competitor-settings-${label}`, () => (
                      <CompetitorSettingsScreen projectId={projectId} slug={slug} label={label} onSaved={load} />
                    )),
                  )
                }
              />
              <SheetRow
                icon={MessageSquare}
                label={`Message ${label}`}
                detail="Read when its next build starts"
                onPress={() =>
                  closeThen(() => {
                    setWriteTo(label);
                    setWriting(true);
                  })
                }
              />
              {!row?.benched && !row?.disqualified && (
                <SheetRow
                  icon={Users}
                  label={`Everyone starts next round from ${label}`}
                  detail="Others' own work is kept as a tag"
                  onPress={() => closeThen(() => confirmStartFrom(projectId, slug, label, apply))}
                />
              )}
              {traceRound > 0 && (
                <SheetRow
                  icon={Download}
                  label={`Download its traces (round ${traceRound})`}
                  detail="Its log, prompt, run, diff and evidence"
                  onPress={() => closeThen(() => downloadTraces(projectId, slug, traceRound, label))}
                />
              )}
              {!row?.disqualified && (
                <SheetRow
                  icon={row?.benched ? UserPlus : UserMinus}
                  label={row?.benched ? 'Bring back' : 'Sit out from next round'}
                  onPress={() => closeThen(() => setBenched(projectId, slug, label, !row?.benched, apply))}
                />
              )}
            </>
          );
        })()}
      </Sheet>
      <CompetitionSettingsSheet open={setting} onClose={() => setSetting(false)} competition={c} projectId={projectId} slug={slug} onSaved={apply} />
      <AddCompetitorSheet
        open={adding}
        onClose={() => setAdding(false)}
        projectId={projectId}
        slug={slug}
        join={c?.join ?? {when: `joins from round ${(c?.round ?? 0) + 1}`}}
        onAdded={(label, competition, joins) => {
          toast(`${label} ${joins ?? joinLine(c?.join).replace(/^J/, 'j')}`);
          apply(competition);
        }}
      />
      <Sheet open={doc !== null} onClose={() => setDoc(null)} title={shownDoc === 'brief' ? 'Brief' : shownDoc === 'research' ? 'Research map' : 'Rubric'}>
        <View style={{paddingHorizontal: 16, paddingBottom: 12}}>
          {shownDoc === 'research' ? (
            <ResearchMap research={c?.research ?? null} models={models} />
          ) : (shownDoc === 'brief' ? c?.brief : c?.rubric)?.trim() ? (
            <Md text={(shownDoc === 'brief' ? c!.brief : c!.rubric) ?? ''} />
          ) : (
            <Text style={{color: t.faint}}>{shownDoc === 'brief' ? 'No brief yet.' : 'No rubric yet.'}</Text>
          )}
        </View>
      </Sheet>
    </View>
  );
}

/** The researcher's map (2026-12-07, Joe: "map of the idea space ... the different approaches being
 * assigned as starting points to the agents in round 1"): who started where, then the map itself. */
function ResearchMap({research, models}: {research: Research | null; models: Record<string, string>}) {
  const t = useTheme();
  if (!research) return <Text style={{color: t.faint}}>No research map yet.</Text>;
  const starts = Object.entries(research.assignments).sort(([a], [b]) => a.localeCompare(b, undefined, {numeric: true}));
  return (
    <>
      {starts.length > 0 && (
        <View style={{marginBottom: 12}}>
          <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', marginBottom: 4}}>STARTING POINTS</Text>
          {starts.map(([label, a]) => (
            <Text key={label} numberOfLines={2} style={{color: t.text, fontSize: 14, lineHeight: 20}}>
              {`${label}${models[label] ? ` (${models[label]})` : ''}: ${a.id} · ${a.name}`}
            </Text>
          ))}
        </View>
      )}
      <Md text={research.map} />
    </>
  );
}

/** One ranked entry: rank, label and model, its score out of 10 with a bar, DQ and change. */
export function EntryRow({
  entry: e,
  target,
  onPress,
  onLongPress,
  roster,
}: {
  entry: Entry;
  target: number | null;
  onPress: () => void;
  onLongPress?: () => void;
  /** Its place on the roster: benched, joined late, and the model it plays with now. */
  roster?: {disqualified?: string | null; benched?: boolean; joined?: number | null; joined_season?: number | null; model?: string};
}) {
  const t = useTheme();
  const delta = fmtDelta(e.delta);
  const lead = e.rank === 1 && !e.dq;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Rank ${e.rank}, ${e.label}, ${e.dq ? 'disqualified' : `${fmtScore(e.score)} out of 10`}`}
      onPress={onPress}
      onLongPress={onLongPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 4,
        paddingVertical: 9,
        borderRadius: 10,
        backgroundColor: pressed ? t.surfaceHigh : 'transparent',
      })}>
      <View
        style={{
          width: 30,
          height: 30,
          borderRadius: 15,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: lead ? t.accent : t.surfaceHigh,
        }}>
        <Text allowFontScaling={false} style={{color: lead ? t.onAccent : t.text, fontWeight: '700', fontSize: 13}}>
          {e.rank}
        </Text>
      </View>
      <View style={{flex: 1, marginLeft: 10}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
            {e.label}
          </Text>
          <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 13, marginLeft: 6}}>
            {e.model ?? ''}
          </Text>
          {e.dq && (
            <View style={{flexShrink: 0, backgroundColor: t.error, borderRadius: 4, paddingHorizontal: 5, paddingVertical: 1, marginLeft: 6}}>
              <Text allowFontScaling={false} style={{color: '#fff', fontSize: 11, fontWeight: '700'}}>
                DQ
              </Text>
            </View>
          )}
          {!!delta && (
            <Text
              numberOfLines={1}
              style={{
                flexShrink: 0,
                marginLeft: 6,
                fontSize: 12,
                fontWeight: '600',
                color: delta.startsWith('+') ? t.ok : delta.startsWith('−') ? t.error : t.faint,
              }}>
              {delta}
            </Text>
          )}
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: e.dq ? t.faint : t.text, fontSize: 16, fontWeight: '700'}}>
            {e.dq ? '0' : fmtScore(e.score)}
          </Text>
          <Text numberOfLines={1} style={{flexShrink: 0, color: t.faint, fontSize: 12}}>
            /10
          </Text>
        </View>
        <Bar value={e.dq ? 0 : e.score ?? 0} target={target} dq={e.dq} />
        <RosterChips disqualified={!!roster?.disqualified && !e.dq} benched={roster?.benched} joined={roster?.joined} season={roster?.joined_season} now={roster?.model && e.model && roster.model !== e.model ? roster.model : undefined} />
      </View>
    </Pressable>
  );
}

/**
 * Each label's score round by round, ranked as the board is: a small bar per round. The
 * model sits under the label on the left, so every row is one height (2026-12-07); a round
 * whose model changed marks its score with ↻. A round started from best ball says whose
 * entry under its number.
 */
function History({c}: {c: Competition}) {
  const t = useTheme();
  const history = c.leaderboard?.history ?? [];
  const rounds = [...new Set(history.map(h => h.round))].sort((a, b) => a - b);
  if (rounds.length < 2) return null;
  const order = (c.leaderboard?.entries ?? []).map(e => e.label);
  const labels = [...new Set([...order, ...history.map(h => h.label)])];
  const score = (label: string, r: number) => history.find(h => h.label === label && h.round === r);
  const modelBefore = (label: string, r: number) =>
    [...history].filter(h => h.label === label && h.round < r && h.model).sort((a, b) => b.round - a.round)[0]?.model;
  /** Its model differs from the round before: the model was changed. */
  const changed = (label: string, r: number) => {
    const now = score(label, r)?.model;
    const before = modelBefore(label, r);
    return !!now && !!before && now !== before;
  };
  const bestBall = new Map<number, string>();
  for (const e of c.events ?? []) if (e.kind === 'best_ball' && e.round && e.who) bestBall.set(e.round, e.who);
  return (
    <View style={{paddingHorizontal: 4, marginTop: 10}}>
      <Section text="Score by round" />
      <View style={{flexDirection: 'row', alignItems: 'flex-end', marginBottom: 4}}>
        <View style={{width: LABEL_W}} />
        {rounds.map(r => (
          <View key={r} style={{flex: 1, alignItems: 'center'}} accessible accessibilityLabel={bestBall.has(r) ? `Round ${r}, started from ${bestBall.get(r)}'s entry` : `Round ${r}`}>
            {bestBall.has(r) && (
              <Text numberOfLines={1} style={{color: t.accent, fontSize: 10}}>
                {`from ${bestBall.get(r)}`}
              </Text>
            )}
            <Text numberOfLines={1} style={{color: bestBall.has(r) ? t.accent : t.faint, fontSize: 11}}>
              {`R${r}`}
            </Text>
          </View>
        ))}
      </View>
      {labels.map(label => {
        const model = modelBefore(label, Infinity);
        return (
          <View key={label} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 4}}>
            <View style={{width: LABEL_W}}>
              <Text numberOfLines={1} style={{color: t.text, fontSize: 13, fontWeight: '600'}}>
                {label}
              </Text>
              {!!model && (
                <Text numberOfLines={1} style={{color: t.faint, fontSize: 10}}>
                  {model}
                </Text>
              )}
            </View>
            {rounds.map(r => {
              const h = score(label, r);
              const moved = changed(label, r);
              return (
                <View
                  key={r}
                  style={{flex: 1, paddingHorizontal: 4}}
                  accessible
                  accessibilityLabel={`${label} round ${r}: ${!h ? 'no entry' : h.dq ? 'disqualified' : fmtScore(h.score)}${moved ? `, now ${h?.model}` : ''}`}>
                  <Text numberOfLines={1} style={{color: h?.dq ? t.error : h ? t.text : t.faint, fontSize: 12, textAlign: 'center'}}>
                    {moved && <Text style={{color: t.accent}}>{'↻ '}</Text>}
                    {!h ? '–' : h.dq ? 'DQ' : fmtScore(h.score)}
                  </Text>
                  <Bar value={h && !h.dq ? h.score : 0} target={c.target} />
                </View>
              );
            })}
          </View>
        );
      })}
    </View>
  );
}

const LABEL_W = 76;

/** One event as a sentence, its time small at the right. */
function EventRow({event: e, models}: {event: CompetitionEvent; models: Record<string, string>}) {
  const t = useTheme();
  const bad = e.kind === 'error' || (e.kind === 'harness' && !/^exit 0\b/.test(String(e.text ?? '').trim())) || /\bDQ$/.test(String(e.text ?? ''));
  const good = e.kind === 'winner';
  return (
    <View style={{flexDirection: 'row', alignItems: 'flex-start', paddingHorizontal: 4, paddingVertical: 5}}>
      <Text numberOfLines={4} style={{flex: 1, color: bad ? t.error : good ? t.ok : t.text, fontSize: 14, lineHeight: 19}}>
        {eventSentence(e, models)}
      </Text>
      <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.faint, fontSize: 11, lineHeight: 19}}>
        {clockOf(e.ts)}
      </Text>
    </View>
  );
}

/** One competitor in the round being built: its state, and whether its agent is at it. */
export function LiveRow({
  live: x,
  running,
  ownRound = false,
  pick,
  onPress,
  onLongPress,
}: {
  live: Live;
  running: boolean;
  /** Its board category this build: "reads universal + vllm". */
  pick?: string | null;
  /** Rolling rounds: show the competitor's own round beside its state ("round 4 · building"). */
  ownRound?: boolean;
  onPress: () => void;
  onLongPress?: () => void;
}) {
  const t = useTheme();
  const state = ownRound ? `round ${x.round} · ${x.state === 'judging' ? 'judging' : stateText(x)}` : stateText(x);
  const beat = running && (x.state === 'building' || x.state === 'waiting') ? pulse(x.active_at) : null;
  const color =
    x.state === 'harness_failed' || (x.state === 'scored' && x.dq)
      ? t.error
      : x.state === 'building'
      ? t.accent
      : x.state === 'waiting'
      ? t.faint
      : x.state === 'submitted' || x.state === 'judging'
      ? t.review // handed in, the harness or the judges still to come (2026-12-07: apart from "harness ok")
      : t.ok;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${x.label}, ${state}`}
      onPress={onPress}
      onLongPress={onLongPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 4,
        paddingVertical: 9,
        borderRadius: 10,
        backgroundColor: pressed ? t.surfaceHigh : 'transparent',
      })}>
      <View style={{width: 30, height: 30, borderRadius: 15, alignItems: 'center', justifyContent: 'center', backgroundColor: t.surfaceHigh}}>
        <View style={{width: 10, height: 10, borderRadius: 5, backgroundColor: beat === 'working…' ? t.accent : color}} />
      </View>
      <View style={{flex: 1, marginLeft: 10}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
            {x.label}
          </Text>
          <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 13, marginLeft: 6}}>
            {[x.model, x.kind].filter(Boolean).join(' · ')}
          </Text>
          <Text numberOfLines={1} style={{flexShrink: 0, maxWidth: '50%', marginLeft: 8, color, fontSize: 13, fontWeight: '600'}}>
            {x.disqualified ? 'out' : x.benched ? 'sits out' : state}
          </Text>
        </View>
        <RosterChips disqualified={!!x.disqualified} benched={x.benched} joined={x.joined} season={x.joined_season} />
        <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginTop: 2}}>
          {[beat, x.selfchecks ? `${x.selfchecks} self-check ${x.selfchecks === 1 ? 'image' : 'images'}` : null, pick].filter(Boolean).join(' · ') ||
            (x.state === 'waiting' ? 'not started' : 'tap for its activity')}
        </Text>
      </View>
    </Pressable>
  );
}

/** A line that needs you: what is going on, and the one thing to do about it. */
function Banner({text, action, onPress, tone}: {text: string; action?: string; onPress?: () => void; tone: 'info' | 'ok' | 'warn'}) {
  const t = useTheme();
  const bg = tone === 'warn' ? t.warnSoft : t.accentSoft;
  return (
    <View style={{backgroundColor: bg, borderRadius: 12, padding: 12, marginHorizontal: 4, marginBottom: 10}}>
      <Text style={{color: t.text, fontSize: 14, lineHeight: 19}}>{text}</Text>
      {!!action && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={action}
          disabled={!onPress}
          onPress={onPress}
          style={({pressed}) => ({
            alignSelf: 'flex-start',
            marginTop: 8,
            paddingHorizontal: 14,
            paddingVertical: 7,
            borderRadius: 16,
            backgroundColor: t.accent,
            opacity: !onPress ? 0.5 : pressed ? 0.8 : 1,
          })}>
          <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', fontSize: 14}}>
            {action}
          </Text>
        </Pressable>
      )}
    </View>
  );
}

/** How long a sheet takes to slide away (components/Sheet.tsx), and a little more. */
export const SHEET_CLOSE_MS = 220;

/** The last value that was not null: what a closing sheet keeps showing as it slides away. */
export function useLast<T>(value: T | null): T | null {
  const last = useRef<T | null>(value);
  if (value !== null) last.current = value;
  return last.current;
}

/** The findings board with no posts yet: what will appear there, and when (2026-12-06). A
 * competitor sees the board's instructions when its build starts, so posts come from the
 * next round, or sooner from one rebuilding now. */
export function boardEmpty(c: Pick<Competition, 'round' | 'status'>): string {
  const moving = c.status === 'running' || c.status === 'judging';
  const when = moving && c.round > 0
    ? `from round ${c.round + 1} (a competitor that starts or rebuilds its round ${c.round} build now can post already)`
    : 'as they build';
  return `No posts yet. Competitors post findings and dead ends about the problem ${when}; the judge reviews each post and adds open problems at every scoring pass. Each post shows who a judge found using it.`;
}

/** "joined round 3", "benched": a competitor's place on the roster, when it is not the usual. */
export function RosterChips({disqualified, benched, joined, season, now}: {disqualified?: boolean; benched?: boolean; joined?: number | null; season?: number | null; now?: string}) {
  const t = useTheme();
  if (!disqualified && !benched && !joined && !season && !now) return null;
  const chip = (text: string, color: string) => (
    <View key={text} style={{borderRadius: 6, borderWidth: 1, borderColor: color, paddingHorizontal: 6, paddingVertical: 1}}>
      <Text numberOfLines={1} style={{color, fontSize: 11, fontWeight: '700'}}>
        {text}
      </Text>
    </View>
  );
  return (
    <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 4}}>
      {!!season && chip(`from season ${season}`, t.accent)}
      {!season && !!joined && chip(`joined round ${joined}`, t.accent)}
      {!!disqualified && chip('disqualified', t.error)}
      {!!benched && !disqualified && chip('benched', t.warn)}
      {!!now && chip(`now ${now}`, t.muted)}
    </View>
  );
}
