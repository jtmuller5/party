/**
 * A project's competitions (docs/api.md, Competitions), against a fake server: the section on
 * the project page, a competition's board (ranked rows, history, events, brief and rubric),
 * one entry (axes, nudges, evidence), a competition still in setup, and the narrow
 * large-text check.
 */
import React from 'react';
import {Dimensions, PixelRatio, StyleSheet} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {appliesText, competitionWorking, resultLine, eventSentence, eventsByRound, fmtDelta, pulse, stateText, statusLine} from '../src/api/competitions';
import {clampPan, doubleTapScale, fitted, zoomAbout, ImageViewerScreen} from '../src/competitions/ZoomImage';
import {Navigator} from '../src/nav';
import ProjectScreen from '../src/screens/ProjectScreen';
import CompetitionScreen from '../src/competitions/CompetitionScreen';
import NewCompetitionScreen from '../src/competitions/NewCompetitionScreen';
import {layout, unboundedRowTexts} from './helpers';

const LONG = 'A competition with a very long title that goes on past the edge of a folded phone';
const LONG_MODEL = 'some-provider/a-model-with-an-exceptionally-long-identifier-v2';
const project = {id: 'p1', name: 'Facetious', path: '/p', machine: 'box', kind: 'app', color: '#088', pinned: false, archived: false,
  created_at: 0, updated_at: 0, last_active: 0, chats: 0, busy: false, xp: 0};
const entries = [
  {rank: 1, label: 'P1', model: 'opus', kind: 'claude', score: 8.6, dq: false, dq_reasons: [], delta: 0.7,
    axes: {Proportions: {score: 9, weight: 2.5, why: 'Limb lengths match the reference.'}},
    summary: 'Best so far.', nudges: ['Loosen the shoulders.'], branch: 'compete/x/p1', sha: 'abc1234',
    evidence: ['rounds/2/P1/evidence/front.png', 'rounds/2/P1/evidence/side.png']},
  {rank: 2, label: 'P2-with-a-long-label', model: LONG_MODEL, kind: 'gateway', score: 0, dq: true,
    dq_reasons: ['It does not render'], delta: -6, axes: {}, summary: '', nudges: [], evidence: []},
];
const summary = {slug: 'fig', title: 'Stick figure', goal: 'Match the reference', status: 'running', round: 2, max_rounds: 3,
  target: 9, winner: null, entries: 2, top: {label: 'P1', model: 'opus', score: 8.6, dq: false}, updated: '2026-12-06T18:00:00Z'};
const setup = {...summary, slug: 'new', title: 'Fresh one', status: 'setup', round: 0, top: null, entries: 0};
const full = {
  ...summary, spec: {}, brief: '# The brief\n\nDraw it.', rubric: '# Rubric\n\n- Proportions',
  leaderboard: {round: 2, target: 9, entries,
    history: [{round: 1, label: 'P1', score: 7.9}, {round: 2, label: 'P1', score: 8.6}, {round: 1, label: 'P2-with-a-long-label', score: 6},
      {round: 2, label: 'P2-with-a-long-label', score: 0, dq: true}]},
  events: [{ts: '2026-12-06T17:00:00Z', round: 1, kind: 'judged', who: 'Judge', text: 'Round 1 judged'},
    {ts: '2026-12-06T18:00:00Z', round: 2, kind: 'judged', who: 'Judge', text: 'Round 2 judged: P1 leads'}],
};

const now = Date.now() / 1000;
const live = [
  {label: 'P1', model: 'opus', kind: 'claude', round: 3, state: 'building', since: null, sha: null, score: null, dq: false, active_at: now - 10, selfchecks: 2},
  {label: 'P2-with-a-long-label', model: LONG_MODEL, kind: 'gateway', round: 3, state: 'harness_failed', since: null, sha: 'abc1234', score: null, dq: false, active_at: now - 1800, selfchecks: 0},
];
const steps = [
  {n: 4, ts: '2026-12-06T22:27:28Z', kind: 'final', text: 'Submitted the figure.'},
  {n: 3, ts: '2026-12-06T22:27:15Z', kind: 'result', tool: 'Bash', text: 'exit 1', error: true},
  {n: 2, ts: '2026-12-06T22:27:14Z', kind: 'tool', tool: 'Bash', text: 'python3 tools/shoot.py . out'},
  {n: 1, ts: '2026-12-06T22:27:00Z', kind: 'text', text: 'Running the harness on my figure.'},
];
const competitor = (round: number, judged: boolean) => ({
  round, label: 'P1', model: 'opus', kind: 'claude', current: round === 3, status: 'running',
  state: judged ? 'scored' : 'building', since: null, sha: null, score: judged ? 7.9 : null, dq: false,
  activity: {exists: true, finished: judged, turns: 12, tool_calls: 30, partial: false, last_step_at: '2026-12-06T22:27:28Z',
    updated_at: judged ? now - 9000 : now - 10, size: 100, steps},
  selfcheck: [`rounds/${round}/P1/selfcheck/front.png`],
  evidence: judged ? [`rounds/${round}/P1/evidence/front.png`] : [],
  verdict: judged ? {label: 'P1', model: 'opus', score: 7.9, dq: false, axes: {Pose: {score: 7, weight: 1.5, why: 'Stiff in round two.'}}, nudges: ['Loosen up.'], evidence: []} : null,
  submission: '',
});

const post = (o: any) => ({ts: '2026-12-06T17:00:00Z', round: 1, author: 'P1', author_model: 'opus', judge: false, kind: 'finding',
  text: '', status: 'visible', note: '', original: null, likes: 0, liked: false, used: 0, confirmed: 0, uses: [], ...o});
const boardPosts = [
  post({id: 'p2', round: 2, text: 'Clamp the bone lengths.', status: 'pending'}),
  post({id: 'p1', text: 'The z axis is right-handed.', likes: 0, uses: [
    {by: 'P2-with-a-long-label', how: 'Dropped the flip.', round: 2, ts: null, claimed: true, confirmed: true, confirmed_by: 'confirmed by Judge'},
    {by: 'P3', how: 'Tried it.', round: 2, ts: null, claimed: true, confirmed: false, confirmed_by: ''}], used: 2, confirmed: 1}),
  post({id: 'p3', author: 'P2-with-a-long-label', author_model: LONG_MODEL, kind: 'dead_end', text: 'Moving averages lag.', status: 'rewritten',
    original: 'My moving average in figure.js lags.', note: 'Named its own approach.', likes: 3}),
  post({id: 'p4', author: 'P3', author_model: '', text: 'Copy P1.', status: 'removed', note: 'About another entry.'}),
  post({id: 'p5', author: 'judge Fable', author_model: '', judge: true, kind: 'open_problem', text: 'Nobody handles the hips.'}),
];

const claude = ['opus', 'sonnet', 'fable', 'haiku'].map(m => ({kind: 'claude', model: m, label: `Claude ${m}`}));
const options = {competitors: [
    ...claude.map(c => ({...c, group: 'Claude'})),
    {kind: 'codex', model: 'sol', label: 'GPT Sol · Codex', group: 'Codex'},
    {kind: 'antigravity', model: 'pro', label: 'Gemini Pro · Antigravity', group: 'Gemini'},
    {kind: 'gateway', model: 'local:a-local-model-with-a-long-name', label: 'A local model with a rather long label', context: 32768, group: 'Local'}],
  judges: claude.map(c => ({model: c.model, label: c.label})), defaults: {judge: 'fable', rounds: 3, target: 9, minutes: 60}};

const judgingNow = {round: 2, active: true, done: false, judges: [{
  name: 'Fable', model: 'fable', started_at: new Date(Date.now() - 12 * 60000).toISOString(), active_at: Date.now() / 1000 - 5,
  exists: true, finished: false, turns: 9, tool_calls: 40,
  steps: [
    {n: 3, ts: null, kind: 'tool', tool: 'Read', text: '/x/rounds/2/P3/evidence/back-squat.png'},
    {n: 2, ts: null, kind: 'result', tool: 'Read', text: '(an image)'},
    {n: 1, ts: null, kind: 'text', text: 'P2 floats its hand.'},
  ],
  progress: {seen: 28, total: 34, entries: [{label: 'P1', seen: 8, total: 17}, {label: 'P2-with-a-long-label', seen: 17, total: 17}]},
}]};

let competitions: any[] = [summary, setup];
// What keep-going answers: the competition as the server reads it right after (or an error).
let keepGoingAnswer: any = null;
// What ship-winner answers as the competition right after (null: none).
let shipAnswer: any = null;
let board: any = full;
let calls: string[] = [];
let posts: {path: string; method: string; body: any}[] = [];
const notes = [
  {index: 1, ts: '2026-12-06T18:10:00Z', to: 'judge', text: 'Weigh smoothness more than colour.', applies: {builds: null, judging: 2, seen: false}},
  {index: 0, ts: '2026-12-06T17:10:00Z', to: 'P1', text: 'Loosen the shoulders.', applies: {builds: 2, judging: null, seen: true}},
];

