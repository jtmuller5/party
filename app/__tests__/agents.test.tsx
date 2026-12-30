/** The Agents tab (2026-12-30): in formation or as a list, with what each is doing. */
import ReactTestRenderer from 'react-test-renderer';
import {Dimensions, PixelRatio} from 'react-native';

import {AgentJob, RosterAgent, rosterApi} from '../src/api/roster';
import {partiesApi, PartyThread} from '../src/api/parties';
import {byActivity} from '../src/parties/Activity';
import AgentScreen from '../src/parties/AgentScreen';
import ChatScreen from '../src/screens/ChatScreen';
import {layout, press, settle, startApp, texts, type, unboundedRowTexts, R} from './helpers';

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});
beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

const job = (o: Partial<AgentJob>): AgentJob => ({party_id: 'pt_1', party_title: 'Odd Lens', title: 'Draw the walking screens again, larger, with room for thumbs', status: 'working', chat_id: 'c_eng1', updated_at: 100, ...o});
const agent = (name: string, o: Partial<RosterAgent>): RosterAgent => ({
  id: `pa_${name}`, name, role: 'engineer', prompt: 'You keep it small.', model: '', look: null, tags: ['React Native'], pins: [], skills: 0, proposes: false, tasks: 1, parties: 1,
  working: false, level: 3, xp: 20, xp_level: 16, xp_next: 36, created_at: 1, updated_at: 1, now: [], last: null, ...o,
});
const some = [
  agent('Bo', {last: job({status: 'done', updated_at: 50})}),
  agent('Jax', {working: true, proposes: true, now: [job({}), job({party_id: 'pt_2', party_title: 'Trade Atlas', title: 'Count the goods', status: 'waiting', chat_id: ''})]}),
  agent('Pia', {now: [job({status: 'stuck', title: 'Find the leak'})]}),
];
const has = (r: R, what: unknown) => r.root.findAll(n => n.type === what);

test('in order of activity: at work, waiting, free', () => {
  expect(byActivity(some).map(g => [g.title, g.agents.map(a => a.name)])).toEqual([['Working', ['Jax']], ['Waiting', ['Pia']], ['Free', ['Bo']]]);
  // An older server does not say on what.
  expect(byActivity([agent('Old', {now: undefined, last: undefined})]).map(g => g.title)).toEqual(['Free']);
});

test('the list says what each is doing; its work opens the session, its name its page; the view is remembered', async () => {
  jest.spyOn(rosterApi, 'list').mockResolvedValue(some);
  let r = await startApp(true, 'Agents');
  expect(texts(r)).toContain('3 agents · 1 working');
  await layout(r, 340); // the floor is drawn once it is measured
  await press(r, /^Jax, engineer, level 3/i);
  expect(texts(r)).toContain('Count the goods');
  await layout(r, 340);
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, 'Show as a list');
  await layout(r, 340);
  expect(unboundedRowTexts(r)).toEqual([]);
  const s = texts(r);
  for (const x of ['Find the leak', 'Stuck', 'Trade Atlas']) expect(s).toContain(x);
  await press(r, /^Jax in Odd Lens: /);
  expect(has(r, ChatScreen)[0].props.chatId).toBe('c_eng1');
  await press(r, 'Back');
  await press(r, /^Pia, engineer, level 3/i);
  expect(has(r, AgentScreen)[0].props.agent.name).toBe('Pia');
  await ReactTestRenderer.act(async () => r.unmount());
  r = await startApp(true, 'Agents');
  await settle();
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Show as a grid').length).toBeGreaterThan(0);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a voice is tried and saved; a thread shows it, or their own words', async () => {
  const add = jest.spyOn(rosterApi, 'add');
  jest.spyOn(rosterApi, 'list').mockResolvedValue(some);
  let r = await startApp(true, 'Agents');
  await press(r, 'New agent');
  await type(r, 'Name', 'Rae');
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Hear it').length).toBe(0);
  await type(r, 'Voice', ' A pirate ');
  await press(r, 'Hear it');
  await settle();
  expect(texts(r)).toContain('Arr, the start screen be ready. (A pirate)');
  await layout(r, 340);
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, 'Save');
  expect(add.mock.calls[0][0].voice).toBe('A pirate');
  await ReactTestRenderer.act(async () => r.unmount());

  const thread = {id: 2, author: 'Rae', role: 'engineer', kind: 'progress', title: 'Load it', body: 'It loads.', voiced: 'Arr, she loads.', to: '', created_at: 1, updated_at: 1, comments: 0, open: false} as PartyThread;
  jest.spyOn(partiesApi, 'thread').mockResolvedValue({thread, comments: []});
  r = await startApp(true, 'Parties');
  await press(r, /^Party Make/);
  await press(r, /^\d+ comments? on Load the icons/);
  await settle();
  await layout(r, 340);
  expect(texts(r)).toContain('Arr, she loads.');
  await press(r, 'In their own words');
  expect(texts(r)).toContain('It loads.');
  expect(texts(r)).not.toContain('Arr, she loads.');
  await press(r, 'In their voices');
  await ReactTestRenderer.act(async () => r.unmount());
});
