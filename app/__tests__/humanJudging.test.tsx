/**
 * A human-judged round (HumanJudging.tsx, docs/api.md Human judge): blind cards under letters,
 * a slider per entry that re-sorts the stack when let go, Submit once every playable entry is
 * scored, the verdict it sends, the names revealed after; the competition's banner and the
 * new-competition judge option; all at 340 px with text at 1.3x.
 */
import React from 'react';
import {Dimensions, Linking, PixelRatio} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {eventSentence, judgingOrder, snapScore, statusLine} from '../src/api/competitions';
import {Navigator} from '../src/nav';
import HumanJudgingScreen from '../src/competitions/HumanJudging';
import CompetitionScreen from '../src/competitions/CompetitionScreen';
import {layout, unboundedRowTexts} from './helpers';

const LONG_TITLE = 'Explain the layout engine and schemas, in a very long title past the folded edge';
const WRITEUP = 'Start with the step-through on the left. '.repeat(40);
const card = (alias: string, o: any = {}) => ({alias, dq: false, dq_reason: null, images: [`rounds/1/X/evidence/${alias}.png`],
  videos: ['walk.webm'], site: true, writeup: WRITEUP, writeup_cut: true, ...o});
const waiting = {round: 1, awaiting: true, since: '2026-12-11T10:00:00Z', judge: 'Me', verdict: null,
  cards: [card('A'), card('B'), card('C', {dq: true, dq_reason: 'The harness failed: the page logged 3 console errors on load', site: false, videos: []})]};
const judged = {...waiting, awaiting: false, verdict: {by: 'Me', at: '2026-12-11T12:00:00Z', order: ['B', 'A', 'C']},
  cards: [card('A', {label: 'P2', model: 'some-provider/a-model-with-an-exceptionally-long-identifier-v2', score: 6.5, note: 'Dense.'}),
    card('B', {label: 'P1', model: 'opus', score: 8, note: 'It clicked.'}), waiting.cards[2]]};

let posts: {path: string; body: any}[] = [];
let round: any = waiting;

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});
beforeEach(async () => {
  posts = [];
  round = waiting;
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    const path = url.replace('http://srv:8140', '').split('?')[0];
    const method = init?.method ?? 'GET';
    if (method !== 'GET') posts.push({path, body: init?.body ? JSON.parse(init.body) : undefined});
    const body =
      path === '/projects/p1/competitions/walk/rounds/1/human' ? round
      : path === '/projects/p1/competitions/walk/rounds/1/verdict' ? {saved: true, runner_started: false, round: judged}
      : path.endsWith('/preview') ? {url: '/previews/tok.sig/site/', videos: ['/previews/tok.sig/walk.webm'], expires_in: 7200}
      : path === '/projects/p1/competitions/walk' ? competition
      : {};
    return {ok: true, status: 200, text: async () => JSON.stringify(body)};
  });
});

const competition = {slug: 'walk', title: LONG_TITLE, goal: '', status: 'awaiting_judge', round: 1, max_rounds: 3, target: 9.5,
  winner: null, entries: 3, top: null, updated: null, human_judge: true, awaiting: {round: 1, since: null, entries: 3},
  spec: {judges: [{name: 'Me', kind: 'human'}]}, leaderboard: null, brief: '', rubric: '', events: [], live: [], runner: {alive: true, pid: 1, stopping: false}};

