/**
 * Arena competitions in the app: the status line for each phase, the standings, the points chart and
 * the rounds on a competition's page (narrow with large text, and wide), a round's games with Watch, and
 * creating one from the new-competition form (format Arena, a game with a free-for-all, games per round).
 */
import React from 'react';
import {Dimensions, Linking, PixelRatio} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {arenaLine, statusLine} from '../src/api/competitions';
import {Navigator} from '../src/nav';
import {pointsByRound, standings} from '../src/competitions/Arena';
import CompetitionScreen from '../src/competitions/CompetitionScreen';
import NewCompetitionScreen from '../src/competitions/NewCompetitionScreen';
import {layout, unboundedRowTexts} from './helpers';

const LONG = 'P4-with-a-very-long-label';
const LONG_MODEL = 'some-provider/a-model-with-an-exceptionally-long-identifier-v2';
const labels = ['P1', 'P2', 'P3', LONG];
const game = (round: number, n: number, order: string[], video = true) => ({
  round, n, seats: [...labels.slice(n % 4), ...labels.slice(0, n % 4)], players: 4,
  winner: order[0], reason: 'last tank standing', ticks: 900,
  places: Object.fromEntries(order.map((l, i) => [l, i + 1])),
  points: Object.fromEntries(order.map((l, i) => [l, 3 - i + (i < 3 ? 0.5 : 0)])),
  kills: Object.fromEntries(order.map((l, i) => [l, i < 3 ? 1 : 0])),
  dir: `ffa/r${round}/g${n}`, video, poster: video ? `ffa/r${round}/g${n}/poster.jpg` : null,
});
const state = {
  phase: 'reviewing', level: 2, rounds_total: 3, game: 'tanks', players: 4, games_per_round: 2,
  competitors: Object.fromEntries(labels.map((l, i) => [l, {model: i === 3 ? LONG_MODEL : 'local:qwen', kind: 'gateway'}])),
  rounds: [
    {round: 1, done: true, games: [game(1, 1, ['P2', 'P1', LONG, 'P3']), game(1, 2, ['P2', 'P3', 'P1', LONG])]},
    {round: 2, done: true, games: [game(2, 1, [LONG, 'P2', 'P1', 'P3']), game(2, 2, ['P1', 'P2', 'P3', LONG], false)]},
  ],
};
const summary = {slug: 'tank-brawl', title: 'Tank brawl', goal: 'Best Tanks bot', status: 'running', round: 2, max_rounds: 3, target: null,
  winner: null, entries: 4, top: null, updated: '2026-12-13T18:00:00Z', format: 'arena',
  arena: {phase: 'reviewing', round: 2, rounds: 3, game: 'tanks', players: 4, games_per_round: 2, winner: null}};
const full = {...summary, spec: {}, brief: '', rubric: '', events: [], leaderboard: null, arena_state: state, live: []};
const options = {competitors: [{kind: 'gateway', model: 'local:qwen', label: 'Local (Qwen4 35B)', group: 'Local'}], judges: [],
  defaults: {judge: 'fable', rounds: 3, target: 9, minutes: 60},
  games: [{name: 'chess', title: 'Chess', summary: 'A duel', max_players: 2}, {name: 'tanks', title: 'Tanks', summary: 'Tanks', max_players: 8}]};

