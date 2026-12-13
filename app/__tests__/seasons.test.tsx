/**
 * Seasons for a bracket in the app (2026-12-13): the subtitle names the season, a finished bracket
 * offers "Start season 2" with a review-minutes field (an optimistic update, then keep-going with
 * the minutes), the season switcher shows each season's own bracket and Highlights, and the
 * all-time table. Narrow with large text, and wide.
 */
import React from 'react';
import {Dimensions, PixelRatio} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {bracketLine} from '../src/api/competitions';
import {Navigator} from '../src/nav';
import CompetitionScreen from '../src/competitions/CompetitionScreen';
import {layout, unboundedRowTexts} from './helpers';

const LONG_MODEL = 'some-provider/a-model-with-an-exceptionally-long-identifier-v2';
const game = (dir: string, n: number, a: string, b: string, winner: string | null) => ({
  n, A: a, B: b, winner, reason: winner ? 'kill' : 'time: draw', ticks: 640, dir: `${dir}/g${n}`,
  stats: {[a]: {hits: 4, shots: 9, damage_dealt: 80}, [b]: {hits: 5, shots: 7, damage_dealt: 100}}, video: true, poster: null,
});
const LONG = 'P4-with-a-very-long-label';
const competitors = Object.fromEntries(
  ['P1', 'P2', 'P3', LONG].map((l, i) => [l, {model: i === 3 ? LONG_MODEL : 'local:qwen', kind: 'gateway', seed: i + 1}]),
);
const season1 = {
  season: 1, levels: 2, champion: 'P1',
  tree: [
    {level: 1, name: 'Semifinals', matches: [
      {id: 'L1M1', a: 'P1', b: LONG, games: [game('bracket/L1M1', 1, 'P1', LONG, 'P1')], wins: {P1: 2}, winner: 'P1', done: true},
      {id: 'L1M2', a: 'P2', b: 'P3', games: [game('bracket/L1M2', 1, 'P2', 'P3', 'P3')], wins: {P3: 2}, winner: 'P3', done: true},
    ]},
    {level: 2, name: 'Final', matches: [{id: 'L2M1', a: 'P1', b: 'P3', games: [game('bracket/L2M1', 1, 'P1', 'P3', 'P1')], wins: {P1: 2}, winner: 'P1', done: true}]},
  ],
};
const done1 = {...season1, phase: 'champion', level: 2, game: 'tanks', best_of: 3, competitors, seasons: [season1]};
const season2 = {
  phase: 'playing', level: 1, levels: 2, game: 'tanks', best_of: 3, competitors, season: 2, seasons: [season1],
  tree: [
    {level: 1, name: 'Semifinals', matches: [
      {id: 'L1M1', a: 'P1', b: 'P2', games: [game('bracket/s2/L1M1', 1, 'P2', 'P1', 'P2')], wins: {P2: 1}, winner: null, done: false},
      {id: 'L1M2', a: 'P3', b: LONG, games: [], wins: {}, winner: null, done: false},
    ]},
    {level: 2, name: 'Final', matches: [{id: 'L2M1', a: null, b: null, games: [], wins: {}, winner: null, done: false}]},
  ],
};
const allTime = {
  seasons: 2,
  competitors: [
    {label: 'P1', model: 'local:qwen', kind: 'gateway', seasons: 2, titles: 1, finals: 1, wins: 2, losses: 0, games_won: 4, games_lost: 0, win_rate: 1, best: '1', last: '1'},
    {label: LONG, model: LONG_MODEL, kind: 'gateway', seasons: 2, titles: 0, finals: 0, wins: 0, losses: 1, games_won: 0, games_lost: 2, win_rate: 0, best: '3-4', last: '3-4'},
  ],
  models: [{model: LONG_MODEL, kind: 'gateway', competitors: 1, seasons: 2, titles: 0, finals: 0, wins: 0, losses: 1, games_won: 0, games_lost: 2, win_rate: 0}],
};
const base = {slug: 'tank-duel', title: 'Tank duel', goal: 'Best Tanks bot', round: 2, max_rounds: 2, target: null, entries: 4, top: null,
  updated: '2026-12-13T18:00:00Z', format: 'bracket', brief: '', rubric: '', events: [], live: [], runner: {alive: false, pid: null, stopping: false},
  shipping: null};
const finished = {...base, status: 'done', winner: 'P1', spec: {review_min: 30, season: 1, max_seasons: 1},
  bracket: {phase: 'champion', level: 2, levels: 2, level_name: 'Final', game: 'tanks', champion: 'P1', season: 1, max_seasons: 1},
  bracket_tree: done1, leaderboard: {round: 2, entries: [], history: []}};
const running2 = {...base, status: 'running', winner: null, spec: {review_min: 30, season: 2, max_seasons: 2},
  bracket: {phase: 'playing', level: 1, levels: 2, level_name: 'Semifinals', game: 'tanks', champion: null, season: 2, max_seasons: 2},
  bracket_tree: season2, leaderboard: {round: 4, entries: [], history: [], season: 2, all_time: allTime}};

