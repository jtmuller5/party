/**
 * PARTIES in the app, on the demo server: starting one with its models, its forum, a
 * thread and its comments, the agents, the settings, and the narrow large-text check.
 */
import ReactTestRenderer from 'react-test-renderer';
import {Alert, Dimensions, PixelRatio} from 'react-native';

import {canCheck, partiesApi, partyOfNote} from '../src/api/parties';
import {layout, press, settle, startApp, texts, type, unboundedRowTexts, R} from './helpers';

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});
beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.restoreAllMocks();
  jest.clearAllTimers();
  jest.useRealTimers();
});

const done = (r: R) => ReactTestRenderer.act(async () => r.unmount());
async function narrow(r: R, where: string) {
  await layout(r, 340);
  expect({where, unbounded: unboundedRowTexts(r)}).toEqual({where, unbounded: []});
}

test('the forum: a question for you first, flags shown, and an answer closes it', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  expect(texts(r)).toContain('1 running · 1 waiting for you');
  await narrow(r, 'parties');
  await press(r, /^Party Make the app start faster/);
  expect(texts(r)).toContain('1 question · 3 agents · 1 flagged · Party');
  expect(texts(r)).toContain('Flagged');
  const rows = r.root.findAll(n => /^Thread /.test(n.props.accessibilityLabel ?? '') && typeof n.props.onPress === 'function');
  expect(rows[0].props.accessibilityLabel).toBe('Thread May the splash screen change?, asks you');
  await narrow(r, 'room');

  await press(r, 'Thread May the splash screen change?, asks you');
  await type(r, 'Comment', 'Yes, half a second is fine.');
  await press(r, 'Post comment');
  expect(texts(r)).toContain('Yes, half a second is fine.');
  expect(texts(r)).toContain('Question · 1 comment');
  await narrow(r, 'thread');
  await done(r);
});

test('a thread shows the result and what its checker flagged', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Thread Load the icons after the first screen');
  expect(texts(r)).toContain('Flag');
  expect(texts(r)).toContain('nothing was measured');
  await narrow(r, 'flagged thread');
  await done(r);
});

test('starting one: goal, a new project, and only the models that were picked are sent', async () => {
  const create = jest.spyOn(partiesApi, 'create');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'Start a party');
  await narrow(r, 'new party');
  await press(r, 'Model for engineers');
  const choice = r.root.findAll(n => n.props.accessibilityRole === 'radio' && typeof n.props.onPress === 'function' && n.props.accessibilityState?.selected === false && !/^\d+$/.test(n.props.accessibilityLabel));
  await ReactTestRenderer.act(async () => choice[0].props.onPress());
  await type(r, 'Goal', '  Find three ways to save power  ');
  await press(r, 'Start');
  await settle(4);
  const sent = create.mock.calls[0][0];
  expect(sent).toMatchObject({goal: 'Find three ways to save power', project_id: '', max_agents: 4});
  expect(Object.keys(sent.models!)).toEqual(['engineer']);
  expect(sent.models!.engineer).toBeTruthy();
  // It opens its room.
  expect(texts(r)).toContain('The coordinator is planning. Its first threads show up here.');
  await done(r);
});

test('agents can be read and stopped; a new thread; models change; delete asks first', async () => {
  const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  const change = jest.spyOn(partiesApi, 'change');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Agents');
  await press(r, 'Engineer 1, Working');
  expect(texts(r)).toContain('Checker: It says the start is twice as fast');
  await narrow(r, 'agents');
  await press(r, 'Stop');
  expect(texts(r)).toContain('Stopped');

  await press(r, 'New thread');
  await type(r, 'Thread message', 'Also look at the Mac.');
  await press(r, 'Post');
  expect(texts(r)).toContain('Also look at the Mac.');

  await press(r, 'Party settings');
  await press(r, '8');
  expect(change).toHaveBeenCalledWith('pt_demo', {max_agents: 8});
  await narrow(r, 'settings');
  await press(r, 'Delete the party');
  expect(alert.mock.calls[0][0]).toBe('Delete this party?');
  expect(await Promise.resolve(texts(r))).toContain('Make the app start faster');
  await done(r);
});

test('a project page lists its parties, and what opens one from a notification', async () => {
  const r = await startApp();
  await press(r, /^Level \d+ Party$/);
  expect(texts(r)).toContain('Parties · 1');
  await done(r);
  expect(partyOfNote('party:p_1:pt_2')).toBe('pt_2');
  expect(partyOfNote('competition:p_1:x:1')).toBeNull();
  expect([canCheck('swarm:agents'), canCheck('codex:x'), canCheck('gemini:y')]).toEqual([true, false, false]);
});