beforeEach(async () => {
  calls = [];
  posts = [];
  competitions = [summary, setup];
  board = full;
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    calls.push(path);
    const method = init?.method ?? 'GET';
    if (method !== 'GET') posts.push({path: url.replace('http://srv:8140', ''), method, body: init?.body ? JSON.parse(init.body) : undefined});
    if (path.endsWith('/keep-going') && keepGoingAnswer?.error) {
      return {ok: false, status: 409, text: async () => JSON.stringify({detail: keepGoingAnswer.error})};
    }
    if (path.endsWith('/like')) {
      return {ok: true, status: 200, text: async () => JSON.stringify({id: path.split('/')[6], liked: method === 'POST', likes: method === 'POST' ? 1 : 0})};
    }
    if (path.endsWith('/feedback') && method === 'POST') {
      const b = JSON.parse(init.body);
      return {ok: true, status: 200, text: async () => JSON.stringify({index: 2, ts: '2026-12-06T19:00:00Z', ...b, applies: {builds: 3, judging: null, seen: false}})};
    }
    const body =
      path === '/projects' ? [project]
      : path === '/projects/p1' ? {project, chats: [], requests: [], secrets: [], drops: [], agents: []}
      : path === '/projects/p1/loops' ? []
      : path === '/projects/p1/competitions' ? competitions
      : path === '/projects/p1/competitions/fig/rounds/2/judging' ? judgingNow
      : path === '/projects/p1/competitions/fig/rounds/2/judge/Fable' ? {...competitor(2, false), label: 'Fable', model: 'fable', kind: 'judge', state: 'judging', status: 'judging',
          progress: judgingNow.judges[0].progress}
      : path.endsWith('/traces') ? {url: '/downloads/' + 'k'.repeat(32) + '.zip', name: 'proj-fig.zip', size: 2 * 1048576, expires_in: 1800}
      : path.endsWith('/bail') ? {bailing: path.split('/')[7], round: Number(path.split('/')[6]), builds: [123]}
      : path === '/projects/p1/competitions/fig/roster' ? {label: 'P5', joins: 3}
      : path.startsWith('/projects/p1/competitions/fig/roster/') ? {label: path.split('/')[6], benched: JSON.parse(init.body).benched, from: 3}
      : path === '/projects/p1/competitions/fig/keep-going' ? (keepGoingAnswer ?? {started: true, pid: 7, max_rounds: 5})
      : path === '/projects/p1/competitions/fig/ship-winner' ? {chat_id: 'c42', branch: 'compete/x/p1', label: 'P1', competition: shipAnswer ?? undefined}
      : path === '/chats/c42' ? {chat: {id: 'c42', project_id: 'p1', title: 'Ship P1', busy: true, archived: false, created_at: 0, updated_at: 0, last_text: '', error: ''}, messages: [], steps: []}
      : path === '/projects/p1/competitions-options' ? options
      : path === '/projects/p1/competitions/draft' ? {reply: 'Drafted it. Create it or keep refining.', model: 'claude:sonnet',
          draft: {title: 'Human model', build: 'The body the viewer draws.', judge_by: 'smoothness, accuracy', ready: true}}
      : path === '/projects/p1/competitions' && method === 'POST' ? {slug: 'new-one', setup_chat: 'c9'}
      : path === '/projects/p1/competitions/fig/start' ? {started: true, pid: 5}
      : path === '/projects/p1/competitions/fig/stop' ? {stopping: true}
      : path === '/projects/p1/competitions/fig/add-round' ? {max_rounds: 4}
      : path === '/projects/p1/competitions/fig/board' ? {posts: boardPosts, contribution: {P1: 2, 'P2-with-a-long-label': 0}, owner: 'you'}
      : path === '/projects/p1/competitions/fig/feedback' ? {targets: ['all', 'judge', 'P1', 'P2-with-a-long-label'], notes}
      : path === '/projects/p1/competitions/fig' ? board
      : path.startsWith('/projects/p1/competitions/fig/rounds/') ? competitor(Number(path.split('/')[6]), path.split('/')[6] !== '3')
      : path === '/projects/p1/competitions/new' ? {...setup, spec: {}, leaderboard: null, brief: '', rubric: '', events: []}
      : path === '/todos' ? {enabled: false, error: '', todos: []}
      : {};
    return {ok: true, status: 200, text: async () => JSON.stringify(body)};
  });
  jest.useFakeTimers();
});
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

type R = ReactTestRenderer.ReactTestRenderer;
const texts = (r: R) =>
  r.root
    .findAll(n => (n.type as unknown) === 'Text')
    .map(n => n.children.filter(c => typeof c === 'string').join(''))
    .join('|');
const flush = async () => {
  for (let i = 0; i < 5; i++) await ReactTestRenderer.act(async () => { await Promise.resolve(); });
};
const press = async (r: R, label: string) => {
  const all = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props.onPress === 'function');
  if (!all.length) throw new Error(`nothing labelled ${label}`);
  await ReactTestRenderer.act(async () => all[all.length - 1].props.onPress());
  await flush();
};
/** Send a message in the chat on screen (the new competition's page 2). */
const say = async (r: R, text: string) => {
  const chat = r.root.findAll(n => typeof n.props.onSend === 'function' && Array.isArray(n.props.items));
  await ReactTestRenderer.act(async () => { await chat[chat.length - 1].props.onSend({text, attachments: []}); });
  await flush();
};

const mount = async (el: React.ReactElement) => {
  let r!: R;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<Navigator root={el} />);
  });
  await flush();
  return r;
};

test('the status line and the change since last round', () => {
  expect(statusLine({status: 'running', round: 2, max_rounds: 3, winner: null})).toBe('round 2/3 · running');
  expect(statusLine({status: 'setup', round: 0, max_rounds: 3, winner: null})).toBe('setting up · 3 rounds');
  expect(statusLine({status: 'done', round: 3, max_rounds: 3, winner: 'P1'})).toBe('round 3/3 · P1 won');
  // Rolling: each competitor has its own count of judged entries.
  expect(statusLine({status: 'running', round: 5, max_rounds: 6, winner: null, rolling: true, judged: {P1: 5, P2: 3, P3: 4}}))
    .toBe('rolling · 3 to 5 judged so far');
  expect(statusLine({status: 'done', round: 6, max_rounds: 6, winner: 'P1', rolling: true, judged: {P1: 6, P2: 6}}))
    .toBe('rolling · 6 judged so far · P1 won');
  expect([fmtDelta(0.7), fmtDelta(-0.3), fmtDelta(0), fmtDelta(null)]).toEqual(['+0.7', '−0.3', '±0', null]);
});

test('a competition at work has a spinner; one being set up, over, or waiting for your scores has none', async () => {
  const r = await mount(<ProjectScreen projectId="p1" />);
  const spins = (label: RegExp) =>
    r.root.findAll(n => typeof n.type === 'string' && label.test(n.props.accessibilityLabel ?? ''))[0]
      .findAll(n => n.props.accessibilityLabel === 'Working').length > 0;
  expect([spins(/^Competition Stick figure/), spins(/^Competition Fresh one/)]).toEqual([true, false]);
  expect((['judging', 'awaiting_judge', 'done', 'stopped', 'failed'] as const).map(status => competitionWorking({status}))).toEqual([true, false, false, false, false]);
  expect(competitionWorking({status: 'running', awaiting: {round: 1, since: null, entries: 2}})).toBe(false);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the project page lists its competitions and opens one', async () => {
  const r = await mount(<ProjectScreen projectId="p1" />);
  expect(texts(r)).toContain('Competitions · 2');
  expect(texts(r)).toContain('P1 · opus · 8.6 of 9.0');
  expect(texts(r)).toContain('setting up · 3 rounds');
  await press(r, 'Competition Stick figure, round 2/3 · running');
  await press(r, 'Events');
  const s = texts(r);
  expect(s).toContain('round 2/3 · running');
  expect(s).toContain('8.6');
  expect(s).toContain('DQ');
  expect(s).toContain('+0.7');
  expect(s).toContain('Score by round');
  expect(s).toContain('Round 2 judged: P1 leads');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a project without competitions offers to add one', async () => {
  competitions = [];
  const r = await mount(<ProjectScreen projectId="p1" />);
  expect(texts(r)).not.toContain('Competitions ·');
  expect(texts(r)).toContain('Add a competition');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a scored row opens the competitor: its activity, then the verdict and evidence', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Rank 1, P1, 8.6 out of 10');
  expect(calls).toContain('/projects/p1/competitions/fig/rounds/2/P1');
  let s = texts(r);
  expect(s).toContain('P1 · opus');
  expect(s).toContain('round 2 · scored 7.9');
  expect(s).toContain('Activity · 12 turns · 30 tool calls');
  expect(s).not.toContain('python3 tools/shoot.py . out');            // the steps are in a closed tile
  // Top to bottom: the verdict, the final reply, the activity tile, the images.
  expect(s.indexOf('Judged · 7.9 / 10')).toBeLessThan(s.indexOf('Final reply'));
  expect(s.indexOf('Final reply')).toBeLessThan(s.indexOf('Activity · 12 turns'));
  expect(s.indexOf('Activity · 12 turns')).toBeLessThan(s.indexOf('Work in progress · 1'));
  await press(r, 'Show the activity');
  s = texts(r);
  expect(s).toContain('python3 tools/shoot.py . out');
  expect(s).toContain('Work in progress · 1');
  expect(s).toContain('Judged · 7.9 / 10');
  expect(s).toContain('Stiff in round two.');
  expect(s).toContain('Loosen up.');
  // Newest first: the final reply above the harness run.
  expect(s.indexOf('Submitted the figure.')).toBeLessThan(s.indexOf('Running the harness'));
  await press(r, 'Image front.png');
  const img = r.root.findAll(n => (n.type as unknown) === 'Image' && /evidence\?path=/.test(n.props.source?.uri ?? ''));
  expect(img[img.length - 1].props.source).toEqual({
    uri: 'http://srv:8140/projects/p1/competitions/fig/evidence?path=rounds%2F2%2FP1%2Fevidence%2Ffront.png',
    headers: {Authorization: 'Bearer tok'},
  });
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a round in progress lists every competitor live, and one opens its feed', async () => {
  board = {...full, round: 3, rounds: [1, 2, 3], live};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('Round 3 · in progress');
  expect(s).toContain('Leaderboard · after round 2');
  expect(s).toContain('working…');
  expect(s).toContain('harness failed');
  expect(s).toContain('2 self-check images');
  await press(r, 'P1, building');
  expect(calls).toContain('/projects/p1/competitions/fig/rounds/3/P1');
  s = texts(r);
  expect(s).toContain('round 3 · building · working…');
  expect(s).toContain('Working…');
  expect(s).toContain('Work in progress · 1');
  expect(s).not.toContain('Judged');
  // It polls while it is built.
  const n = () => calls.filter(c => c === '/projects/p1/competitions/fig/rounds/3/P1').length;
  const before = n();
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(4100); });
  await flush();
  expect(n()).toBeGreaterThan(before);
  // An earlier round, judged.
  await press(r, 'Round 1');
  expect(calls).toContain('/projects/p1/competitions/fig/rounds/1/P1');
  expect(texts(r)).toContain('Judged · 7.9 / 10');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('state words and the working or idle pulse', () => {
  expect(stateText({state: 'submitted', sha: 'abc1234'})).toBe('submitted abc1234');
  expect(stateText({state: 'scored', score: 8.6, dq: false})).toBe('scored 8.6');
  expect(stateText({state: 'harness_ok'})).toBe('harness ok');
  expect(pulse(1000, false, 1060)).toBe('working…');
  expect(pulse(1000, false, 1000 + 600)).toBe('idle 10 min');
  expect(pulse(1000, true, 5000)).toBe('finished');
  expect(pulse(null)).toBeNull();
});

test('the research map is behind the app bar action too, with who started where', async () => {
  board = {...full, research: {map: '# The idea space\n\nApproach **A1**: cache the pose.', approaches: 2,
    assignments: {P1: {id: 'A1', name: 'Cache the pose'}, 'P2-with-a-long-label': {id: 'A2', name: 'Fit a skeleton'}}}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'More');
  expect(texts(r)).toContain('2 approaches, one starting point each');
  await press(r, 'Research map');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  const s = texts(r);
  expect(s).toContain('STARTING POINTS');
  expect(s).toContain('A1 · Cache the pose');
  expect(s).toContain('The idea space');
  board = full;
  await ReactTestRenderer.act(async () => r.unmount());
});