let current: any = finished;
let posts: {path: string; body: any}[] = [];
let release: (() => void) | null = null;
beforeEach(async () => {
  posts = [];
  current = finished;
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    const method = init?.method ?? 'GET';
    if (method !== 'GET') posts.push({path, body: init?.body ? JSON.parse(init.body) : undefined});
    if (path.endsWith('/keep-going')) {
      await new Promise<void>(res => (release = res));      // held, to see the optimistic page
      current = running2;
      return {ok: true, status: 200, text: async () => JSON.stringify({started: true, pid: 1, max_rounds: 2, max_seasons: 2, competition: running2})};
    }
    const body =
      path === '/projects/p1/competitions/tank-duel' ? current
      : path.endsWith('/board') ? {posts: [], contribution: {}, owner: 'you'}
      : path.endsWith('/feedback') ? {targets: ['all'], notes: []}
      : {};
    return {ok: true, status: 200, text: async () => JSON.stringify(body)};
  });
  jest.useFakeTimers();
});
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
  jest.restoreAllMocks();
});

type R = ReactTestRenderer.ReactTestRenderer;
const texts = (r: R | ReactTestRenderer.ReactTestInstance) =>
  ('root' in r ? r.root : r).findAll(n => (n.type as unknown) === 'Text').map(n => n.children.filter(c => typeof c === 'string').join('')).join('|');
const flush = async () => {
  for (let i = 0; i < 5; i++) await ReactTestRenderer.act(async () => { await Promise.resolve(); });
};
const press = async (r: R, label: string) => {
  const all = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props.onPress === 'function');
  if (!all.length) throw new Error(`nothing labelled ${label}`);
  await ReactTestRenderer.act(async () => { all[all.length - 1].props.onPress(); });
  await flush();
};
const mount = async () => {
  let r!: R;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<Navigator root={<CompetitionScreen projectId="p1" slug="tank-duel" title="Tank duel" />} />);
  });
  await flush();
  return r;
};
const narrow = () => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
};

test('the subtitle names the season', () => {
  const b = (phase: any, level: number, level_name: string | null, season: number, champion: string | null = null) =>
    ({phase, level, levels: 3, level_name, game: 'tanks', champion, season, max_seasons: 2});
  expect(bracketLine(b('playing', 2, 'Semifinals', 2), 'running')).toBe('Season 2 · semifinals');
  expect(bracketLine(b('reviewing', 0, null, 2), 'running')).toBe('Season 2 · review window');
  expect(bracketLine(b('champion', 3, 'Final', 2, 'P7'), 'done')).toBe('Season 2 · P7 is champion');
  expect(bracketLine({...b('playing', 1, 'Quarterfinals', 1), max_seasons: 1}, 'running')).toBe('playing quarterfinals');
});

test('a finished bracket starts season 2, with its review minutes, at once (340 px, large text)', async () => {
  narrow();
  const r = await mount();
  expect(texts(r)).toContain('Start season 2');
  expect(texts(r)).not.toContain('more round');
  await layout(r, 340);
  expect(unboundedRowTexts(r)).toEqual([]);
  await ReactTestRenderer.act(async () => {
    r.root.findAll(n => n.props.accessibilityLabel === 'Review minutes' && n.props.onChangeText)[0].props.onChangeText('45');
  });
  await press(r, 'Start season 2');
  // optimistic: season 2's review window before the server answers
  expect(texts(r)).toContain('Season 2 · review window');
  expect(texts(r)).not.toContain('Start season 2');
  await ReactTestRenderer.act(async () => { release?.(); });
  await flush();
  expect(posts.find(p => p.path.endsWith('/keep-going'))?.body).toEqual({rounds: 1, review_min: 45});
  expect(texts(r)).toContain('Season 2 · semifinals');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the season switcher and the all-time table, narrow and wide', async () => {
  for (const width of [340, 900]) {
    if (width === 340) narrow();
    else {
      jest.spyOn(Dimensions, 'get').mockReturnValue({width, height: 760, scale: 2, fontScale: 1.3});
      jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
    }
    current = running2;
    const r = await mount();
    const all = texts(r);
    expect(all).toContain('Season 1');
    expect(all).toContain('|Season 2|');
    expect(all).toContain('All time · 2 seasons');
    expect(all).toContain('1 title · 1 final · 2-0 · 100%');
    expect(all).toContain('|By model|');
    // season 2's Highlights now; season 1's after a tap
    expect(all).toContain('Semifinals · game 1|P1 v P2');
    await layout(r, width);
    expect(unboundedRowTexts(r)).toEqual([]);
    await press(r, 'Season 1');
    const s1 = texts(r);
    expect(s1).toContain('Final · game 1|P1 v P3');
    expect(s1).not.toContain('P1 v P2');
    await layout(r, width);
    expect(unboundedRowTexts(r)).toEqual([]);
    await ReactTestRenderer.act(async () => r.unmount());
    jest.restoreAllMocks();
  }
});