type R = ReactTestRenderer.ReactTestRenderer;
const texts = (r: R) => r.root.findAll(n => (n.type as unknown) === 'Text').map(n => n.children.filter(c => typeof c === 'string').join('')).join('|');
const flush = async () => {
  for (let i = 0; i < 6; i++) await ReactTestRenderer.act(async () => { await Promise.resolve(); });
};
const find = (r: R, label: string, prop = 'onPress') => {
  const all = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props[prop] === 'function');
  if (!all.length) throw new Error(`nothing labelled ${label}`);
  return all[all.length - 1];
};
const press = async (r: R, label: string) => {
  await ReactTestRenderer.act(async () => find(r, label).props.onPress());
  await flush();
};
const adjust = async (r: R, label: string, times: number) => {
  for (let i = 0; i < Math.abs(times); i++)
    await ReactTestRenderer.act(async () =>
      find(r, label, 'onAccessibilityAction').props.onAccessibilityAction({nativeEvent: {actionName: times > 0 ? 'increment' : 'decrement'}}));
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
const entryOrder = (r: R) => (texts(r).match(/Entry [A-Z]/g) ?? []).filter((x, i, a) => a.indexOf(x) === i);

test('the order: scored best first, ties keep their place, then the unscored, the DQs last; scores snap to 0.5', () => {
  const cards = [{alias: 'A', dq: false}, {alias: 'B', dq: false}, {alias: 'C', dq: true}, {alias: 'D', dq: false}];
  expect(judgingOrder(cards, {})).toEqual(['A', 'B', 'D', 'C']);
  expect(judgingOrder(cards, {B: 7, D: 9})).toEqual(['D', 'B', 'A', 'C']);
  expect(judgingOrder(cards, {A: 7, B: 7})).toEqual(['A', 'B', 'D', 'C']);
  expect([snapScore(7.26), snapScore(7.24), snapScore(-1), snapScore(11)]).toEqual([7.5, 7, 0, 10]);
  expect(statusLine({status: 'awaiting_judge', round: 2, max_rounds: 3, winner: null})).toBe('round 2/3 · waiting for your scores');
  expect(eventSentence({kind: 'awaiting_judge', round: 2, who: 'Me'})).toBe('Round 2 is ready for you to judge');
});

test('blind cards, a slider that re-sorts the stack, and Submit once every playable entry is scored', async () => {
  const r = await mount(<HumanJudgingScreen projectId="p1" slug="walk" round={1} title={LONG_TITLE} />);
  await layout(r, 340);
  const t = texts(r);
  expect(t).toContain('Round 1 · 0 of 2 scored');
  expect(t).toContain('The harness failed');
  expect(t).not.toMatch(/opus|P1|P2/);
  expect(entryOrder(r)).toEqual(['Entry A', 'Entry B', 'Entry C']);
  expect(unboundedRowTexts(r)).toEqual([]);
  // Submit waits for every playable entry (the DQ needs none).
  expect(find(r, 'Submit').props.disabled).toBe(true);
  await adjust(r, 'Score for entry B', 6);   // an unscored slider steps from 5: six steps up is 8.0
  expect(texts(r)).toContain('8.0');
  expect(entryOrder(r)).toEqual(['Entry B', 'Entry A', 'Entry C']);
  await adjust(r, 'Score for entry A', 3);   // 6.5
  await ReactTestRenderer.act(async () => find(r, 'Note for entry A', 'onChangeText').props.onChangeText('Too dense'));
  expect(texts(r)).toContain('Round 1 · 2 of 2 scored');
  expect(find(r, 'Submit').props.disabled).toBe(false);
  // The live page opens in the browser through a preview link.
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true);
  await press(r, 'Open live page');
  expect(open).toHaveBeenCalledWith('http://srv:8140/previews/tok.sig/site/');
  await press(r, 'Submit');
  expect(texts(r)).toContain('1. Entry B');
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, 'Submit scores');
  const sent = posts.find(p => p.path.endsWith('/verdict'))!;
  expect(sent.body).toEqual({scores: {A: {score: 6.5, note: 'Too dense'}, B: {score: 8, note: ''}}, order: ['B', 'A', 'C']});
  // Names revealed after the verdict.
  const after = texts(r);
  expect(after).toContain('P1 · opus');
  expect(after).toContain('Round 1 · judged, names revealed');
  expect(unboundedRowTexts(r)).toEqual([]);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the competition says the round is waiting for you, with the way in', async () => {
  const r = await mount(<CompetitionScreen projectId="p1" slug="walk" title={LONG_TITLE} />);
  await layout(r, 340);
  expect(texts(r)).toContain('Round 1 is ready for you to judge: 3 entries');
  expect(texts(r)).toContain('waiting for your scores');
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, 'Judge round 1');
  expect(texts(r)).toContain('Judge: ');
  await ReactTestRenderer.act(async () => r.unmount());
});
