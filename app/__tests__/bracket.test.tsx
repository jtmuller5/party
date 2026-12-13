/**
 * Bracket competitions in the app: the status line for each phase, the tree on a competition's
 * board (narrow and large text), a match's games and the replay link, and creating one from the
 * new-competition form (format Bracket, a game from games/).
 */
import React from 'react';
import {Dimensions, Linking, PixelRatio} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {bracketLine, statusLine} from '../src/api/competitions';
import {Navigator} from '../src/nav';
import CompetitionScreen from '../src/competitions/CompetitionScreen';
import NewCompetitionScreen from '../src/competitions/NewCompetitionScreen';
import {layout, unboundedRowTexts} from './helpers';

const LONG_MODEL = 'some-provider/a-model-with-an-exceptionally-long-identifier-v2';
const game = (n: number, a: string, b: string, winner: string | null) => ({
  n, A: a, B: b, winner, reason: winner ? 'kill' : 'time: draw', ticks: 640, dir: `bracket/L1M1/g${n}`,
  stats: {[a]: {hits: 4, shots: 9, damage_dealt: 80, faults: 0}, [b]: {hits: 5, shots: 7, damage_dealt: 100, faults: 2}},
  video: n !== 2, poster: n !== 2 ? `bracket/L1M1/g${n}/poster.jpg` : null,
});
const competitors = Object.fromEntries(
  ['P1', 'P2', 'P3', 'P4-with-a-very-long-label'].map((l, i) => [l, {model: i === 3 ? LONG_MODEL : 'local:qwen', kind: 'gateway', seed: i + 1}]),
);
const tree = {
  phase: 'playing', level: 2, levels: 2, game: 'tanks', best_of: 3, competitors,
  tree: [
    {level: 1, name: 'Semifinals', matches: [
      {id: 'L1M1', a: 'P1', b: 'P4-with-a-very-long-label', games: [game(1, 'P1', 'P4-with-a-very-long-label', 'P1'), game(2, 'P4-with-a-very-long-label', 'P1', null), game(3, 'P1', 'P4-with-a-very-long-label', 'P1')],
        wins: {P1: 2, 'P4-with-a-very-long-label': 0}, winner: 'P1', done: true, how: 'games'},
      {id: 'L1M2', a: 'P2', b: 'P3', games: [game(1, 'P2', 'P3', 'P3')], wins: {P2: 0, P3: 1}, winner: null, done: false},
    ]},
    {level: 2, name: 'Final', matches: [{id: 'L2M1', a: 'P1', b: null, games: [], wins: {}, winner: null, done: false}]},
  ],
};
const summary = {slug: 'tank-duel', title: 'Tank duel', goal: 'Best Tanks bot', status: 'running', round: 2, max_rounds: 2, target: null,
  winner: null, entries: 4, top: null, updated: '2026-12-12T18:00:00Z', format: 'bracket',
  bracket: {phase: 'playing', level: 1, levels: 2, level_name: 'Semifinals', game: 'tanks', champion: null}};
const full = {...summary, spec: {}, brief: '', rubric: '', events: [], leaderboard: null, bracket_tree: tree, live: []};
const options = {competitors: [{kind: 'gateway', model: 'local:qwen', label: 'Local (Qwen4 35B)', group: 'Local'}], judges: [],
  defaults: {judge: 'fable', rounds: 3, target: 9, minutes: 60}, games: [{name: 'tanks', title: 'Tanks', summary: 'A tank duel'}]};