test('brief and rubric are behind the app bar action', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'More');
  await press(r, 'Rubric');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(texts(r)).toContain('Proportions');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a competition in setup says the board is empty', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="new" title="Fresh one" />);
  expect(texts(r)).toContain('Not started yet');
  expect(texts(r)).toContain('Nothing has happened yet.');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('it polls quickly while running and slowly once done', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  const n = () => calls.filter(c => c === '/projects/p1/competitions/fig').length;
  const first = n();
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(4100); });
  await flush();
  expect(n()).toBe(first + 1);
  board = {...full, status: 'done', winner: 'P1'};
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(4100); });
  await flush();
  const after = n();
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(8000); });
  await flush();
  expect(n()).toBe(after);
  expect(texts(r)).toContain('P1 won');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('events read as sentences, with the model beside the label', () => {
  const m = {P1: 'opus', P3: 'local'};
  const say = (kind: string, who: string, text: string) => eventSentence({kind, who, text, round: 1}, m);
  expect(say('start', 'P1', 'claude:opus building')).toBe('P1 (opus) started building');
  expect(say('submitted', 'P1', '9f50ee1')).toBe('P1 (opus) handed in its work (commit 9f50ee1)');
  expect(say('submitted', 'P3', '834057d (no new commits)')).toBe('P3 (local) handed in nothing new: its branch has no changes');
  expect(say('harness', 'P1', 'exit 0')).toBe("P1 (opus)'s entry passed the screenshot test");
  expect(say('harness', 'P3', 'exit 2')).toBe("P3 (local)'s entry failed the screenshot test: disqualified");
  expect(say('judging', 'Fable', 'scoring entries')).toBe('Fable (judge) is scoring the entries');
  expect(say('scored', 'P1', '7.35')).toBe('P1 (opus) scored 7.35 / 10');
  expect(say('scored', 'P3', '0.00 DQ')).toBe('P3 (local) scored 0 / 10 — disqualified');
  expect(say('winner', 'P1', '9.10 ≥ 9.0')).toBe('P1 (opus) won with 9.1 / 10, reaching the target');
  expect(say('finished', 'compete', 'max rounds reached; best P1 8.60')).toBe('The last round is done. Best entry: P1 (opus) with 8.6 / 10');
  expect(say('stopped', 'compete', 'stopped by request')).toBe('The competition was stopped');
  expect(say('error', 'compete', 'RuntimeError()')).toBe('The competition hit a problem: RuntimeError()');
  expect(say('mystery', 'P2', 'something odd')).toBe('P2: something odd');
  const g = eventsByRound([{round: 1, text: 'a'}, {round: 2, text: 'b'}, {round: 1, text: 'c'}]);
  expect(g.map(x => [x.round, x.events.map(e => e.text)])).toEqual([[2, ['b']], [1, ['c', 'a']]]);
});

test('the board groups its events by round, newest first, below the leaderboard', async () => {
  board = {...full, spec: {roster: [{label: 'P1', model: 'opus'}]}, events: [
    {ts: '2026-12-06T17:00:00Z', round: 1, kind: 'start', who: 'P1', text: 'building'},
    {ts: '2026-12-06T18:00:00Z', round: 2, kind: 'scored', who: 'P1', text: '8.60'},
  ]};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Events');
  const s = texts(r);
  expect(s).toContain('P1 (opus) scored 8.6 / 10');
  expect(s.indexOf('Round 2|')).toBeLessThan(s.indexOf('Round 1|'));
  expect(s.indexOf('Leaderboard')).toBeGreaterThan(-1);
  expect(s.indexOf('Leaderboard')).toBeLessThan(s.indexOf('P1 (opus) scored'));
  expect(s.indexOf('P1 (opus) scored')).toBeLessThan(s.indexOf('P1 (opus) started building'));
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the zoom arithmetic: fit, clamp, zoom about a point, double tap', () => {
  const box = {width: 400, height: 800};
  const strip = fitted({width: 4000, height: 500}, box);
  expect(strip).toEqual({width: 400, height: 50});   // a wide strip fits the width
  expect(clampPan({x: 999, y: 999}, 1, strip, box)).toEqual({x: 0, y: 0});
  expect(clampPan({x: 999, y: -999}, 4, strip, box)).toEqual({x: 600, y: 0});
  // The spot under the fingers stays under them.
  const t = zoomAbout({x: 100, y: 0}, {x: 100, y: 0}, 1, {x: 0, y: 0}, 2);
  expect(t).toEqual({x: -100, y: 0});
  expect(doubleTapScale(1, strip, box)).toBe(8);      // fill the height, at most 8x
  expect(doubleTapScale(1, {width: 400, height: 600}, box)).toBe(2.5);
  expect(doubleTapScale(3, strip, box)).toBe(1);
});

test('the viewer pages through the grid with n / total', async () => {
  (globalThis as any).__windowWidth = 900;
  const paths = ['rounds/1/P1/selfcheck/a.png', 'rounds/1/P1/selfcheck/b.png', 'rounds/1/P1/selfcheck/c.png'];
  const r = await mount(<ImageViewerScreen projectId="p1" slug="fig" paths={paths} index={1} title="P1" />);
  expect(texts(r)).toContain('2 / 3 · P1');
  expect(texts(r)).toContain('b.png');
  await press(r, 'Next image');
  expect(texts(r)).toContain('3 / 3 · P1');
  await press(r, 'Next image');
  expect(texts(r)).toContain('3 / 3 · P1');
  const img = r.root.findAll(n => (n.type as unknown) === 'Image' && /selfcheck/.test(n.props.source?.uri ?? ''));
  expect(img.length).toBeGreaterThan(0);
  (globalThis as any).__windowWidth = undefined;
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a pinch zooms and stays zoomed while the page is drawn anew around it', async () => {
  const r = await mount(<ImageViewerScreen projectId="p1" slug="fig" paths={['a.png']} index={0} title="P1" />);
  const view = () => r.root.findAll(n => (n.type as unknown) === 'View' && n.props.accessibilityLabel === 'Image 1 of 1')[0];
  const shownScale = () => {
    const styles = view().findAll(n => typeof n.type === 'string').map(n => StyleSheet.flatten(n.props.style) as any);
    const by = styles.find(x => x?.transform)!.transform.find((x: any) => 'scale' in x).scale;
    return typeof by === 'number' ? by : by.__getValue();
  };
  const fingers = (gap: number, time: number) => {
    const touches = [{pageX: 200, pageY: 400 - gap / 2, identifier: 0}, {pageX: 200, pageY: 400 + gap / 2, identifier: 1}];
    const bank = touches.map(x => ({touchActive: true, startPageX: x.pageX, startPageY: x.pageY, startTimeStamp: 1, currentPageX: x.pageX, currentPageY: x.pageY,
      currentTimeStamp: time, previousPageX: x.pageX, previousPageY: x.pageY, previousTimeStamp: time - 1}));
    return {nativeEvent: {touches, pageX: 200, pageY: 400}, touchHistory: {touchBank: bank, numberActiveTouches: 2, indexOfSingleActiveTouch: -1, mostRecentTimeStamp: time}};
  };
  await ReactTestRenderer.act(async () => view().props.onResponderGrant(fingers(100, 2)));
  for (const [i, gap] of [120, 150, 200, 300].entries()) {
    await ReactTestRenderer.act(async () => view().props.onResponderMove(fingers(gap, 3 + i)));
    expect(shownScale()).toBeCloseTo(gap / 100);
  }
  expect(texts(r)).toContain('Double-tap to fit');
  await ReactTestRenderer.act(async () => view().props.onResponderRelease(fingers(300, 9)));
  expect(shownScale()).toBeCloseTo(3);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('feedback: the board lists your notes and sends a new one', async () => {
  board = {...full, spec: {roster: [{label: 'P1', model: 'opus'}]}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('Your feedback · 2');
  expect(s).toContain('To Judge');
  expect(s).toContain('To P1 (opus)');
  expect(s).toContain("applies from round 2's judging");
  expect(s).toContain("reached round 2's build");
  // Below the events.
  expect(s.indexOf('Round 2 judged')).toBeLessThan(s.indexOf('Your feedback'));
  await press(r, 'Feedback');
  await press(r, 'To P1 (opus)');
  const box = r.root.findAll(n => n.props.accessibilityLabel === 'Feedback text' && typeof n.props.onChangeText === 'function');
  await ReactTestRenderer.act(async () => box[box.length - 1].props.onChangeText('Try a thinner neck.'));
  await press(r, 'Send');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/feedback', method: 'POST', body: {to: 'P1', text: 'Try a thinner neck.'}});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a competitor page messages that competitor', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Rank 1, P1, 8.6 out of 10');
  await press(r, 'Message P1');
  const chip = r.root.findAll(n => n.props.accessibilityLabel === 'To P1 (opus)' && n.props.accessibilityState);
  expect(chip[chip.length - 1].props.accessibilityState.selected).toBe(true);
  const box = r.root.findAll(n => n.props.accessibilityLabel === 'Feedback text' && typeof n.props.onChangeText === 'function');
  await ReactTestRenderer.act(async () => box[box.length - 1].props.onChangeText('Keep going.'));
  await press(r, 'Send');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/feedback', method: 'POST', body: {to: 'P1', text: 'Keep going.'}});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a restarted competitor and where a note applies, in words', () => {
  expect(eventSentence({kind: 'resumed', who: 'P3', text: 'after an error: rate limited'}, {P3: 'local'}))
    .toBe('P3 (local) hit an error and was restarted: rate limited');
  expect(appliesText({applies: {builds: 3, judging: 2, seen: false}})).toBe("applies from round 3's build and round 2's judging");
  expect(appliesText({applies: {builds: null, judging: null, seen: false}})).toBe('no round left to see it');
});

test('the findings board: kinds, moderation, who used each post, and sorting', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('Findings board · 5');
  expect(s).toContain('Finding|P1 (opus) · round 2');
  expect(s).toContain('Awaiting judge review');
  expect(s).toContain('Dead end');
  expect(s).toContain('Open problem|Judge Fable · round 1');
  // Used by: only what a judge confirmed, its users as chips; a claim alone is not on the card.
  expect(s).toContain('Used by 1|P2-with-a-long-label');
  expect(s).not.toContain('claimed');
  expect(s).toContain('Removed by judge: About another entry.');
  expect(s).not.toContain('Copy P1.');
  // No hearts.
  expect(r.root.findAll(n => /^(Un)?[Ll]ike/.test(n.props.accessibilityLabel ?? '')).length).toBe(0);
  await press(r, 'Show the removed text');
  expect(texts(r)).toContain('Copy P1.');
  await press(r, 'Show the original');
  expect(texts(r)).toContain('My moving average in figure.js lags.');
  expect(texts(r)).toContain('Why: Named its own approach.');
  // Most used first by default (the only used post on top), Newest from the board's one sheet.
  s = texts(r);
  expect(s).toContain('Most used first');
  expect(s.indexOf('The z axis is right-handed.')).toBeLessThan(s.indexOf('Clamp the bone lengths.'));
  await press(r, 'Sort and category');
  await press(r, 'Newest first');
  s = texts(r);
  expect(s.indexOf('Clamp the bone lengths.')).toBeLessThan(s.indexOf('The z axis is right-handed.'));
  // A card's sheet: the confirmed use with the judge's note and round, the bare claim apart.
  await press(r, 'Finding by P1 (opus)');
  s = texts(r);
  expect(s).toContain('Used by 1');
  expect(s).toContain('confirmed by Judge');
  expect(s).toContain('round 2');
  expect(s).toContain('Claimed, not confirmed');
  expect(s).toContain('Tried it.');
  // Events still a tap away.
  await press(r, 'Events');
  expect(texts(r)).toContain('Round 2 judged: P1 leads');
  await ReactTestRenderer.act(async () => r.unmount());
});

test("a competitor's page shows its posts and its contribution", async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Rank 1, P1, 8.6 out of 10');
  const s = texts(r);
  expect(s).toContain('Board posts · 2');
  expect(s).toContain('Contribution: its posts were used 2 times by others');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a new competition: the form, its defaults, and what Create sends', async () => {
  const r = await mount(<NewCompetitionScreen projectId="p1" />);
  let s = texts(r);
  expect(s).toContain('New competition');
  expect(s).toContain('A local model with a rather long label');     // Claude against the local model
  const type = async (label: string, v: string) => {
    const f = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props.onChangeText === 'function');
    await ReactTestRenderer.act(async () => f[f.length - 1].props.onChangeText(v));
  };
  await press(r, 'Add a competitor');
  await press(r, 'Competitor P3: Claude sonnet');
  await press(r, 'Claude haiku');
  await type('Rounds', '4');
  const sw = r.root.findAll(n => n.props.accessibilityLabel === 'Research first: map the approaches, one starting point each' && typeof n.props.onValueChange === 'function');
  await ReactTestRenderer.act(async () => sw[sw.length - 1].props.onValueChange(true));
  await press(r, 'Researcher: Claude opus');
  await press(r, 'A local model with a rather long label');
  // Page 2: a chat drafts the title, what to build and how to judge.
  await press(r, 'Next');
  expect(texts(r)).toContain('Describe it');
  await say(r, 'A competition for the body the viewer draws');
  const asked = posts.find(p => p.path === '/projects/p1/competitions/draft');
  expect(asked?.body.messages).toEqual([{role: 'user', text: 'A competition for the body the viewer draws'}]);
  expect(asked?.body.settings.judge).toBe('Claude fable');
  expect(texts(r)).toContain('Drafted it. Create it or keep refining.');
  expect(texts(r)).toContain('Human model');                     // the draft's title, as the subtitle
  await press(r, 'Create');
  const sent = posts.find(p => p.path === '/projects/p1/competitions');
  expect(sent?.body).toEqual({
    title: 'Human model', build: 'The body the viewer draws.', judge_by: 'smoothness, accuracy',
    competitors: [{kind: 'claude', model: 'opus'}, {kind: 'gateway', model: 'local:a-local-model-with-a-long-name'}, {kind: 'claude', model: 'haiku'}],
    judge: 'fable', rounds: 4, target: 9, minutes: 60, best_ball: false, rolling: false, research: true, research_model: 'local:a-local-model-with-a-long-name', research_kind: 'gateway', auto_start: true,
  });
  await ReactTestRenderer.act(async () => r.unmount());
});

test('setting up links to its chat; ready offers Start; a dead runner says so', async () => {
  board = {...full, status: 'setup', round: 0, leaderboard: null, setup_chat: 'c9', runner: {alive: false, pid: null, stopping: false}};
  let r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('setting up · 3 rounds');
  expect(texts(r)).toContain('Open the setup chat');
  expect(texts(r)).not.toContain('Ready to start.');
  await ReactTestRenderer.act(async () => r.unmount());

  board = {...full, status: 'ready', round: 0, leaderboard: null, runner: {alive: false, pid: null, stopping: false}};
  r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('Ready to start.');
  await press(r, 'Start');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/start', method: 'POST', body: undefined});
  await ReactTestRenderer.act(async () => r.unmount());

  board = {...full, runner: {alive: false, pid: null, stopping: false}};
  r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('round 2/3 · running · runner not running');
  expect(texts(r)).toContain('The runner is not running');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the menu stops after this round and adds a round', async () => {
  board = {...full, runner: {alive: true, pid: 5, stopping: false}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).not.toContain('Start');
  await press(r, 'More');
  await press(r, 'Stop after this round');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/stop', method: 'POST', body: undefined});
  await press(r, 'More');
  await press(r, 'Add a round');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/add-round', method: 'POST', body: undefined});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('end competition: asks first, ends it at once, and then reads as ended with keep going', async () => {
  board = {...full, runner: {alive: true, pid: 5, stopping: false}};
  const {Alert} = require('react-native');
  const asked: any[] = [];
  const spy = jest.spyOn(Alert, 'alert').mockImplementation((...a: any[]) => {
    asked.push(a);
    a[2][1].onPress();
  });
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'More');
  const s = texts(r);
  expect(s).toContain('Stop after this round');
  expect(s).toContain('Finishes and judges the round in progress, then stops');
  expect(s).toContain('Stops everything now; builds in progress are not judged');
  await press(r, 'End competition');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  expect(asked[0][0]).toBe('End now?');
  expect(asked[0][1]).toBe('Builds in progress are stopped and not judged; everything judged so far is kept.');
  expect(asked[0][2][1].style).toBe('destructive');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/end', method: 'POST', body: undefined});
  spy.mockRestore();
  await ReactTestRenderer.act(async () => r.unmount());

  // Ended: the subtitle says so, Keep going is offered, End is gone from the menu.
  board = {...full, status: 'ended', round: 1, ended: {at: '2026-12-12T10:00:00Z', reason: 'ended by the owner', round: 1}, runner: {alive: false, pid: null, stopping: false}};
  const e = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  const t2 = texts(e);
  expect(t2).toContain('Ended by you · round 1');
  expect(t2).toContain('Keep going');
  expect(t2).not.toContain('Start');
  await press(e, 'More');
  expect(texts(e)).not.toContain('End competition');
  expect(texts(e)).toContain('Add a round and go on');
  await ReactTestRenderer.act(async () => e.unmount());
});