let posts: {path: string; body: any}[] = [];
beforeEach(async () => {
  posts = [];
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    const method = init?.method ?? 'GET';
    if (method !== 'GET') posts.push({path, body: init?.body ? JSON.parse(init.body) : undefined});
    const body =
      path === '/projects/p1/competitions/tank-brawl/bracket/replay'
        ? {url: '/previews/tok.sig/index.html', video: '/previews/tok.sig/game.mp4', poster: null, expires_in: 7200}
        : path === '/projects/p1/competitions/tank-brawl' ? full
        : path === '/projects/p1/competitions-options' ? options
        : path === '/projects/p1/competitions' && method === 'POST' ? {slug: 'tank-brawl', setup_chat: null}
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
type N = ReactTestRenderer.ReactTestInstance;
const texts = (r: R | N) =>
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

test('an arena says which phase it is in', () => {
  const a = (phase: any, round = 0, winner: string | null = null) => ({phase, round, rounds: 4, game: 'tanks', players: 5, games_per_round: 4, winner});
  expect(arenaLine(a('building'), 'running')).toBe('building bots');
  expect(arenaLine(a('playing', 2), 'running')).toBe('playing round 2 of 4');
  expect(arenaLine(a('reviewing', 1), 'running')).toBe('review window after round 1');
  expect(arenaLine(a('done', 4, 'P3'), 'done')).toBe('P3 wins');
  expect(arenaLine(a('playing', 3), 'stopped')).toBe('playing round 3 of 4 · stopped');
  expect(statusLine({status: 'ready', round: 0, max_rounds: 3, winner: null, format: 'arena', arena: null})).toBe('arena · ready to start');
});

test('standings and points over the rounds', () => {
  const t = standings(state as any);
  expect(t.map(x => x.label)).toEqual(['P2', 'P1', LONG, 'P3']);
  expect(t[0]).toMatchObject({points: 3.5 + 3.5 + 2.5 + 2.5, games: 4, wins: 2, kills: 4});
  expect(pointsByRound(state as any).P2).toEqual([7, 12]);
});

test('the arena page at 340 px with large text: highlights, standings, chart, rounds, a round\'s games', async () => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true as any);
  const r = await mount(<CompetitionScreen projectId="p1" slug="tank-brawl" title="Tank brawl" />);
  expect(texts(r)).toContain('review window after round 2');
  await layout(r, 340);
  const all = texts(r);
  expect(all).toContain('|Highlights|Round 2 · game 1|');
  expect(all).toContain('|Standings|');
  expect(all).toContain('|Points over the rounds|');
  expect(all).toContain('|Round 1|2 games · P2 2 won|');
  expect(all).toContain('|P2|local:qwen|4 games · 2 wins · 4 kills|12 pts|');
  expect(unboundedRowTexts(r)).toEqual([]);
  // narrow: the standings and the chart stack
  expect(r.root.findAll(n => typeof n.type === 'string' && n.props.style?.flexDirection === 'row' && texts(n).split('|').includes('Standings')).length).toBe(0);
  await press(r, 'Round 2: 2 games');
  const page = texts(r);
  expect(page).toContain(`Game 1|${LONG} won · last tank standing|1. ${LONG} (1k) · 2. P2 (1k) · 3. P1 (1k) · 4. P3`);
  expect(unboundedRowTexts(r)).toEqual([]);
  // game 2 has no recording yet: Replay only
  expect(r.root.findAll(n => /^Watch game 2:/.test(n.props.accessibilityLabel ?? '') && n.props.onPress).length).toBe(0);
  await press(r, /^Watch game 1:/);
  expect(posts.at(-1)).toEqual({path: '/projects/p1/competitions/tank-brawl/bracket/replay', body: {dir: 'ffa/r2/g1'}});
  expect(open).toHaveBeenLastCalledWith('http://srv:8140/previews/tok.sig/game.mp4');
  await press(r, 'Open the interactive replay of game 2');
  expect(open).toHaveBeenLastCalledWith('http://srv:8140/previews/tok.sig/index.html');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('wide: the standings and the chart side by side', async () => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 1000, height: 760, scale: 2, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
  const r = await mount(<CompetitionScreen projectId="p1" slug="tank-brawl" title="Tank brawl" />);
  await layout(r, 900);
  const rows = r.root.findAll(n => typeof n.type === 'string' && n.props.style?.flexDirection === 'row'
    && texts(n).split('|').includes('Standings') && texts(n).split('|').includes('Points over the rounds'));
  expect(rows.length).toBeGreaterThan(0);
  expect(unboundedRowTexts(r)).toEqual([]);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('create an arena: format, a game with a free-for-all, rounds and games per round', async () => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  const r = await mount(<NewCompetitionScreen projectId="p1" />);
  await ReactTestRenderer.act(async () => {
    r.root.findAll(n => n.props.accessibilityLabel === 'Title' && n.props.onChangeText)[0].props.onChangeText('Tank brawl');
  });
  await press(r, 'Format: Standard');
  await press(r, 'Arena');
  expect(texts(r)).toContain('Tanks');
  expect(texts(r)).not.toContain('What to build');
  // three competitors at least: the form starts with two
  const create = () => r.root.findAll(n => n.props.accessibilityLabel === 'Create' && typeof n.props.onPress === 'function').at(-1)!;
  expect(create().props.disabled).toBe(true);
  await press(r, 'Add a competitor');
  await ReactTestRenderer.act(async () => {
    r.root.findAll(n => n.props.accessibilityLabel === 'Games per round' && n.props.onChangeText)[0].props.onChangeText('6');
    r.root.findAll(n => n.props.accessibilityLabel === 'Rounds' && n.props.onChangeText)[0].props.onChangeText('4');
  });
  await layout(r, 340);
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, 'Create');
  const made = posts.find(p => p.path === '/projects/p1/competitions');
  expect(made?.body).toMatchObject({title: 'Tank brawl', format: 'arena', game: 'tanks', games_per_round: 6, rounds: 4, minutes: 60, review_minutes: 30});
  expect(made?.body.competitors).toHaveLength(3);
  await ReactTestRenderer.act(async () => r.unmount());
});