let posts: {path: string; body: any}[] = [];
beforeEach(async () => {
  posts = [];
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    const method = init?.method ?? 'GET';
    if (method !== 'GET') posts.push({path, body: init?.body ? JSON.parse(init.body) : undefined});
    const body =
      path === '/projects/p1/competitions/tank-duel/bracket/replay'
        ? {url: '/previews/tok.sig/index.html', video: '/previews/tok.sig/game.mp4', poster: '/previews/tok.sig/poster.jpg', expires_in: 7200}
      : path === '/projects/p1/competitions/tank-duel' ? full
      : path === '/projects/p1/competitions-options' ? options
      : path === '/projects/p1/competitions' && method === 'POST' ? {slug: 'tank-duel', setup_chat: null}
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
const press = async (r: R, label: string | RegExp) => {
  const all = r.root.findAll(n => (typeof label === 'string' ? n.props.accessibilityLabel === label : label.test(String(n.props.accessibilityLabel ?? '')))
    && typeof n.props.onPress === 'function');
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

test('a bracket says which phase it is in', () => {
  const b = (phase: any, level = 0, level_name: string | null = null, champion: string | null = null) =>
    ({phase, level, levels: 3, level_name, game: 'tanks', champion});
  expect(bracketLine(b('building'), 'running')).toBe('building bots');
  expect(bracketLine(b('qualifying'), 'running')).toBe('qualifying');
  expect(bracketLine(b('playing', 1, 'Quarterfinals'), 'running')).toBe('playing quarterfinals');
  expect(bracketLine(b('reviewing', 1, 'Quarterfinals'), 'running')).toBe('review window after quarterfinals');
  expect(bracketLine(b('champion', 3, 'Final', 'P5'), 'done')).toBe('P5 is champion');
  expect(bracketLine(b('playing', 2, 'Semifinals'), 'stopped')).toBe('playing semifinals · stopped');
  expect(statusLine({status: 'ready', round: 0, max_rounds: 3, winner: null, format: 'bracket', bracket: null})).toBe('bracket · ready to start');
});

test('the tree, a match, its games and a replay, at 340 px with large text', async () => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true as any);
  const r = await mount(<CompetitionScreen projectId="p1" slug="tank-duel" title="Tank duel" />);
  const all = texts(r);
  expect(all).toContain('playing semifinals');
  expect(all).toContain('|Semifinals|');
  expect(all).toContain('|Final|');
  expect(all).toContain('in play · game 2');
  // Highlights: the latest level's games first (here the semifinals: the final has not started)
  expect(all).toContain('|Highlights|Semifinals · game 1|');
  await layout(r, 340);
  expect(unboundedRowTexts(r)).toEqual([]);
  // narrow: the levels stack
  expect(r.root.findAll(n => n.props.style?.flexDirection === 'row' && texts(n).split('|').includes('Semifinals') && texts(n).split('|').includes('Final')).length).toBe(0);
  await press(r, /^P1 2–0 P4-with-a-very-long-label, P1 won/);
  // the match's page: every game with its poster, who won, Watch (when recorded) and Replay
  const page = texts(r);
  expect(page).toContain('Game 2|Draw · time: draw · 640 ticks');
  expect(page).toContain('Semifinals · P1 won');
  expect(unboundedRowTexts(r)).toEqual([]);
  expect(r.root.findAll(n => /^Watch game 2:/.test(n.props.accessibilityLabel ?? '') && n.props.onPress).length).toBe(0);
  await press(r, /^Watch game 3: P1 won/);
  expect(posts.at(-1)).toEqual({path: '/projects/p1/competitions/tank-duel/bracket/replay', body: {dir: 'bracket/L1M1/g3'}});
  expect(open).toHaveBeenLastCalledWith('http://srv:8140/previews/tok.sig/game.mp4');
  await press(r, 'Open the interactive replay of game 3');
  expect(open).toHaveBeenLastCalledWith('http://srv:8140/previews/tok.sig/index.html');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('wide: the levels side by side, and a highlight plays its recording', async () => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 900, height: 760, scale: 2, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true as any);
  const r = await mount(<CompetitionScreen projectId="p1" slug="tank-duel" title="Tank duel" />);
  await layout(r, 900);
  const rows = r.root.findAll(n => typeof n.type === 'string' && n.props.style?.flexDirection === 'row' && texts(n).split('|').includes('Semifinals') && texts(n).split('|').includes('Final'));
  expect(rows.length).toBeGreaterThan(0);
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, /^Watch semifinals · game 1:/);
  expect(open).toHaveBeenLastCalledWith('http://srv:8140/previews/tok.sig/game.mp4');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('create a bracket: format, game, best of and the two time limits', async () => {
  const r = await mount(<NewCompetitionScreen projectId="p1" />);
  await ReactTestRenderer.act(async () => {
    r.root.findAll(n => n.props.accessibilityLabel === 'Title' && n.props.onChangeText)[0].props.onChangeText('Tank duel');
  });
  await press(r, 'Format: Standard');
  await press(r, 'Bracket');
  expect(texts(r)).toContain('Tanks');
  expect(texts(r)).not.toContain('What to build');
  await ReactTestRenderer.act(async () => {
    r.root.findAll(n => n.props.accessibilityLabel === 'Review minutes' && n.props.onChangeText)[0].props.onChangeText('20');
  });
  await press(r, 'Create');
  const made = posts.find(p => p.path === '/projects/p1/competitions');
  expect(made?.body).toMatchObject({title: 'Tank duel', format: 'bracket', game: 'tanks', best_of: 3, minutes: 60, review_minutes: 20});
  await ReactTestRenderer.act(async () => r.unmount());
});