test('an ended competition is in the finished list, said plainly', () => {
  const {finishedResult} = require('../src/competitions/ActiveCompetitions');
  const {statusLine} = require('../src/api/competitions');
  const c = {...summary, status: 'ended', round: 2, ended: {round: 1}, top: {label: 'P1', model: 'opus', score: 7.9, dq: false}};
  expect(finishedResult(c)).toBe('Ended by you · round 1 · best P1 7.9');
  expect(statusLine(c)).toBe('Ended by you · round 1');
  expect(finishedResult({...c, top: null})).toBe('Ended by you · round 1');
});

test('while it builds: no verdict yet, how it is doing, its latest step on the closed tile, and the tile closes on another round', async () => {
  board = {...full, round: 3, rounds: [1, 2, 3], live};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'P1, building');
  let s = texts(r);
  expect(s).toContain('Not judged yet.');
  expect(s).toContain('Working… · 12 turns · 30 tool calls');
  expect(s).toContain('Final reply: Submitted the figure.');
  expect(s).not.toContain('|Final reply|');                          // no Final reply section while building
  await press(r, 'Show the activity');
  expect(texts(r)).toContain('Running the harness on my figure.');
  await press(r, 'Round 1');
  s = texts(r);
  expect(s).not.toContain('Running the harness on my figure.');      // closed again on another round
  expect(s).toContain('Judged · 7.9 / 10');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a long finished run: 60 steps until Show older, clamped until tapped, and no polling', async () => {
  const many = Array.from({length: 130}, (_, i) => ({n: 130 - i, ts: '2026-12-06T22:00:00Z', kind: 'text', text: `Step ${130 - i}. ` + 'x'.repeat(400)}));
  const finished = {...competitor(2, false), current: true, state: 'harness_ok',
    activity: {...competitor(2, false).activity, finished: true, steps: many}};
  (globalThis as any).fetch = ((real: any) => async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    if (path === '/projects/p1/competitions/fig/rounds/2/P1') {
      calls.push(path);
      return {ok: true, status: 200, text: async () => JSON.stringify(finished)};
    }
    return real(url, init);
  })((globalThis as any).fetch);
  const {default: CompetitorScreen} = require('../src/competitions/CompetitorScreen');
  const r = await mount(<CompetitorScreen projectId="p1" slug="fig" label="P1" title="Fig" rounds={[1, 2]} round={2} />);
  await press(r, 'Show the activity');
  const rows = () => r.root.findAll(n => typeof n.props.accessibilityLabel === 'string' && n.props.accessibilityLabel.startsWith('Said') && typeof n.props.onPress === 'function');
  const n0 = calls.filter(c => c.endsWith('/rounds/2/P1')).length;
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(65000); });
  await flush();
  expect(calls.filter(c => c.endsWith('/rounds/2/P1')).length).toBe(n0);   // finished: not polled
  expect(texts(r)).toContain('Show older (70 more)');
  // The first rows are clamped to 3 lines; a tap shows the whole step.
  const first = r.root.findAll(n => (n.type as unknown) === 'Text' && typeof n.children[0] === 'string' && (n.children[0] as string).startsWith('Step 130.'));
  expect(first[0].props.numberOfLines).toBe(3);
  await ReactTestRenderer.act(async () => rows()[0].props.onPress());
  const after = r.root.findAll(n => (n.type as unknown) === 'Text' && typeof n.children[0] === 'string' && (n.children[0] as string).startsWith('Step 130.'));
  expect(after[0].props.numberOfLines).toBeUndefined();
  await press(r, 'Show older steps, 70 more');
  expect(texts(r)).toContain('Show older (10 more)');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('dismissing the menu shows nothing else; Brief opens once the menu has gone', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'More');
  expect(texts(r)).toContain('Add a round');
  // Dismissed: the sheet slides away, and nothing of the rubric or brief is drawn meanwhile.
  const sheets = () => r.root.findAll(n => typeof n.props.onClose === 'function' && 'open' in n.props && n.props.title !== undefined);
  const menuSheet = sheets().find(n => n.props.open)!;
  await ReactTestRenderer.act(async () => menuSheet.props.onClose());
  expect(texts(r)).not.toContain('Proportions');
  expect(texts(r)).not.toContain('Draw it.');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(500); });
  expect(texts(r)).not.toContain('Proportions');
  // Brief: the menu closes first, then the brief alone.
  await press(r, 'More');
  await press(r, 'Brief');
  expect(sheets().filter(n => n.props.open).length).toBe(0);
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(sheets().filter(n => n.props.open).map(n => n.props.title)).toEqual(['Brief']);
  expect(texts(r)).toContain('Draw it.');
  expect(texts(r)).not.toContain('Proportions');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('an empty findings board says what will appear, and the page opens on Events', async () => {
  const {boardEmpty} = require('../src/competitions/CompetitionScreen');
  expect(boardEmpty({round: 2, status: 'running'})).toContain('from round 3 (a competitor that starts or rebuilds its round 2 build now can post already)');
  expect(boardEmpty({round: 0, status: 'setup'})).toContain('as they build');
  const saved = boardPosts.splice(0, boardPosts.length);
  try {
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
    expect(texts(r)).toContain('Findings board · 0');
    const tab = r.root.findAll(n => n.props.accessibilityRole === 'tab' && n.props.accessibilityLabel === 'Events');
    expect(tab[0].props.accessibilityState.selected).toBe(true);
    await press(r, 'Board');
    expect(texts(r)).toContain('No posts yet. Competitors post findings and dead ends about the problem from round 3');
    await ReactTestRenderer.act(async () => r.unmount());
  } finally {
    boardPosts.push(...saved);
  }
});

