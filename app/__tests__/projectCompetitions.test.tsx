/**
 * A project's competitions (docs/api.md, Competitions), against a fake server: the section on
 * the project page, a competition's board (ranked rows, history, events, brief and rubric),
 * one entry (axes, nudges, evidence), a competition still in setup, and the narrow
 * large-text check.
 */
import React from 'react';
import {Dimensions, PixelRatio} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {fmtDelta, statusLine} from '../src/api/competitions';
import {Navigator} from '../src/nav';
import ProjectScreen from '../src/screens/ProjectScreen';
import CompetitionScreen from '../src/competitions/CompetitionScreen';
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

let competitions: any[] = [summary, setup];
let board: any = full;
let calls: string[] = [];

beforeEach(async () => {
  calls = [];
  competitions = [summary, setup];
  board = full;
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    calls.push(path);
    const body =
      path === '/projects' ? [project]
      : path === '/projects/p1' ? {project, chats: [], requests: [], secrets: [], drops: [], agents: []}
      : path === '/projects/p1/loops' ? []
      : path === '/projects/p1/competitions' ? competitions
      : path === '/projects/p1/competitions/fig' ? board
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
  expect(statusLine({status: 'setup', round: 0, max_rounds: 3, winner: null})).toBe('setup · 3 rounds');
  expect(statusLine({status: 'done', round: 3, max_rounds: 3, winner: 'P1'})).toBe('round 3/3 · P1 won');
  expect([fmtDelta(0.7), fmtDelta(-0.3), fmtDelta(0), fmtDelta(null)]).toEqual(['+0.7', '−0.3', '±0', null]);
});

test('the project page lists its competitions and opens one', async () => {
  const r = await mount(<ProjectScreen projectId="p1" />);
  expect(texts(r)).toContain('Competitions · 2');
  expect(texts(r)).toContain('P1 · opus · 8.6 of 9.0');
  expect(texts(r)).toContain('setup · 3 rounds');
  await press(r, 'Competition Stick figure, round 2/3 · running');
  const s = texts(r);
  expect(s).toContain('round 2/3 · running');
  expect(s).toContain('8.6');
  expect(s).toContain('DQ');
  expect(s).toContain('+0.7');
  expect(s).toContain('Score by round');
  expect(s).toContain('Round 2 judged: P1 leads');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a project without competitions shows nothing about them', async () => {
  competitions = [];
  const r = await mount(<ProjectScreen projectId="p1" />);
  expect(texts(r)).not.toContain('Competitions');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a row opens the entry: axes with reasons, nudges and evidence', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Rank 1, P1, 8.6 out of 10');
  const s = texts(r);
  expect(s).toContain('P1 · opus');
  expect(s).toContain('Limb lengths match the reference.');
  expect(s).toContain('Loosen the shoulders.');
  expect(s).toContain('Evidence · 2');
  await press(r, 'Evidence side.png');
  expect(texts(r)).toContain('side.png');
  const img = r.root.findAll(n => (n.type as unknown) === 'Image' && /evidence\?path=/.test(n.props.source?.uri ?? ''));
  expect(img[img.length - 1].props.source).toEqual({
    uri: 'http://srv:8140/projects/p1/competitions/fig/evidence?path=rounds%2F2%2FP1%2Fevidence%2Fside.png',
    headers: {Authorization: 'Bearer tok'},
  });
  await ReactTestRenderer.act(async () => r.unmount());
});

test('brief and rubric are behind the app bar action', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="fig" title="Stick figure" />);
  await press(r, 'Brief and rubric');
  await press(r, 'Rubric');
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
    await press(r, 'Brief and rubric');
    await check(r, 'brief and rubric sheet');
    await press(r, 'Rank 2, P2-with-a-long-label, disqualified');
    await check(r, 'entry');
    await ReactTestRenderer.act(async () => r.unmount());
  });
});