test('while judging: a panel per judge, its feed a tap away, and the competitor page says it is being judged', async () => {
  board = {...full, status: 'judging', judging: judgingNow, spec: {judges: [{name: 'Fable', model: 'fable'}]}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('Fable is scoring round 2');
  expect(s).toContain('working…');
  expect(s).toContain('for 12 min');
  expect(s).toContain('Screenshots opened: 28 of 34');
  expect(s).toContain('P1 8/17 · P2-with-a-long-label 17/17');
  expect(s).toContain('/x/rounds/2/P3/evidence/back-squat.png');
  expect(s).not.toContain('How round');                                 // only once judging is over
  // Its whole feed.
  await press(r, 'Judge Fable, scoring round 2');
  expect(calls).toContain('/projects/p1/competitions/fig/rounds/2/judge/Fable');
  s = texts(r);
  expect(s).toContain('Judge Fable · fable');
  expect(s).toContain('Screenshots opened: 28 of 34');
  await ReactTestRenderer.act(async () => r.unmount());

  // The competitor page.
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  (globalThis as any).fetch = ((real: any) => async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    if (path === '/projects/p1/competitions/fig/rounds/2/P1') {
      return {ok: true, status: 200, text: async () => JSON.stringify({...competitor(2, false), current: true, status: 'judging', state: 'harness_ok'})};
    }
    return real(url, init);
  })((globalThis as any).fetch);
  await press(r2, 'Rank 1, P1, 8.6 out of 10');
  expect(texts(r2)).toContain('Being judged: Fable has looked at 8 of its 17 images');
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('after judging, how the round was judged is one tap away', async () => {
  board = {...full, spec: {judges: [{name: 'Fable', model: 'fable'}]}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).not.toContain('is scoring');
  await press(r, 'How round 2 was judged');
  expect(calls).toContain('/projects/p1/competitions/fig/rounds/2/judge/Fable');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a finished competition: its result, the winner to ship, and keep going', async () => {
  board = {...full, status: 'done', round: 3, max_rounds: 3, winner: 'P1', runner: {alive: false, pid: null, stopping: false},
    leaderboard: {...full.leaderboard, entries: [{...entries[0], score: 9.2}, entries[1]]}, target: 9};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('Winner: P1 (opus), 9.2 / 10, branch compete/x/p1 · abc1234');
  expect(s).toContain("Winner's branch: compete/x/p1 · abc1234");
  await press(r, 'Copy the branch');
  expect(await require('@react-native-clipboard/clipboard').default.getString()).toBe('compete/x/p1');
  await press(r, 'Ship the winner');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/ship-winner', method: 'POST', body: undefined});
  await ReactTestRenderer.act(async () => r.unmount());

  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  const f = r2.root.findAll(n => n.props.accessibilityLabel === 'More rounds' && typeof n.props.onChangeText === 'function');
  await ReactTestRenderer.act(async () => f[f.length - 1].props.onChangeText('2'));
  await press(r2, 'Keep going');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/keep-going', method: 'POST', body: {rounds: 2}});
  // Feedback still goes; it says when it applies.
  await press(r2, 'Feedback');
  expect(texts(r2)).toContain('The competition has finished: this applies if you keep going.');
  // Add a round stays in the menu.
  await press(r2, 'More');
  expect(texts(r2)).toContain('Add a round');
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('the result says when the target was not reached, and the list row names the winner', () => {
  const lb = {entries: [{rank: 1, label: 'P1', model: 'opus', score: 7.9, dq: false, delta: null}], history: []};
  expect(resultLine({winner: 'P1', round: 3, target: 9, leaderboard: lb as any}))
    .toBe('Finished after 3 rounds; best: P1 (opus) 7.9 / 10, target 9.0 not reached');
  const {leaderLine} = require('../src/competitions/CompetitionsSection');
  expect(leaderLine({...summary, status: 'done', winner: 'P1'})).toBe('Winner: P1 · opus · 8.6');
});

test('add a competitor mid-competition, sit one out, and their chips', async () => {
  board = {...full, round: 2, live: [
    {...live[0], round: 2, joined: 2},
    {...live[1], round: 2, benched: true},
  ]};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('joined round 2');
  expect(s).toContain('benched');
  await press(r, 'More');
  expect(texts(r)).toContain('Joins from round 3');
  await press(r, 'Add a competitor');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(texts(r)).toContain('Joins from round 3, on its own branch');
  await press(r, 'A local model with a rather long label');
  const lean = r.root.findAll(n => n.props.accessibilityLabel === 'Lean mode (for small context windows)' && 'value' in n.props);
  expect(lean[lean.length - 1].props.value).toBe(true);                // a 32k model: lean by default
  await press(r, 'Add');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/roster', method: 'POST', body: {model: 'local:a-local-model-with-a-long-name', lean: true}});
  await ReactTestRenderer.act(async () => r.unmount());

  // Sit one out and swap its model, from its settings.
  board = {...full, spec: {roster: [{label: 'P1', kind: 'claude', model: 'opus'}, {label: 'P2', kind: 'gateway', model: 'local:a-local-model-with-a-long-name', context: 32768, lean: true}]}};
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r2, 'Rank 1, P1, 8.6 out of 10');
  await press(r2, 'Settings');
  expect(texts(r2)).toContain('Changes apply from round 3');
  expect(texts(r2)).not.toContain('Context window');                    // a Claude model: no limits to set
  await press(r2, 'Model: Claude opus');
  await press(r2, 'Claude sonnet');
  const sw = r2.root.findAll(n => n.props.accessibilityLabel === 'Sit out' && typeof n.props.onValueChange === 'function');
  await ReactTestRenderer.act(async () => sw[sw.length - 1].props.onValueChange(true));
  await press(r2, 'Save');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/roster/P1', method: 'PATCH', body: {model: 'claude:sonnet', benched: true}});
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('disqualify a bracket competitor for good, after a yes', async () => {
  const {Alert} = require('react-native');
  const ask = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  board = {...full, format: 'bracket', spec: {roster: [{label: 'P1', kind: 'claude', model: 'opus'}]}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Rank 1, P1, 8.6 out of 10');
  await press(r, 'Settings');
  await press(r, 'Disqualify P1');
  const path = '/projects/p1/competitions/fig/roster/P1/disqualify';
  expect(posts.some(p => p.path === path)).toBe(false);
  const buttons = ask.mock.calls[ask.mock.calls.length - 1][2] as {text: string; onPress?: () => Promise<void>}[];
  await ReactTestRenderer.act(async () => buttons.find(b => b.text === 'Disqualify')!.onPress!());
  expect(posts.some(p => p.path === path && p.method === 'POST')).toBe(true);
  ask.mockRestore();
  await ReactTestRenderer.act(async () => r.unmount());

  board = {...full, format: 'bracket', live: [{...live[0], disqualified: 'disqualified by the owner'}, live[1]]};
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r2)).toContain('disqualified');
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('a bracket says a newcomer joins next season, and an arena after the next round', async () => {
  const join = {when: 'joins next season (season 4)', wait: "Season 3 is in progress, so it won't play until season 4.", season: 4, from: 'season 4'};
  board = {...full, round: 2, format: 'bracket', join, live: [{...live[0], round: 2, joined_season: 4}, live[1]]};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('from season 4');
  await press(r, 'More');
  expect(texts(r)).toContain('Joins next season (season 4)');
  await press(r, 'Add a competitor');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(texts(r)).toContain("Joins next season (season 4), on its own branch, with the brief, the rubric and the board. Season 3 is in progress, so it won't play until season 4.");
  await ReactTestRenderer.act(async () => r.unmount());
  const say = (kind: string, text: string) => eventSentence({kind, who: 'P9', text, round: 7}, {P9: 'sonnet'});
  expect(say('joined', "claude:sonnet joins next season (season 4). Season 3 is in progress, so it won't play until season 4."))
    .toBe('P9 (sonnet) joins next season (season 4)');
  expect(say('joined', 'claude:sonnet joins after round 2. Round 2 is being played, so it won\'t play until round 3.'))
    .toBe('P9 (sonnet) joins after round 2');
  expect(say('benched', 'sits out from season 4')).toBe('P9 (sonnet) sits out from season 4');
});

test('joining and sitting out read as sentences', () => {
  const say = (kind: string, text: string) => eventSentence({kind, who: 'P5', text, round: 2}, {P5: 'local:qwen'});
  expect(say('joined', 'gateway:local:qwen joins from round 3')).toBe('P5 (local:qwen) joined the competition, from round 3');
  expect(say('benched', 'sits out from round 3')).toBe('P5 (local:qwen) sits out from round 3');
  expect(say('unbenched', 'is back from round 4')).toBe('P5 (local:qwen) is back from round 4');
});

const rollingBoard = () => ({
  ...full, status: 'running', round: 4, rolling: true, judged: {P1: 3, 'P2-with-a-long-label': 1},
  spec: {judges: [{name: 'Fable', model: 'fable'}], rolling: true},
  live: [{...live[0], round: 4, state: 'judging'}, {...live[1], round: 2, state: 'building', active_at: now - 5}],
  judging: {...judgingNow, round: 4, rolling: true, batch: 7, entries: [{label: 'P1', round: 4}]},
});

test('rolling rounds: each row in its own round, the batch being judged, and the subtitle', async () => {
  board = rollingBoard();
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  const s = texts(r);
  expect(s).toContain('rolling · 1 to 3 judged so far');
  expect(s).toContain('In progress · each at its own pace');
  expect(s).toContain('round 4 · judging');
  expect(s).toContain('round 2 · building');
  expect(s).toContain('Fable is scoring P1 round 4');
  await press(r, 'Judge Fable, scoring P1 round 4');
  expect(calls).toContain('/projects/p1/competitions/fig/rounds/4/judge/Fable');
  await ReactTestRenderer.act(async () => r.unmount());

  // Bail and traces from a row act on that competitor's own round, not the furthest one.
  const {Alert} = require('react-native');
  const spy = jest.spyOn(Alert, 'alert').mockImplementation((...a: any[]) => a[2][1].onPress());
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  const row = r2.root.findAll(n => n.props.accessibilityLabel === 'P2-with-a-long-label, round 2 · building' && typeof n.props.onLongPress === 'function');
  await ReactTestRenderer.act(async () => row[row.length - 1].props.onLongPress());
  await flush();
  expect(texts(r2)).toContain('Download its traces (round 1)');
  await press(r2, 'Bail: stop its build now');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/rounds/2/P2-with-a-long-label/bail', method: 'POST', body: undefined});
  spy.mockRestore();
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('rolling rounds is a switch on the settings sheet', async () => {
  board = {...full, spec: {timeout_min: 60}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'More');
  await press(r, 'Settings');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  const sw = r.root.findAll(n => n.props.accessibilityLabel === 'Rolling rounds: each competitor at its own pace' && typeof n.props.onValueChange === 'function');
  await ReactTestRenderer.act(async () => sw[sw.length - 1].props.onValueChange(true));
  await press(r, 'Save');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig', method: 'PATCH', body: {timeout_min: 60, target: 9, max_rounds: 3, best_ball: false, rolling: true, board_mode: 'categories', selfchecks_per_build: 0}});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('competition settings, best ball by hand with undo, and model changes in the history', async () => {
  board = {...full, spec: {timeout_min: 60, start_from: 'P1'},
    leaderboard: {...full.leaderboard, history: [
      {round: 1, label: 'P1', score: 7.9, model: 'opus'}, {round: 2, label: 'P1', score: 8.6, model: 'sonnet'},
      {round: 1, label: 'P2-with-a-long-label', score: 6, model: 'local'}, {round: 2, label: 'P2-with-a-long-label', score: 0, dq: true, model: 'local'}]},
    events: [...(full.events ?? []), {round: 2, kind: 'best_ball', who: 'P1', text: "everyone starts round 2 from P1's entry (7.9)"}]};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r);
  expect(s).toContain('Next round starts everyone from P1 (opus): the others');
  // The model under the label, a change marked on its round, best ball under the round's number.
  const labelled = (l: string) => r.root.findAll(n => n.props.accessibilityLabel === l).length > 0;
  expect(labelled('P1 round 2: 8.6, now sonnet')).toBe(true);
  expect(labelled('P1 round 1: 7.9')).toBe(true);
  expect(labelled('P2-with-a-long-label round 2: disqualified')).toBe(true);
  expect(labelled("Round 2, started from P1's entry")).toBe(true);
  expect(s).toContain('from P1');
  await press(r, 'Undo');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/start-from', method: 'DELETE', body: undefined});
  await press(r, 'More');
  await press(r, 'Settings');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  const f = r.root.findAll(n => n.props.accessibilityLabel === 'Minutes a round' && typeof n.props.onChangeText === 'function');
  await ReactTestRenderer.act(async () => f[f.length - 1].props.onChangeText('90'));
  const bb = r.root.findAll(n => n.props.accessibilityLabel === 'Best ball: everyone starts each round from the leader' && typeof n.props.onValueChange === 'function');
  await ReactTestRenderer.act(async () => bb[bb.length - 1].props.onValueChange(true));
  await press(r, 'Save');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig', method: 'PATCH', body: {timeout_min: 90, target: 9, max_rounds: 3, best_ball: true, board_mode: 'categories', selfchecks_per_build: 0}});
  await ReactTestRenderer.act(async () => r.unmount());

  // Best ball by hand, from a competitor's page: it asks first.
  const {Alert} = require('react-native');
  const spy = jest.spyOn(Alert, 'alert').mockImplementation((...a: any[]) => a[2][1].onPress());
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r2, 'Rank 1, P1, 8.6 out of 10');
  await press(r2, 'Everyone starts next round from P1');
  expect(spy.mock.calls[0][1]).toContain('kept as a tag');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/start-from', method: 'POST', body: {label: 'P1'}});
  spy.mockRestore();
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('best ball, a changed setup and changed settings read as sentences', () => {
  const m = {P1: 'opus', P3: 'local'};
  expect(eventSentence({kind: 'best_ball', who: 'P1', text: "everyone starts round 3 from P1's entry (7.3)", round: 3}, m))
    .toBe("Best ball: everyone starts round 3 from P1 (opus)'s entry (7.3 / 10)");
  expect(eventSentence({kind: 'config', who: 'P3', text: 'model local → claude:sonnet from round 4', round: 3}, m))
    .toBe('P3 (local) changes: model local → claude:sonnet from round 4');
  expect(eventSentence({kind: 'settings', who: 'you', text: 'minutes per round 60 → 90 from round 4', round: 3}, m))
    .toBe('Settings changed: minutes per round 60 → 90 from round 4');
});

test('bail: from a building competitor\'s page and from its row\'s long-press menu, asking first', async () => {
  const {Alert} = require('react-native');
  const spy = jest.spyOn(Alert, 'alert').mockImplementation((...a: any[]) => a[2][1].onPress());
  board = {...full, round: 3, rounds: [1, 2, 3], live};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  // The long-press menu on a live row: everything for that competitor.
  const row = r.root.findAll(n => n.props.accessibilityLabel === 'P1, building' && typeof n.props.onLongPress === 'function');
  await ReactTestRenderer.act(async () => row[row.length - 1].props.onLongPress());
  await flush();
  let s = texts(r);
  for (const want of ['Bail: stop its build now', 'Settings', 'Message P1', 'Everyone starts next round from P1', 'Sit out from next round']) {
    expect(s).toContain(want);
  }
  await press(r, 'Bail: stop its build now');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(spy.mock.calls[0][0]).toBe("Stop P1's build now?");
  expect(spy.mock.calls[0][1]).toBe('Its work so far is handed in and judged. It is not a disqualification.');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/rounds/3/P1/bail', method: 'POST', body: undefined});
  // A competitor that is not building has no Bail.
  const other = r.root.findAll(n => n.props.accessibilityLabel === 'P2-with-a-long-label, harness failed' && typeof n.props.onLongPress === 'function');
  await ReactTestRenderer.act(async () => other[other.length - 1].props.onLongPress());
  await flush();
  expect(texts(r)).toContain('Message P2-with-a-long-label');
  // Message from the menu: the feedback sheet, to that competitor.
  await press(r, 'Message P2-with-a-long-label');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  const chip = r.root.findAll(n => n.props.accessibilityLabel?.startsWith?.('To P2-with-a-long-label') && n.props.accessibilityState);
  expect(chip[chip.length - 1].props.accessibilityState.selected).toBe(true);
  await ReactTestRenderer.act(async () => r.unmount());

  // From the competitor's own page, while it builds.
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r2, 'P1, building');
  await press(r2, "Bail: stop P1's build now");
  expect(posts.filter(p => p.path.endsWith('/rounds/3/P1/bail')).length).toBe(2);
  spy.mockRestore();
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('a bailed build reads as a sentence', () => {
  expect(eventSentence({kind: 'bailed', who: 'P3', text: 'stopped by the owner after 42 min', round: 3}, {P3: 'local'}))
    .toBe('P3 (local) was stopped by you after 42 min; its work so far is handed in');
});

test('keep going hides the finished tiles at once and shows the next round starting', async () => {
  const finished = {...full, status: 'done', round: 3, max_rounds: 3, winner: 'P1', runner: {alive: false, pid: null, stopping: false},
    leaderboard: {...full.leaderboard, round: 3, entries: [{...entries[0], score: 9.2}, entries[1]]}, target: 9,
    live: [{...live[0], round: 3, state: 'scored'}, {...live[1], round: 3, state: 'scored'}]};
  board = finished;
  const running = {...finished, status: 'running', winner: null, max_rounds: 4, runner: {alive: true, pid: 7, stopping: false}};
  keepGoingAnswer = {started: true, pid: 7, max_rounds: 4, competition: running};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('Ship the winner');
  board = running;                                       // what a poll reads now: the server flipped it first
  await press(r, 'Keep going');
  const s = texts(r);
  expect(s).not.toContain('Winner: P1');
  expect(s).not.toContain('Ship the winner');
  expect(s).not.toContain('Keep going: more rounds');
  expect(s).toContain('round 4/4 · starting');
  expect(s).toContain('Round 4 · starting');
  expect(s).toContain('waiting');
  // It polls every 4 s from now.
  const n = () => calls.filter(c => c === '/projects/p1/competitions/fig').length;
  const before = n();
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(4100); });
  await flush();
  expect(n()).toBeGreaterThan(before);
  keepGoingAnswer = null;
  await ReactTestRenderer.act(async () => r.unmount());
});

test('keep going that fails puts the finished state back and says why', async () => {
  const {Alert} = require('react-native');
  const spy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  board = {...full, status: 'done', round: 3, max_rounds: 3, winner: 'P1', runner: {alive: false, pid: null, stopping: false},
    leaderboard: {...full.leaderboard, entries: [{...entries[0], score: 9.2}, entries[1]]}, target: 9};
  keepGoingAnswer = {error: 'a runner is already running for this competition'};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Keep going');
  expect(spy).toHaveBeenCalledWith('Party', 'a runner is already running for this competition');
  expect(texts(r)).toContain('Ship the winner');
  expect(texts(r)).not.toContain('starting');
  keepGoingAnswer = null;
  spy.mockRestore();
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the Competitions tab says plainly when the server is older than the app, with a retry', async () => {
  const {ActiveCompetitions, useActiveCompetitions, activeLine} = require('../src/competitions/ActiveCompetitions');
  let status = 404;
  (globalThis as any).fetch = ((real: any) => async (url: string, init: any) => {
    if (url.replace('http://srv:8140', '').split('?')[0] === '/competitions') {
      return status === 200
        ? {ok: true, status: 200, text: async () => JSON.stringify([{...summary, project_id: 'p1'}])}
        : {ok: false, status, text: async () => JSON.stringify({detail: 'Not Found'})};
    }
    return real(url, init);
  })((globalThis as any).fetch);
  let line: string | undefined;
  function Tab() {
    const data = useActiveCompetitions();
    line = activeLine(data.list);
    return <ActiveCompetitions data={data} onOpen={() => {}} />;
  }
  const r = await mount(<Tab />);
  let s = texts(r);
  expect(s).toContain('This server does not know about competitions yet: it is older than the app.');
  expect(s).not.toContain('Not Found');
  expect(line).toBeUndefined();                                      // not "None running"
  status = 200;
  await press(r, 'Try again');
  s = texts(r);
  expect(s).toContain('Stick figure');
  expect(s).not.toContain('older than the app');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the Competitions tab: finished ones in a collapsed section that remembers, with how each came out', async () => {
  const {ActiveCompetitions, useActiveCompetitions, activeLine, finishedResult} = require('../src/competitions/ActiveCompetitions');
  const now = new Date().toISOString();
  const won = {...summary, slug: 'won', title: 'Won one', status: 'done', winner: 'P2', target: 9, top: {label: 'P2', model: 'sonnet', score: 9.1, dq: false}, project_id: 'p1', updated: now};
  const short = {...summary, slug: 'short', title: 'Short one', status: 'done', winner: 'P1', target: 9, top: {label: 'P1', model: 'opus', score: 7.9, dq: false}, project_id: 'p1', updated: now};
  const going = {...summary, project_id: 'p1'};
  let all: any[] = [going, won, short];
  (globalThis as any).fetch = ((real: any) => async (url: string, init: any) => {
    if (url.replace('http://srv:8140', '').split('?')[0] === '/competitions') {
      return {ok: true, status: 200, text: async () => JSON.stringify(all)};
    }
    return real(url, init);
  })((globalThis as any).fetch);
  expect(finishedResult(won)).toBe('Winner: P2 · sonnet · 9.1');
  expect(finishedResult(short)).toBe('Best P1 7.9 · target not reached');
  let line: string | undefined;
  function Tab() {
    const data = useActiveCompetitions();
    line = activeLine(data.list);
    return <ActiveCompetitions data={data} onOpen={() => {}} />;
  }
  let r = await mount(<Tab />);
  let s = texts(r);
  expect(line).toBe('1 running');
  expect(s).toContain('Finished · 2');
  expect(s).not.toContain('Won one');                                    // collapsed
  await press(r, 'Show finished competitions');
  s = texts(r);
  expect(s).toContain('Won one');
  expect(s).toContain('Winner: P2 · sonnet · 9.1');
  expect(s).toContain('Best P1 7.9 · target not reached');
  expect(s).toContain('today');
  await ReactTestRenderer.act(async () => r.unmount());
  // Remembered.
  r = await mount(<Tab />);
  expect(texts(r)).toContain('Won one');
  await press(r, 'Hide finished competitions');
  await ReactTestRenderer.act(async () => r.unmount());
  // Nothing running: it says so, and the finished ones show.
  all = [won, short];
  r = await mount(<Tab />);
  s = texts(r);
  expect(s).toContain('Nothing is running. 2 finished competitions are below');
  expect(s).toContain('Won one');
  expect(line).toBe('None running');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a running competition does not show an old winner under its goal', async () => {
  board = {...full, status: 'running', winner: 'P2'};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).not.toContain('winner P2');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('once the winner is shipping, the outcome moves to the leaderboard heading', async () => {
  const done = {...full, status: 'done', round: 3, max_rounds: 3, winner: 'P1', target: 9, runner: {alive: false, pid: null, stopping: false},
    leaderboard: {...full.leaderboard, entries: [{...entries[0], score: 8.6}, entries[1]]}};
  board = done;
  shipAnswer = {...done, shipping: {chat: 'c42', label: 'P1', sha: 'abc1234', branch: 'compete/x/p1', started: '2026-12-07T10:00:00Z'}};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('Ship the winner');
  board = shipAnswer;
  await press(r, 'Ship the winner');
  await ReactTestRenderer.act(async () => r.unmount());
  // Back on the board (the ship chat was pushed over it): the handled layout.
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  let s = texts(r2);
  expect(s).not.toContain("Winner's branch");
  expect(s).toContain('Shipping P1 →');
  expect(s).toContain('Best: P1 (opus) 8.6 · target not reached');
  expect(s).toContain('Keep going:');
  expect(s).not.toContain('more rounds on the same branches');            // the compact row, not the card
  await press(r2, 'Shipping P1: open its chat');
  expect(calls).toContain('/chats/c42');
  await ReactTestRenderer.act(async () => r2.unmount());
  const r3 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r3, 'More');
  expect(texts(r3)).toContain('Ship the winner again');
  await ReactTestRenderer.act(async () => r3.unmount());
  // A new winner: the big card is back for it.
  board = {...shipAnswer, winner: 'P2-with-a-long-label', leaderboard: {...full.leaderboard, entries: [{...entries[1], dq: false, score: 9.3, sha: 'fff9999', branch: 'compete/x/p2'}, entries[0]]}};
  const r4 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  s = texts(r4);
  expect(s).toContain("Winner's branch: compete/x/p2 · fff9999");
  expect(s).not.toContain('Shipping P1');
  shipAnswer = null;
  await ReactTestRenderer.act(async () => r4.unmount());
});

test('the picker groups models by provider; a Codex or Gemini competitor is sent by its id; up to 12; auto-start can be turned off', async () => {
  const r = await mount(<NewCompetitionScreen projectId="p1" />);
  const type = async (label: string, v: string) => {
    const f = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props.onChangeText === 'function');
    await ReactTestRenderer.act(async () => f[f.length - 1].props.onChangeText(v));
  };
  await press(r, 'Competitor P1: Claude opus');
  const s = texts(r);
  for (const g of ['|Claude|', '|Codex|', '|Gemini|', '|Local|']) expect(s).toContain(g);
  expect(s).toContain('The Codex CLI, on its own login');
  await press(r, 'GPT Sol · Codex');
  for (let i = 0; i < 10; i++) await press(r, 'Add a competitor');
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Add a competitor' && typeof n.props.onPress === 'function').length).toBe(0);
  expect(texts(r)).toContain('2 to 12.');
  const sw = r.root.findAll(n => n.props.accessibilityLabel === 'Start automatically when setup is done' && typeof n.props.onValueChange === 'function');
  expect(sw[sw.length - 1].props.value).toBe(true);
  await ReactTestRenderer.act(async () => sw[sw.length - 1].props.onValueChange(false));
  await press(r, 'Next');
  await say(r, 'Something.');
  await press(r, 'Create');
  const sent = posts.filter(p => p.path === '/projects/p1/competitions').pop();
  expect(sent?.body.competitors.length).toBe(12);
  expect(sent?.body.competitors[0]).toEqual({kind: 'codex', model: 'sol'});
  expect(sent?.body.auto_start).toBe(false);
  await ReactTestRenderer.act(async () => r.unmount());

  // Adding one mid-competition sends its id with its provider.
  const r2 = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r2, 'More');
  await press(r2, 'Add a competitor');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  await press(r2, 'Gemini Pro · Antigravity');
  await press(r2, 'Add');
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/roster', method: 'POST', body: {model: 'gemini:pro'}});
  await ReactTestRenderer.act(async () => r2.unmount());
});

test('auto-start and a raw log line read plainly', async () => {
  expect(eventSentence({kind: 'autostart', who: 'party', text: 'started automatically after setup', round: 0}, {})).toBe('Started automatically after setup');
  const {StepRow} = require('../src/competitions/CompetitorScreen');
  const r = await mount(<StepRow step={{n: 1, ts: null, kind: 'raw', text: 'codex: warning: something'}} />);
  expect(texts(r)).toContain('Output|');
  expect(texts(r)).toContain('codex: warning: something');
  await ReactTestRenderer.act(async () => r.unmount());
});

const modelStats = (key: string, label: string, group: string, beat: number, extra: any = {}) => ({
  key, kind: key.split('/')[0], model: key.split('/')[1], label, group, rounds: 8, competitions: 2, beat, avg_rank: 1.5,
  avg_score: 7.3, avg_score_with_dqs: 7.3, best_score: 8.6, wins: 6, competitions_won: 1, dqs: 0, dq_rate: 0, improvement: 0.5,
  tokens_per_round: {prompt: 9133097, completion: 49772, rounds_measured: 8}, minutes_per_round: 54.7,
  per_competition: [{project_id: 'p1', project_name: 'Facetious', slug: 'fig', title: 'Stick figure', won: true,
    rounds: [{round: 1, label: 'P1', score: 7.9, dq: false, rank: 1, entries: 3, beat: 1, ended: null, tokens: null, minutes: 50},
             {round: 2, label: 'P1', score: 0, dq: true, rank: 3, entries: 3, beat: 0, ended: null, tokens: null, minutes: 50}]}],
  ...extra,
});
const modelsAnswer = {competitions: 2, rounds: 20, note: '', models: [
  modelStats('claude/opus', 'Opus (latest)', 'Claude', 0.94),
  modelStats('gateway/local:qwen', 'A local model with a rather long label indeed', 'Local', 0.3, {avg_score: 9.9, rounds: 14, tokens_per_round: {prompt: 100, completion: 5, rounds_measured: 14}}),
]};

function withModels() {
  (globalThis as any).fetch = ((real: any) => async (url: string, init: any) => {
    const [path, qs] = url.replace('http://srv:8140', '').split('?');
    if (path === '/competitions/models') {
      calls.push(`${path}?${qs ?? ''}`);
      return {ok: true, status: 200, text: async () => JSON.stringify(modelsAnswer)};
    }
    if (path === '/competitions/models/head-to-head') {
      calls.push(`${path}?${qs ?? ''}`);
      return {ok: true, status: 200, text: async () => JSON.stringify({a: 'claude/opus', b: 'gateway/local:qwen', meetings: 6, a_wins: 5, b_wins: 1, ties: 0, a_share: 0.83,
        rounds: [{title: 'Stick figure', slug: 'fig', round: 1, a: {label: 'P1', score: 7.9, dq: false}, b: {label: 'P3', score: 6, dq: false}, winner: 'a'}]})};
    }
    if (path === '/competitions') return {ok: true, status: 200, text: async () => JSON.stringify([{...summary, project_id: 'p1'}])};
    return real(url, init);
  })((globalThis as any).fetch);
}

test('models: ranked by beat %, filtered and sorted in one sheet, and a model\'s page with head to head', async () => {
  withModels();
  const {ActiveCompetitions, useActiveCompetitions} = require('../src/competitions/ActiveCompetitions');
  function Tab() {
    return <ActiveCompetitions data={useActiveCompetitions()} onOpen={() => {}} />;
  }
  const r = await mount(<Tab />);
  await press(r, 'Models');
  let s = texts(r);
  expect(s).toContain('20 rounds in 2 competitions. Few so far: read these as indications.');
  expect(s.indexOf('Opus (latest)')).toBeLessThan(s.indexOf('A local model with a rather long label indeed'));
  expect(s).toContain('94%');
  expect(s).toContain('8 rounds · 6 wins · avg 7.3 · DQ 0% · 9.1M tokens a round');
  // Sort by average score: the local model's 9.9 first.
  await press(r, 'Filter and sort');
  await press(r, 'Average score');
  s = texts(r);
  expect(s.indexOf('A local model with a rather long label indeed')).toBeLessThan(s.indexOf('Opus (latest)'));
  // A competition filter goes to the server.
  await press(r, 'Stick figure');
  expect(calls.some(c => c.startsWith('/competitions/models?') && c.includes('slug=fig'))).toBe(true);
  await press(r, 'Reset');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(300); });
  await flush();
  // The model's page.
  await press(r, 'Opus (latest), beat 94%');
  s = texts(r);
  expect(s).toContain('beat 94% · 8 rounds · 2 competitions');
  expect(s).toContain('9.1M prompt · 50k completion tokens · 54.7 min');
  expect(s).toContain('DQ · 3/3');
  await press(r, 'Pick a model to compare');
  await press(r, 'A local model with a rather long label indeed');
  await flush();
  expect(texts(r)).toContain('Opus (latest) beat A local model with a rather long label indeed in 5 of 6 rounds');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('download traces: the menu zips them and opens the link', async () => {
  const {Linking} = require('react-native');
  const open = jest.spyOn(Linking, 'openURL').mockImplementation(async () => true);
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'More');
  await press(r, 'Download traces');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/traces', method: 'POST', body: {round: null, label: null}});
  expect(open).toHaveBeenCalledWith('http://srv:8140/downloads/' + 'k'.repeat(32) + '.zip');
  // One competitor's round, from its row.
  const row = r.root.findAll(n => n.props.accessibilityLabel === 'Rank 1, P1, 8.6 out of 10' && typeof n.props.onLongPress === 'function');
  await ReactTestRenderer.act(async () => row[row.length - 1].props.onLongPress());
  await flush();
  await press(r, 'Download its traces (round 2)');
  await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
  await flush();
  expect(posts).toContainEqual({path: '/projects/p1/competitions/fig/traces', method: 'POST', body: {round: 2, label: 'P1'}});
  open.mockRestore();
  await ReactTestRenderer.act(async () => r.unmount());
});

describe('at 340 px with text at 1.3x', () => {
  beforeEach(() => {
    jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
    jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
  });
  afterEach(() => jest.restoreAllMocks());

  const check = async (r: R, where: string) => {
    await layout(r as any, 340);
    await flush();
    expect({where, unbounded: unboundedRowTexts(r as any)}).toEqual({where, unbounded: []});
  };

  test('nothing in the competition screens runs off a narrow screen', async () => {
    const long = {...summary, title: LONG, top: {label: 'P2-with-a-long-label', model: LONG_MODEL, score: 8.6, dq: false}};
    competitions = [long, setup];
    board = {...full, title: LONG, goal: LONG,
      events: [{ts: '2026-12-06T18:00:00Z', round: 2, kind: 'a-very-long-event-kind', who: 'A judge with a long name', text: LONG.repeat(3)}]};
    const r = await mount(<ProjectScreen projectId="p1" />);
    await check(r, 'project page with competitions');
    await press(r, `Competition ${LONG}, round 2/3 · running`);
    await check(r, 'board');
    await press(r, 'More');
    await check(r, 'brief and rubric sheet');
    await press(r, 'Feedback');
    await check(r, 'feedback sheet');
    await press(r, 'More');
    await check(r, 'menu sheet');
    await press(r, 'Rank 2, P2-with-a-long-label, disqualified');
    await check(r, 'competitor');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('the new competition form fits', async () => {
    const r = await mount(<NewCompetitionScreen projectId="p1" />);
    await check(r, 'new competition');
    for (let i = 0; i < 10; i++) await press(r, 'Add a competitor');
    await check(r, 'new competition, eight competitors');
    await press(r, 'Competitor P2: A local model with a rather long label');
    await check(r, 'model picker');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('a finished competition fits', async () => {
    board = {...full, title: LONG, status: 'done', round: 3, max_rounds: 3, winner: 'P2-with-a-long-label', runner: {alive: false, pid: null, stopping: false},
      leaderboard: {...full.leaderboard, entries: [{...entries[1], dq: false, score: 9.4, branch: 'compete/a-very-long-competition-slug/p2-with-a-long-label', sha: 'abcdef1'}]}};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'finished');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('an ended competition fits, its menu too', async () => {
    board = {...full, title: LONG, status: 'ended', round: 1, ended: {round: 1}, runner: {alive: false, pid: null, stopping: false}};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'ended');
    await ReactTestRenderer.act(async () => r.unmount());
    board = {...full, title: LONG, runner: {alive: true, pid: 5, stopping: false}};
    const m = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await press(m, 'More');
    await check(m, 'menu with end');
    await ReactTestRenderer.act(async () => m.unmount());
  });

  test('the add-competitor sheet and the roster chips fit', async () => {
    board = {...full, title: LONG, round: 2, live: [{...live[0], round: 2, joined: 2, benched: true}, live[1]]};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'chips');
    await press(r, 'More');
    await press(r, 'Add a competitor');
    await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
    await flush();
    await check(r, 'add a competitor');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('the settings fit', async () => {
    board = {...full, title: LONG, spec: {roster: [{label: 'P2-with-a-long-label', kind: 'gateway', model: 'local:a-local-model-with-a-long-name', context: 32768}]}};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await press(r, 'More');
    await press(r, 'Settings');
    await ReactTestRenderer.act(async () => { jest.advanceTimersByTime(250); });
    await flush();
    await check(r, 'competition settings');
    await ReactTestRenderer.act(async () => r.unmount());
    const {CompetitorSettingsScreen} = require('../src/competitions/Settings');
    const r2 = await mount(<CompetitorSettingsScreen projectId="p1" slug="fig" label="P2-with-a-long-label" />);
    await check(r2, 'competitor settings, a gateway model');
    expect(texts(r2)).toContain('Context window');
    await ReactTestRenderer.act(async () => r2.unmount());
  });

  test('the finished competitions fit', async () => {
    const {ActiveCompetitions, useActiveCompetitions} = require('../src/competitions/ActiveCompetitions');
    const long = {...summary, title: LONG, status: 'done', winner: 'P2-with-a-long-label', project_id: 'p1', project_name: 'A project with a long name',
      top: {label: 'P2-with-a-long-label', model: LONG_MODEL, score: 9.4, dq: false}, updated: '2026-12-01T10:00:00Z'};
    (globalThis as any).fetch = ((real: any) => async (url: string, init: any) =>
      url.replace('http://srv:8140', '').split('?')[0] === '/competitions'
        ? {ok: true, status: 200, text: async () => JSON.stringify([long])}
        : real(url, init))((globalThis as any).fetch);
    function Tab() {
      return <ActiveCompetitions data={useActiveCompetitions()} onOpen={() => {}} />;
    }
    const r = await mount(<Tab />);
    await check(r, 'finished competitions');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('a finished competition whose winner is shipping fits', async () => {
    board = {...full, title: LONG, status: 'done', round: 3, max_rounds: 3, winner: 'P2-with-a-long-label', runner: {alive: false, pid: null, stopping: false},
      leaderboard: {...full.leaderboard, entries: [{...entries[1], dq: false, score: 7.4, sha: 'abcdef1'}]},
      shipping: {chat: 'c42', label: 'P2-with-a-long-label', sha: 'abcdef1'}};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    expect(texts(r)).toContain('Shipping P2-with-a-long-label →');
    await check(r, 'shipping');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('the models fit', async () => {
    withModels();
    const {ActiveCompetitions, useActiveCompetitions} = require('../src/competitions/ActiveCompetitions');
    function Tab() {
      return <ActiveCompetitions data={useActiveCompetitions()} onOpen={() => {}} />;
    }
    const r = await mount(<Tab />);
    await press(r, 'Models');
    await check(r, 'models');
    await press(r, 'Opus (latest), beat 94%');
    await check(r, 'a model');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('a rolling competition fits', async () => {
    board = {...rollingBoard(), title: LONG};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'rolling');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('the judging panel fits', async () => {
    board = {...full, title: LONG, status: 'judging', judging: {...judgingNow, judges: [{...judgingNow.judges[0], name: 'A judge with a long name indeed'}]}};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'judging panel');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('the setup and dead-runner banners fit', async () => {
    board = {...full, title: LONG, status: 'setup', round: 0, leaderboard: null, setup_chat: 'c9', runner: {alive: false, pid: null, stopping: false}};
    let r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'setting up');
    await ReactTestRenderer.act(async () => r.unmount());
    board = {...full, title: LONG, runner: {alive: false, pid: null, stopping: false}};
    r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'runner not running');
    await ReactTestRenderer.act(async () => r.unmount());
  });

  test('the live rows and a competitor in progress fit too', async () => {
    board = {...full, round: 3, rounds: [1, 2, 3], live, title: LONG};
    const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title={LONG} />);
    await check(r, 'board with a round in progress');
    await press(r, 'P2-with-a-long-label, harness failed');
    await check(r, 'competitor in progress');
    await ReactTestRenderer.act(async () => r.unmount());
  });
});

test('agent messages: clipped steps drop Markdown markers, opened ones render it', () => {
  const {plainMarkdown} = require('../src/competitions/CompetitorScreen');
  expect(plainMarkdown('**P2 — round 1**\n\n**Approach.** Cut churn in `World.cs`.\n## Results\n- faster\n* steadier')).toBe(
    'P2 — round 1\n\nApproach. Cut churn in World.cs.\nResults\n• faster\n• steadier',
  );
});

test('the lab notebook is one tile, closed until tapped, that never overflows', async () => {
  const {Notebook} = require('../src/competitions/CompetitorScreen');
  let r: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<Notebook text={'# P1\'s lab notebook\n\n- Tried a smaller grid: 212 ms\n- Next: cache the layout'} />);
  });
  const texts = () => r!.root.findAll(x => (x.type as unknown) === 'Text').map(x => [].concat(x.props.children).join(''));
  expect(texts()).toContain('Lab notebook · 4 lines');
  expect(texts().some(x => x.includes('smaller grid'))).toBe(false);
  expect(unboundedRowTexts(r! as any)).toEqual([]);
  await ReactTestRenderer.act(async () => {
    r!.root.findByProps({accessibilityLabel: 'Show the lab notebook'}).props.onPress();
  });
  expect(r!.root.findByProps({accessibilityLabel: 'Hide the lab notebook'})).toBeTruthy();
  expect(texts().some(x => x.includes('smaller grid'))).toBe(true);
});

test('the board: category chips, one sheet for sort and category, and each competitor\'s pick', async () => {
  const {filterPosts, BoardViewSheet, PostCard} = require('../src/competitions/Board');
  const {pickText} = require('../src/api/competitions');
  const post = (id: string, category?: string) => ({id, ts: null, round: 1, author: 'P1', author_model: 'opus', judge: false, kind: 'finding',
    text: `post ${id}`, status: 'visible', note: '', original: null, likes: 0, liked: false, used: 0, confirmed: 0, uses: [], category, filed: !!category});
  const posts = [post('a', 'universal'), post('b', 'vllm'), post('c')];
  expect(filterPosts(posts, null).map((p: any) => p.id)).toEqual(['a', 'b', 'c']);
  expect(filterPosts(posts, 'universal').map((p: any) => p.id)).toEqual(['a', 'c']);   // unfiled reads as universal
  expect(filterPosts(posts, 'vllm').map((p: any) => p.id)).toEqual(['b']);
  expect(pickText({round: 3, category: 'vllm'})).toBe('reads universal + vllm');
  expect(pickText({round: 3, category: null})).toBe('reads universal only');
  expect(pickText(undefined)).toBeNull();
  let r: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<PostCard post={post('b', 'a-very-long-approach-category-name')} onOpen={() => {}} />);
  });
  const texts = () => r!.root.findAll(x => (x.type as unknown) === 'Text').map(x => [].concat(x.props.children).join(''));
  expect(texts()).toContain('a-very-long-approach-category-name');
  expect(unboundedRowTexts(r! as any)).toEqual([]);
  const picked: (string | null)[] = [];
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(
      <BoardViewSheet open onClose={() => {}} sort="used" onSort={() => {}} category={null} onCategory={(c: string | null) => picked.push(c)}
        categories={[{name: 'universal', description: 'the task', posts: 2, uses: 1}, {name: 'vllm', description: 'serving with vLLM', posts: 1, uses: 0}]} />,
    );
  });
  expect(texts()).toEqual(expect.arrayContaining(['Most used first', 'All categories', 'vllm', 'serving with vLLM · 1 post · used 0 times']));
  await ReactTestRenderer.act(async () => {
    r!.root.findByProps({accessibilityLabel: 'vllm'}).props.onPress();
  });
  expect(picked).toEqual(['vllm']);
});

test('an axis the judges scored with no weight is a warning on the competition', async () => {
  board = {...full, unweighted_axes: ['Taste']};
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  expect(texts(r)).toContain('The judges scored Taste with no weight: that axis counts for nothing.');
  board = full;
});
