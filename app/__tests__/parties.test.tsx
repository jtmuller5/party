/**
 * PARTIES in the app, on the demo server: starting one with its models, its forum, a
 * thread and its comments, the agents, the settings, and the narrow large-text check.
 */
import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import {modelMaker} from 'chatkit';
import {AccessibilityInfo, Alert, Animated, Dimensions, Linking, PixelRatio, Text} from 'react-native';

import {canCheck, feedOf, newsOf, overview, partiesApi, PartyAgent, partyOfNote, Party, partyWorking, tooSmall, tweet, updatePreview} from '../src/api/parties';
import {crewFor, findAgents, groupsApi, findSkills, learnedApi, shareSkills, memoryApi, movedCrew, RosterAgent, rosterApi, withTags} from '../src/api/roster';
import {modelOptions} from '../src/loops/loop/store';
import {facesOf} from '../src/parties/AgentRow';
import {formation} from '../src/parties/Formation';
import {drawnLook, lookFrom, shade} from '../src/parties/look';
import {mentioned} from '../src/parties/Mentions';
import PartyRoomScreen from '../src/parties/PartyRoomScreen';
import {keepSame, RoleFace, runsOn} from '../src/parties/pieces';
import {noteParts, stepWords, trailOf} from '../src/screens/ChatTrail';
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

test('a question is answered where you see it: on Parties, in For you and in its party', async () => {
  const comment = jest.spyOn(partiesApi, 'comment');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'For you');
  expect(texts(r)).toContain('Questions · 1');
  await narrow(r, 'for you');
  await press(r, 'Something else');
  await narrow(r, 'answer');
  expect(texts(r)).toContain('Asked 2m ago, ');
  expect(texts(r)).toContain('The work goes on meanwhile.');
  await press(r, 'Still needed?');
  await settle(4);
  expect(texts(r)).toContain('The coordinator is checking whether this still matters.');
  await press(r, 'Something else');
  await type(r, 'Your answer', ' Only on the phone ');
  await press(r, 'Send');
  expect(comment).toHaveBeenCalledWith('pt_demo', 4, 'Only on the phone');
  await settle(4);
  expect(texts(r)).not.toContain('Questions · 1');
  await done(r);
});

test('an answer on offer is one tap', async () => {
  const comment = jest.spyOn(partiesApi, 'comment');
  const r = await startApp();
  await press(r, 'Parties');
  // Under the party that asks it.
  expect(texts(r)).toMatch(/Make the app start faster\|1 question\|.*Coordinator asks you.*May the splash screen change\?/);
  await press(r, 'Show grey boxes');
  expect(comment).toHaveBeenCalledWith('pt_demo', 4, 'Show grey boxes');
  await settle(4);
  expect(texts(r)).toContain('1 running|');
  expect(texts(r)).not.toContain('May the splash screen change?');
  await done(r);
});

test('the party as a feed: the last update, and a post for each thread', async () => {
  const change = jest.spyOn(partiesApi, 'change');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  const all = texts(r);
  for (const x of ['Working · 1 of 3 tasks done · Party', 'Coordinator asks you', 'We know why the start is slow', 'Fixing what my checker found: It says', 'Up next: Measure ten cold starts', 'loading the 40 icons takes 2.1 of the 4 seconds.']) expect(all).toContain(x);
  // The newest update is pinned; the earlier ones are posts in their place, not a list of their own.
  const order = ['We know why the start is slow', 'Up next: Measure ten cold starts', 'The cause is found: the icons', 'First I measure'].map(x => all.lastIndexOf(x));
  expect([...order].sort((a, b) => a - b)).toEqual(order);
  expect(all).not.toContain('Earlier updates');
  expect(all).not.toContain('ten timed starts before');
  expect(all).toContain('Load the icons after the first screen. Fixing'); // not summed up by the server: it says what it is about
  await press(r, /^Pinned update We know/);
  expect(texts(r)).toContain('ten timed starts before');
  await narrow(r, 'party');
  await press(r, 'Party settings');
  await press(r, 'Only at the end');
  await press(r, 'Off');
  expect(change.mock.calls).toEqual([['pt_demo', {notify: 'end'}], ['pt_demo', {ask: 'off'}]]);
  await done(r);
});

test('who works on a party, in formation', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Agents');
  await ReactTestRenderer.act(async () => {
    const floor = r.root.findAll(n => typeof n.props.onLayout === 'function' && n.props.style?.backgroundColor === '#16151b')[0];
    floor.props.onLayout({nativeEvent: {layout: {x: 0, y: 0, width: 340, height: 500}}});
  });
  expect(texts(r)).toContain('1 of 4 working · Make the app start faster');
  expect(texts(r)).toContain('Checker: It says the start is twice as fast');   // the one at work is chosen
  await narrow(r, 'crew');
  await press(r, 'Researcher 1, Researcher, done');
  expect(texts(r)).toContain('Where the start time goes');
  await press(r, /^Coordinator, w/);
  expect(texts(r)).toContain('Open chat');
  await narrow(r, 'crew, coordinator');
  await done(r);
});

test('one the coordinator made is kept as one of yours', async () => {
  const keep = jest.spyOn(rosterApi, 'keep');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Agents');
  await narrow(r, 'crew with Keep');
  await press(r, 'Add to my agents');
  await settle(4);
  await narrow(r, 'keep');
  await press(r, 'Save');
  await settle(4);
  expect(keep.mock.calls[0].slice(0, 2)).toEqual(['pt_demo', 'm2']);
  expect(keep.mock.calls[0][2]).toMatchObject({name: 'Rae', role: 'engineer', prompt: 'You measure first, then you fix the largest cause.', look: drawnLook('m2')});
  expect(texts(r)).toContain('Load the icons after the first screen');
  expect(texts(r)).toContain('Engineer · level 1');
  expect(() => r.root.findByProps({accessibilityLabel: 'Add to my agents'})).toThrow();
  await done(r);
});

test('models that are off are not offered, and one an agent has says so', async () => {
  const models = [{id: 'a', label: 'A'}, {id: 'b', label: 'B', unavailable: 'Its server does not answer'}];
  expect(modelOptions(models, '').map(o => o.value)).toEqual(['', 'a']);
  expect(modelOptions(models, 'b').map(o => o.label)).toEqual(['Default (as chats)', 'A', 'B · off now']);
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'New agent');
  expect(texts(r)).toContain("If it is ever off, the agent runs on the party's model");
  await press(r, 'Model');
  expect(texts(r)).toContain('Local Qwen on the workstation');
  expect(texts(r)).not.toContain('The big one');
  await done(r);
});

test('a model too small for an agent cannot be picked, and one that is set stops the party', async () => {
  expect([tooSmall(32768), tooSmall(128000), tooSmall(null)]).toEqual(['Too small for an agent: it holds 32k tokens, and an agent needs 64k', '', '']);
  jest.spyOn(partiesApi, 'defaults').mockResolvedValue({models: {coordinator: 'm_small', engineer: '', researcher: '', verifier: '', checker: ''}, max_agents: 6, crew: [], pools: {}});
  const create = jest.spyOn(partiesApi, 'create');
  const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await type(r, 'Goal', 'Name the app');
  expect(texts(r)).toContain('an agent needs 64k. Pick another.');
  await narrow(r, 'too small');
  await press(r, 'Throw');
  expect(alert.mock.calls[0][0]).toBe('Pick another model for: coordinator');
  expect(create).not.toHaveBeenCalled();
  await press(r, 'Model for coordinator');
  await narrow(r, 'too small, in the sheet');
  const row = (label: string) => r.root.findAll(n => n.props.accessibilityRole === 'radio' && n.props.accessibilityLabel === label && typeof n.props.onPress === 'function')[0];
  expect(row('The quick one').props.disabled).toBe(true);
  await ReactTestRenderer.act(async () => row('Local Qwen on the workstation').props.onPress());
  expect(texts(r)).not.toContain('Pick another.');
  await press(r, 'Throw');
  await settle(4);
  expect(alert.mock.calls).toHaveLength(1);
  expect(create.mock.calls[0][0].models).toEqual({coordinator: 'm_qwen'});
  await done(r);
});

test('what the coordinator remembers is read, written and deleted', async () => {
  const add = jest.spyOn(memoryApi, 'add');
  const remove = jest.spyOn(memoryApi, 'remove');
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'More');
  await press(r, "Coordinator's memory");
  expect(texts(r)).toContain('3 notes');
  expect(texts(r)).toContain('Ada + Max');
  await narrow(r, 'memory');
  await press(r, 'Add a note');
  await type(r, 'Note', 'Keep the tasks small.');
  await narrow(r, 'note');
  await press(r, 'Save');
  expect(add).toHaveBeenCalledWith('Keep the tasks small.', []);
  await settle(4);
  expect(texts(r)).toContain('4 notes');
  await press(r, 'Note on Ada + Max');
  await press(r, 'Delete note');
  expect(remove).toHaveBeenCalledWith(1);
  await done(r);
});

const labels = (r: R, like: RegExp) => [...new Set(r.root.findAll(n => like.test(n.props.accessibilityLabel ?? '') && typeof n.props.onPress === 'function').map(n => n.props.accessibilityLabel as string))];

test('the feed: work first, flags shown, and an answer closes a question', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  expect(texts(r)).toContain('1 running · 1 waiting for you');
  await narrow(r, 'parties');
  await press(r, /^Party Make the app start faster/);
  expect(texts(r)).toContain('Flagged');
  // The question is asked above the feed, not in it too.
  expect(labels(r, /^Post /)).toEqual(['Post Load the icons after the first screen, working', 'Post Measure ten cold starts, queued', 'Post Where the start time goes, done', 'Post Plan']);
  expect(labels(r, /^Forum$/)).toEqual([]);
  await narrow(r, 'feed');

  await press(r, 'Something else');
  await press(r, /thread/i);
  await type(r, 'Message', 'Yes, half a second is fine.');
  await press(r, 'Send');
  expect(texts(r)).toContain('Yes, half a second is fine.');
  expect(texts(r)).toContain('Question · 1 comment');
  await narrow(r, 'thread');
  await press(r, 'Back');
  expect(labels(r, /^Post May/)).toHaveLength(1);
  await done(r);
});

test('a post opens the whole session of its agent, and one without an agent its thread', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, /^Post Load the icons/);
  expect(texts(r)).toContain('I am timing ten cold starts to be sure.');
  await press(r, 'Back');
  await press(r, 'Post Plan');
  expect(texts(r)).toContain('Progress · 0 comments');
  await done(r);
});

test('an agent\'s session reads: what it said, its waits, its tools and what others told it, in words', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, "Engineer 1's session, working");
  const all = texts(r);
  for (const x of ['Building it to ', 'Waited 10 minutes', 'Commented in the forum', 'Verifier 1 commented', 'ten starts are enough, five before and five after']) expect(all).toContain(x);
  for (const x of ['sleep 595', 'mcp__', 'thread 3', 'thought']) expect(all).not.toContain(x);
  expect(all.match(/The icons load after the first frame now/g)).toHaveLength(1);   // the reply, not said twice
  await narrow(r, 'session');
  await done(r);
});

test('steps and party messages in words', () => {
  const words = (name: string, summary: string, now = false) => {
    const w = stepWords({name, summary}, now);
    return `${w.label}|${w.detail}`;
  };
  expect(words('Bash', 'sleep 60', true)).toBe('Waiting 1 minute|');
  expect(words('Bash', 'sleep 45 && ls')).toBe('Waited 45 seconds|');
  expect(words('Bash', 'sleep 1; ls')).toBe('Bash|sleep 1; ls');
  expect(words('Bash', 'npx jest')).toBe('Bash|npx jest');
  expect(words('mcp__playwright__browser_take_screenshot', 'a.png')).toBe('Browser take screenshot|a.png');
  expect(noteParts('Jax finished "It" (thread 12).\nIts checker: OK.')).toEqual({head: 'Jax finished "It".', said: 'Its checker: OK.'});
  expect(noteParts('Coordinator answered your question in thread 9, "Say "yes" to it":\n\nYes.')).toEqual({head: 'Coordinator answered your question', said: 'Yes.'});
  const x = (kind: string, summary = '') => ({kind, summary}) as any;
  const cut = (steps: any[], reply?: string) => trailOf(steps, reply).map(g => (g.said ? 'said' : g.steps.length));
  expect(cut([x('tool'), x('thinking'), x('text', 'Hm'), x('tool'), x('text', 'All  done…')], 'All done now.')).toEqual([2, 'said', 1]);
  expect(cut([x('text', 'Hm'), x('tool')], 'Hm')).toEqual([1]);
  expect(cut([x('text', 'Hm'), x('tool')])).toEqual(['said', 1]);
});

test('the faces: whoever works is on the left, and a face opens its session; on a post, its page', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await narrow(r, 'faces');
  await press(r, "Engineer 1's session, working");
  expect(texts(r)).toContain('I am timing ten cold starts to be sure.');
  await press(r, 'Back');
  await press(r, "Max's session, nothing to do yet");   // none yet: chosen among the party's agents
  expect(texts(r)).toContain('1 of 4 working');
  await press(r, 'Back');
  await press(r, "Engineer 1's session, working", 'onLongPress');   // the coordinator's: chosen there too
  expect(texts(r)).toContain('Add to my agents');
  await press(r, 'Back');
  await press(r, "Max's session, nothing to do yet", 'onLongPress');   // one of yours
  expect(texts(r)).toContain('NOTES TO ITSELF');
  await narrow(r, 'its page from a party');
  await press(r, 'Back');
  await press(r, /^\d+ comments? on Load the icons/);
  await press(r, "Engineer 1's page");   // in a thread too
  expect(texts(r)).toContain('Add to my agents');
  await done(r);
  const agent = (id: string, status: string, created_at: number) => ({id, name: id, role: 'engineer', status, created_at, chat_id: null}) as any;
  const order = (busy: boolean, ...agents: any[]) => facesOf({models: {}, coordinator_busy: busy, coordinator_chat: 'c'} as any, agents).map(f => f.id);
  expect(order(false, agent('b', 'done', 2), agent('a', 'done', 1), agent('c', 'working', 3))).toEqual(['c', 'coordinator', 'a', 'b']);
  expect(order(true, agent('a', 'done', 1), agent('c', 'checking', 3))).toEqual(['coordinator', 'c', 'a']);
});

test('what a post says: what is done now, in plain words', () => {
  const th = {title: 'Slow start', body: 'Do **it**', last: {author: 'A', role: 'engineer', kind: 'result', text: '- Read [the log](http://x) in `a_b.ts`'}} as any;
  expect(overview({...th, overview: 'It is done.'})).toBe('It is done.');
  expect(overview(th)).toBe('Slow start. Read the log in a_b.ts');
  expect(overview({...th, title: 'Keep it?', last: {author: 'You', role: 'user', kind: 'comment', text: 'Yes'}})).toBe('Keep it? You said: “Yes”');
  expect(overview(th, {status: 'working', doing: 'Timing it', check_state: ''} as any)).toBe('Slow start. Timing it');
  expect(overview({...th, last: {...th.last, role: 'checker'}})).toBe('Slow start. Do it');
  // Whole sentences, however long it is; your own post keeps its title.
  expect(tweet(`It takes 2.5 s now. ${'It was slower. '.repeat(30)}`)).toMatch(/^It takes 2\.5 s now\. .*slower\.$/);
  expect(tweet('One is done. The second is alm…')).toBe('One is done.');
  expect(tweet('word '.repeat(100)).length).toBeLessThanOrEqual(281);
  expect(overview({role: 'user', title: 'Too slow', body: 'Look at the icons'} as any)).toBe('Too slow. Look at the icons');
  expect(overview({role: 'user', title: 'Look at the icons', body: 'Look at the icons'} as any)).toBe('Look at the icons');
  const d = {threads: [{id: 1, kind: 'task', updated_at: 1, last: {author: 'Max'}}], agents: [{name: 'Max', thread_id: 9, chat_id: 'c_max', status: 'working'}]} as any;
  expect(feedOf(d)[0]).toMatchObject({session: 'c_max', agent: undefined});   // Max has moved on
});

test('updates as posts: the result is pinned once there is one, and a preview is whole sentences', () => {
  const u = (id: number, body = '') => ({id, headline: `H${id}`, body, finished: false, created_at: id});
  const d = {party: {status: 'running', summary: ''}, agents: [], threads: [{id: 9, kind: 'progress', updated_at: 1.5}], updates: [u(2), u(1)]} as any;
  expect(newsOf(d)).toMatchObject({pinned: {id: 2}, posts: [{thread: {id: 9}}, {id: 1}]});
  expect(newsOf({...d, party: {status: 'done', summary: 'All in.', ended_at: 5}})).toMatchObject({pinned: {body: 'All in.'}, posts: [{id: 2}, {thread: {id: 9}}, {id: 1}]});
  expect(newsOf({...d, updates: []}).pinned).toBeUndefined();
  const x = (id: number, kind: string) => ({...u(id), kind});
  expect(newsOf({...d, updates: [x(4, 'review'), x(3, 'crash'), u(2), x(1, 'model')]})).toMatchObject({special: [{id: 4}, {id: 3}], pinned: {id: 2}, posts: [{thread: {id: 9}}, {id: 1}]});
  expect(newsOf({...d, updates: [x(3, 'model')]})).toMatchObject({special: [{id: 3}], posts: [{thread: {id: 9}}]});
  expect(updatePreview(u(1, 'One **thing**.'))).toEqual({text: 'One thing.', more: false});
  expect(updatePreview(u(1, 'One thing.\n\nAnother.'))).toEqual({text: 'One thing.', more: true});
  expect(updatePreview(u(1, '| a | b |\n|---|---|'))).toEqual({text: '', more: true});
  expect(updatePreview(u(1, '**H1**'))).toEqual({text: '', more: false});
});

test('a thread shows the result and what its checker flagged', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, /comments? on Load the icons after the first screen$/);
  expect(texts(r)).toContain('Flag');
  expect(texts(r)).toContain('nothing was measured');
  expect(texts(r)).toMatch(/ is (starting|working|being checked)/);   // the shared chat's working line
  await narrow(r, 'flagged thread');
  await done(r);
});

test('the coordinator has a chat of its own, with what the party told it in short', async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, /^Coordinator's session, /);
  expect(texts(r)).toContain('Engineer 1 finished "Load the icons after the first screen".');
  expect(texts(r)).toContain('Its checker: FLAGGED');   // the first lines of it, not only who
  await narrow(r, 'coordinator chat');
  await press(r, 'Show the party update');
  expect(texts(r)).toContain('Its checker: FLAGGED');
  await done(r);
});

test('starting one: goal, a new project, and only the models that were picked are sent', async () => {
  const create = jest.spyOn(partiesApi, 'create');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await narrow(r, 'new party');
  await press(r, 'Models for engineers');
  const choice = r.root.findAll(n => n.props.accessibilityRole === 'radio' && typeof n.props.onPress === 'function' && n.props.accessibilityState?.selected === false && !/^(\d+|App crew)$/.test(n.props.accessibilityLabel));
  await ReactTestRenderer.act(async () => choice[0].props.onPress());
  await type(r, 'Goal', '  Find three ways to save power  ');
  await press(r, 'Throw');
  await settle(4);
  const sent = create.mock.calls[0][0];
  expect(sent).toMatchObject({goal: 'Find three ways to save power', project_id: '', max_agents: 6, crew: ['pa_max']});
  expect([sent.models, Object.keys(sent.pools!)]).toEqual([{}, ['engineer']]);
  expect(sent.pools!.engineer).toHaveLength(2);
  // It opens its room.
  expect(texts(r)).toContain('The coordinator is making a plan. Its first update shows up here.');
  await done(r);
});

test('agents can be read and stopped; a new thread; models change; delete asks first', async () => {
  const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  const change = jest.spyOn(partiesApi, 'change');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Agents');
  await press(r, 'List and bring in');
  await press(r, 'Engineer 1, Working');
  expect(texts(r)).toContain('Checker: It says the start is twice as fast');
  await narrow(r, 'agents');
  await press(r, 'Stop');
  expect(texts(r)).toContain('Stopped');

  expect(labels(r, /^New post$/)).toEqual([]);
  await press(r, 'Message coordinator');
  await type(r, 'Message', 'Also look at the Mac.');
  await press(r, 'Send');
  expect(texts(r)).toContain('Also look at the Mac.');
  await press(r, 'Back');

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
  expect(texts(r)).toContain('May the splash screen change?');
  // Its agents are at work, so its row spins, though it also asks something.
  const row = r.root.findAll(n => typeof n.type === 'string' && /^Party .+, 1 question$/.test(n.props.accessibilityLabel ?? ''))[0];
  expect(row.findAll(n => n.props.accessibilityLabel === 'Working').length).toBeGreaterThan(0);
  await narrow(r, 'project page');
  await done(r);
  const idle = {status: 'running', agents_working: 0, coordinator_busy: false, crashing: false} as Party;
  expect([partyWorking(idle), partyWorking({...idle, coordinator_busy: true}), partyWorking({...idle, status: 'running', crashing: true}), partyWorking({...idle, status: 'done', crashing: true})])
    .toEqual([false, true, true, false]);
  expect(partyOfNote('party:p_1:pt_2')).toBe('pt_2');
  expect(partyOfNote('competition:p_1:x:1')).toBeNull();
  expect([canCheck('swarm:agents'), canCheck('codex:x'), canCheck('gemini:y')]).toEqual([true, false, false]);
});

test('a web address in a question or a request is a link', () => {
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true);
  const {QuestionCard} = require('../src/parties/Questions');
  const AskForm = require('../src/requests/AskForm');
  const Form = AskForm.AskForm;
  let r!: ReactTestRenderer.ReactTestRenderer;
  const q = {id: 1, party_id: 'p', party_title: 'P', author: 'Jax', title: 'Is http://a.test:1 good?', body: '# See\n`it` on http://a.test/#top now', options: [], created_at: 1};
  ReactTestRenderer.act(() => {
    r = ReactTestRenderer.create(
      <>
        <QuestionCard question={q} onOpen={() => {}} onAnswered={() => {}} />
        <Form intro="Look at http://b.test/1 first." questions={[{id: 'a', type: 'text', label: 'Right at http://b.test/2?', help: 'Or http://b.test/3'}]} submit={async () => true} />
      </>,
    );
  });
  const links = r.root.findAll(n => typeof n.type === 'string' && n.props.accessibilityRole === 'link').length;
  expect(links).toBeGreaterThan(3);
  r.root.findAll(n => (n.type as unknown) === Text && !!n.props.onPress).forEach(n => ReactTestRenderer.act(() => n.props.onPress()));
  expect(new Set(open.mock.calls.map(c => c[0]))).toEqual(new Set(['http://a.test:1', 'http://a.test/#top', 'http://b.test/1', 'http://b.test/2', 'http://b.test/3']));
  open.mockRestore();
  ReactTestRenderer.act(() => r.unmount());
});

test('a web address in a post or an update is a link, and does not open the post', () => {
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true);
  const onOpen = jest.fn();
  const {Post, UpdatePost} = require('../src/parties/Post');
  const thread = {id: 1, title: 'App', body: '', author: 'Jax', role: 'engineer', kind: 'task', comments: 0, overview: 'It is live at http://a.test:4830 now.', created_at: 1, updated_at: 1};
  let r!: ReactTestRenderer.ReactTestRenderer;
  ReactTestRenderer.act(() => {
    r = ReactTestRenderer.create(
      <>
        <Post partyId="p" thread={thread} onOpen={onOpen} onComments={() => {}} onAgent={() => {}} />
        <UpdatePost update={{id: 1, headline: 'Up at http://b.test', body: 'Try http://c.test/x first.\n\nMore.', created_at: 1}} onAgent={() => {}} />
      </>,
    );
  });
  r.root.findAll(n => (n.type as unknown) === Text && !!n.props.onPress).forEach(n => ReactTestRenderer.act(() => n.props.onPress()));
  expect(open.mock.calls.map(c => c[0])).toEqual(['http://a.test:4830', 'http://b.test', 'http://c.test/x']);
  expect(onOpen).not.toHaveBeenCalled();
  open.mockRestore();
  ReactTestRenderer.act(() => r.unmount());
});

test('"Fill in the rest" fills only what you left empty', async () => {
  const add = jest.spyOn(rosterApi, 'add');
  const draft = jest.spyOn(rosterApi, 'draft');
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'New agent');
  await type(r, 'Name', 'Zed');
  await type(r, 'Add a tag', 'Kotlin,');
  await press(r, 'Verifier');
  await type(r, 'Describe the agent', 'Fast with small fixes');
  await press(r, 'Fill in the rest');
  expect(draft).toHaveBeenCalledWith('Fast with small fixes\n\nIts role is verifier.');
  await type(r, 'Name', '');   // emptied, so it is filled the next time
  await press(r, 'Fill in the rest');
  await type(r, 'Prompt', 'My own words');
  await press(r, 'Fill in the rest');
  await press(r, 'Save');
  expect(add.mock.calls.at(-1)![0]).toMatchObject({name: 'Rae', role: 'verifier', tags: ['Kotlin'], prompt: 'My own words'});
  await done(r);
});

test('your agents: one described in words, changed, saved, and retired', async () => {
  const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  const add = jest.spyOn(rosterApi, 'add');
  const r = await startApp();
  await press(r, 'Agents');
  expect(texts(r)).toContain('2 agents');
  expect(texts(r)).toContain('Level 4 verifier');   // the highest is chosen at first
  await narrow(r, 'roster');
  await press(r, 'New agent');
  await type(r, 'Describe the agent', 'Fast with small fixes');
  await press(r, 'Fill in the rest');
  await type(r, 'Name', 'Rae Two');
  await narrow(r, 'new agent');
  await press(r, 'Change its look');
  await narrow(r, 'look');
  await press(r, 'Gem');
  await press(r, 'Teal');
  await press(r, 'Face');
  await press(r, 'Visor');
  await press(r, 'Arms');
  await press(r, 'Wings');
  await press(r, 'Red');
  await narrow(r, 'look, arms');
  await press(r, 'Save');
  expect(add.mock.calls[0][0].look).toMatchObject({head: {shape: 'gem', color: '#1fa39b'}, face: 'visor', arms: {shape: 'wing', color: '#c4452f'}});
  expect(add.mock.calls[0][0]).toMatchObject({name: 'Rae Two', role: 'engineer', prompt: 'You work the way you were described: Fast with small fixes', model: ''});
  await settle(4);
  expect(texts(r)).toContain('3 agents');

  expect(texts(r)).toContain('Level 1 engineer');   // the new one is chosen
  await ReactTestRenderer.act(async () => {
    const floor = r.root.findAll(n => typeof n.props.onLayout === 'function' && n.props.style?.backgroundColor === '#16151b')[0];
    floor.props.onLayout({nativeEvent: {layout: {x: 0, y: 0, width: 340, height: 500}}});
  });
  await press(r, 'Max, Verifier, level 4');
  await narrow(r, 'formation');
  await press(r, 'Edit');
  expect(texts(r)).toContain('39 of 64 XP · 8 tasks done · 4 parties');
  await narrow(r, 'agent');
  await press(r, 'Retire');
  expect(alert.mock.calls[0][0]).toBe('Retire Max?');
  await done(r);
});

test('who comes along: the last crew is ticked, and one made on the way joins it', async () => {
  const create = jest.spyOn(partiesApi, 'create');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await press(r, 'Ada, Researcher, level 2');
  await press(r, 'Max, Verifier, level 4');
  await press(r, 'New agent');
  await type(r, 'Name', 'Rae');
  await press(r, 'Save');
  await type(r, 'Goal', 'Tidy up');
  await press(r, 'Throw');
  await settle(4);
  expect(create.mock.calls[0][0].crew).toEqual(['pa_ada', 'pa_2']);
  await press(r, 'Agents');
  await press(r, 'List and bring in');
  expect(texts(r)).toContain('Lv 2 · Nothing to do yet');
  await done(r);
});

test('tagging with @, and bringing one in', async () => {
  const comment = jest.spyOn(partiesApi, 'comment');
  const bring = jest.spyOn(partiesApi, 'bring');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Agents');
  await press(r, 'List and bring in');
  await press(r, 'Ada, Researcher, level 2');
  expect(bring).toHaveBeenCalledWith('pt_demo', 'pa_ada');
  await settle(4);
  expect(texts(r)).not.toContain('Tap to bring in');
  await narrow(r, 'agents with yours');
  await press(r, 'Post Plan');
  await type(r, 'Message', 'Have a look @m');
  await narrow(r, 'tagging');
  await press(r, '@Max');
  await press(r, 'Send');
  expect(comment).toHaveBeenCalledWith('pt_demo', 1, 'Have a look @Max');
  await done(r);
  const agents = [{name: 'Ada', role: 'researcher', roster_id: 'a'}, {name: 'Ada Two', role: 'verifier', roster_id: 'b'}] as any;
  expect(mentioned('@ada', agents).map(p => p.name)).toEqual(['Ada', 'Ada Two']);
  expect(mentioned('@Ada T', agents).map(p => p.name)).toEqual(['Ada Two']);
  expect(mentioned('hi @', agents).length).toBe(3);
  expect([mentioned('me@ada', agents), mentioned('hi', agents), mentioned('@Ada look', agents)]).toEqual([[], [], []]);
});

test('the formation: nobody shares a block or stands over the edge, and looks are the same on every phone', () => {
  const agents = Array.from({length: 9}, (_, i) => ({id: `a${i}`, level: i * 3 + 1})) as any[];
  for (const width of [340, 700, 1100]) {
    const {tile, rows, spots} = formation(agents, width);
    expect(new Set(spots.map(s => `${s.row}:${s.col}`)).size).toBe(9);
    for (const s of spots) {
      expect(s.x - tile / 2).toBeGreaterThanOrEqual(0);
      expect(s.x + tile / 2).toBeLessThanOrEqual(width + 0.01);
      expect(s.row).toBeLessThan(rows);
      // The top of the tallest figure on the highest block stays on the page.
      expect(s.y - s.lift - tile * 0.6).toBeGreaterThanOrEqual(0);
    }
  }
  expect(drawnLook('pa_1')).toEqual(drawnLook('pa_1'));
  const odd = {...drawnLook('pa_1'), head: {shape: 'teapot', color: '#ffffff'}, face: 'smirk'};
  expect(lookFrom('pa_1', odd)).toEqual({...drawnLook('pa_1'), head: {shape: drawnLook('pa_1').head.shape, color: '#ffffff'}});
  expect(lookFrom('pa_1', null)).toEqual(drawnLook('pa_1'));
  expect([shade('#808080', 0.5), shade('#808080', 1.5)]).toEqual(['#404040', '#c0c0c0']);
});

test('groups: made from who is ticked, picked with one tap, changed and deleted', async () => {
  const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  const add = jest.spyOn(groupsApi, 'add');
  const create = jest.spyOn(partiesApi, 'create');
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'More');
  await press(r, 'Party groups');
  expect(texts(r)).toContain('Max, Ada');
  await narrow(r, 'groups');
  await press(r, 'New group');
  await type(r, 'Group name', 'Just Ada');
  await press(r, 'Ada, Researcher, level 2');
  await narrow(r, 'group');
  await press(r, 'Save');
  expect(add).toHaveBeenCalledWith({name: 'Just Ada', agents: ['pa_ada']});
  await settle(4);
  await press(r, 'Group App crew');
  await press(r, 'Delete group');
  expect(alert.mock.calls[0][0]).toBe('Delete App crew?');
  while (labels(r, /^Back$/).length) await press(r, 'Back');
  await press(r, 'Parties');

  await press(r, 'Throw a party');
  await press(r, 'New agent');
  await type(r, 'Name', 'Rae');
  await press(r, 'Save');
  await press(r, 'Save as a group');
  await type(r, 'Group name', 'New crew');
  await press(r, 'Save');
  await settle(4);
  expect(add).toHaveBeenLastCalledWith({name: 'New crew', agents: ['pa_max', 'pa_2']});
  expect(texts(r)).not.toContain('Save as a group');
  await press(r, 'App crew');
  await narrow(r, 'new party with groups');
  await type(r, 'Goal', 'Tidy up');
  await press(r, 'Throw');
  await settle(4);
  expect(create.mock.calls[0][0].crew).toEqual(['pa_max', 'pa_ada']);
  await done(r);
});

test('tags: typed or tapped, and an agent is found by them', async () => {
  const add = jest.spyOn(rosterApi, 'add');
  const r = await startApp();
  await press(r, 'Agents');
  expect(texts(r)).toContain('React Native · accessibility');
  await press(r, 'New agent');
  await type(r, 'Name', 'Rae');
  await type(r, 'Add a tag', '#Kotlin,');
  await press(r, 'React Native');   // Max has it
  await type(r, 'Add a tag', 'speed');   // not added yet when Save is tapped
  await narrow(r, 'tags');
  await press(r, 'Save');
  expect(add.mock.calls[0][0].tags).toEqual(['Kotlin', 'React Native', 'speed']);
  await settle(4);
  await press(r, 'More');
  await press(r, 'Find an agent');
  await narrow(r, 'find');
  await press(r, 'accessibility');
  expect(texts(r)).toContain('Verifier · React Native, accessibility · proposes a change');
  expect(texts(r)).not.toContain('Researcher · ');
  await type(r, 'Search agents', 'nothing like it');
  expect(texts(r)).toContain('Nobody matches that.');
  await type(r, 'Search agents', 'native verifier');
  await press(r, 'Max, Verifier, level 4');
  expect(texts(r)).toContain('Level 4 verifier');
  await done(r);
});

test('a search takes every word, and names and tags before prompts', () => {
  const a = (name: string, tags: string[] | undefined, prompt = '') => ({name, role: 'engineer', tags, prompt}) as RosterAgent;
  const all = [a('Bo', undefined, 'You know Kotlin.'), a('Cy', ['Kotlin', 'GraphQL']), a('Di', ['Flutter'])];
  const names = (q: string) => findAgents(all, q).map(x => x.name).join();
  expect([names(' '), names('kotlin'), names('#graphql kot'), names('engineer flutter'), names('rust')]).toEqual(['Bo,Cy,Di', 'Cy,Bo', 'Cy', 'Di', '']);
  expect(withTags(['Kotlin'], ' kotlin, #C#,, react  native')).toEqual(['Kotlin', 'C#', 'react native']);
});

test('a long list of agents to pick from can be searched, and the ticked stay', async () => {
  const many = Array.from({length: 8}, (_, i) => ({id: `pa_${i}`, name: `Bot ${'ABCDEFGH'[i]}`, role: 'engineer', prompt: '', model: '', look: null, tags: i === 7 ? ['Kotlin'] : [], tasks: 0, parties: 0, working: false, level: 1, xp: 0, xp_level: 0, xp_next: 4, created_at: 0, updated_at: 0}) as RosterAgent);
  jest.spyOn(rosterApi, 'list').mockResolvedValue(many);
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await press(r, 'Bot A, Engineer, level 1');
  await type(r, 'Search agents', 'kotlin');
  expect(texts(r)).toContain('Bot H');
  expect(texts(r)).toContain('Bot A');
  expect(texts(r)).not.toContain('Bot B');
  await done(r);
});

test('what a refresh did not change stays the very same, so it is not drawn again', () => {
  const was = {party: {n: 1}, threads: [{id: 1, last: {text: 'a'}}, {id: 2, last: null}], tags: ['x']};
  const copy = () => JSON.parse(JSON.stringify(was));
  expect(keepSame(was, copy())).toBe(was);
  const now = copy();
  now.threads.unshift({id: 3, last: null});   // the others move along
  now.threads[1].last.text = 'b';
  const got = keepSame(was, now);
  expect(got).toEqual(now);
  expect(got.party).toBe(was.party);
  expect(got.threads[2]).toBe(was.threads[1]);
  expect(got.threads[1]).not.toBe(was.threads[0]);
  expect(keepSame(was, {...copy(), tags: []}).tags).toEqual([]);
  expect(keepSame({a: 1, b: undefined}, {a: 1})).toEqual({a: 1});
  expect(keepSame(null, was)).toBe(was);
});

test('a party of hundreds of posts draws those near the screen, and a refresh with no news draws nothing', async () => {
  const thread = (id: number) => ({id, author: 'Coordinator', role: 'coordinator', kind: 'progress', title: `T${id}`, body: `Post ${id}.`, to: '', created_at: id, updated_at: id, comments: 0, open: false, images: []});
  const d = {party: {id: 'x', project_id: 'p', project_name: 'P', title: 'Long', goal: '', status: 'running', note: '', summary: '', models: {}, max_agents: 4, coordinator_chat: 'c', coordinator_busy: false, turns: 1, created_at: 1, updated_at: 1, ended_at: null, agents: 0, agents_working: 0, flags: 0, threads: 200, questions: 0},
    agents: [], updates: [], questions: [], threads: Array.from({length: 200}, (_, i) => thread(i + 1))};
  const raw = JSON.stringify(d);
  const get = jest.spyOn(partiesApi, 'get').mockImplementation(async () => JSON.parse(raw));
  let drawn = 0;
  let r!: R;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(
      <React.Profiler id="party" onRender={() => drawn++}>
        <PartyRoomScreen id="x" />
      </React.Profiler>,
    );
  });
  expect(texts(r)).toContain('Post 200.');
  expect(texts(r)).not.toContain('Post 1.');
  await ReactTestRenderer.act(async () => void (await jest.advanceTimersByTimeAsync(6000)));
  const before = drawn;
  const reads = get.mock.calls.length;
  await ReactTestRenderer.act(async () => void (await jest.advanceTimersByTimeAsync(15000)));
  expect(get.mock.calls.length).toBeGreaterThan(reads + 1);
  expect(drawn).toBe(before);
  await done(r);
});

test('what an agent learnt: skills changed, undone and dropped, notes, and its prompt with your OK', async () => {
  const change = jest.spyOn(rosterApi, 'change');
  const restore = jest.spyOn(learnedApi, 'restore');
  const drop = jest.spyOn(learnedApi, 'dropSkill');
  const r = await startApp();
  await press(r, 'Agents');
  expect(texts(r)).toContain('It proposes a change to its prompt.');
  await press(r, 'Edit');
  await narrow(r, 'learnt');
  expect(texts(r)).toMatch(/small-phone-pass\|.*Improved in Party · 2h/);
  expect(texts(r)).toContain('On Haiku');
  expect(texts(r)).toContain('I check sheets as well as screens from now on.');
  await press(r, 'Use it');
  await settle(4);
  expect(texts(r)).not.toContain('Max would change this to');

  await press(r, 'Skill small-phone-pass');
  await settle(4);
  expect(texts(r)).toContain('A clipped button got past the first pass.');
  await press(r, 'Version 1');
  await narrow(r, 'skill');
  await press(r, 'Go back to this one');
  expect(restore).toHaveBeenCalledWith('sk_phone', 1);
  await settle(4);
  await press(r, 'Skill small-phone-pass');
  await press(r, 'Drop this skill');
  expect(drop).toHaveBeenCalledWith('sk_phone');
  await settle(4);
  await press(r, 'Skill retry-flaky-tests');
  await press(r, 'Bring it back');
  expect(restore).toHaveBeenLastCalledWith('sk_old');
  await settle(4);
  await press(r, 'Add a skill');
  await type(r, 'Skill name', 'read-logs');
  await type(r, 'When to use it', 'When a log is long.');
  await type(r, 'What to do', 'Start at the end.');
  await press(r, 'Save');
  await settle(4);
  expect(texts(r)).toContain('read-logs');
  await press(r, 'Add a note to itself');
  await type(r, 'Note to itself', 'Be brief.');
  await press(r, 'Save');
  await settle(4);
  expect(texts(r)).toContain('Be brief.');

  await press(r, 'Save');   // the page's own: it keeps the wording that was just accepted
  expect(change.mock.calls[0][1].prompt).toContain('You name the build you tested.');
  await done(r);
});

test('the library of skills: who has each, read, and changed for everyone who has it', async () => {
  const change = jest.spyOn(learnedApi, 'changeSkill');
  const drop = jest.spyOn(learnedApi, 'dropSkill');
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'More');
  await press(r, 'Duplicate Max');   // Max 2 has the same skill
  await settle(4);
  await press(r, 'Back');
  await press(r, 'More');
  await press(r, 'Skills');
  await settle(4);
  expect(texts(r)).toContain('1 skill · 2 agents');   // the dropped one is left out
  await narrow(r, 'skills');
  await press(r, /^Skill small-phone-pass, Max/);
  await settle(4);
  expect(texts(r)).toContain('Report the steps to see each fault.');
  await layout(r, 340);
  expect(unboundedRowTexts(r).filter(x => !/^\d+\.$/.test(x))).toEqual([]);   // a list's numbers are short
  await press(r, 'Edit skill');
  await settle(4);
  expect(texts(r)).toMatch(/Changes it for Max( 2)?, Max( 2)?\./);
  await type(r, 'What to do', 'Open every sheet.');
  await press(r, 'Save');
  await settle(6);
  expect(change).toHaveBeenCalledTimes(2);
  expect(texts(r)).toContain('Open every sheet.');
  expect(texts(r)).not.toContain('Report the steps to see each fault.');
  await press(r, /^Max 2, Verifier/);
  expect(texts(r)).toContain('NOTES TO ITSELF');
  await press(r, 'Back');
  await press(r, 'Edit skill');
  await press(r, 'Drop this skill for all 2');
  await settle(6);
  expect(drop).toHaveBeenCalledTimes(2);
  expect(texts(r)).toContain('None yet. After each party your agents look back');
  await done(r);
});

test('copies of a skill that differ are apart, and a search takes every word', () => {
  const s = (id: string, body: string, updated_at: number, name = 'logs') => ({id, name, description: 'When long.', body, updated_at}) as any;
  const jax = {id: 'j', name: 'Jax'} as any;
  const max = {id: 'm', name: 'Max'} as any;
  const all = shareSkills([{agent: jax, skill: s('a', 'Read the end.', 1)}, {agent: max, skill: s('b', 'Read the end.\n', 3)}, {agent: jax, skill: s('c', 'Grep.', 2)}]);
  expect(all.map(x => [x.id, x.users.map(u => u.agent.name)])).toEqual([['b', ['Max', 'Jax']], ['c', ['Jax']]]);
  expect(findSkills(all, 'max END').map(x => x.id)).toEqual(['b']);
  expect(findSkills(all, '')).toHaveLength(2);
});

test('an agent is duplicated, and its copy opens to be changed', async () => {
  const change = jest.spyOn(rosterApi, 'change');
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'More');
  await narrow(r, 'roster menu');
  await press(r, 'Duplicate Max');
  await settle(4);
  expect(texts(r)).toContain('Level 1 verifier');
  expect(texts(r)).toMatch(/Level 1 verifier.*small-phone-pass/);
  await type(r, 'Name', 'Mona');
  await press(r, 'Save');
  expect(change.mock.calls[0]).toEqual(['pa_2', expect.objectContaining({name: 'Mona', tags: ['React Native', 'accessibility']})]);
  await settle(4);
  expect(texts(r)).toContain('3 agents');
  await done(r);
});

test('an agent pinned to a project is ticked for it by itself', async () => {
  const create = jest.spyOn(partiesApi, 'create');
  const r = await startApp();
  await press(r, 'Agents');
  await press(r, 'More');
  await press(r, 'Find an agent');
  await press(r, 'Ada, Researcher, level 2');
  await press(r, 'Edit');
  expect(texts(r)).toContain('No project');
  await press(r, 'Pinned to');
  await press(r, 'Party');
  await press(r, 'Close');
  await narrow(r, 'pinned');
  await press(r, 'Save');
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await press(r, 'Project');
  await press(r, 'Party');
  await narrow(r, 'new party with a pin');
  await press(r, 'Ada, Researcher, level 2, pinned');   // off, and on again
  await press(r, 'Ada, Researcher, level 2, pinned');
  await type(r, 'Goal', 'Tidy up');
  await press(r, 'Throw');
  await settle(4);
  expect(create.mock.calls[0][0]).toMatchObject({project_id: 'p_party', crew: ['pa_ada']});   // not Max, of the last party
  await done(r);
});

test('who is ticked follows the project', () => {
  const a = (id: string, pins?: string[]) => ({id, pins}) as RosterAgent;
  const all = [a('jax'), a('ada', ['p1']), a('max', ['p1', 'p2']), a('bo', ['p2'])];
  expect(crewFor('p1', all, ['jax'])).toEqual(['ada', 'max']);
  expect(crewFor('p3', all, ['jax', 'ada'])).toEqual(['jax']);   // Ada came along because of her project
  expect(crewFor('', all, ['jax'])).toEqual(['jax']);
  expect(movedCrew(['jax', 'ada', 'max'], all, 'p1', 'p2')).toEqual(['jax', 'max', 'bo']);
  expect(movedCrew(['ada'], all, '', 'p3')).toEqual(['ada']);   // ticked by hand
});

test('more for the same party: a question or theme joins its goal', async () => {
  const extend = jest.spyOn(partiesApi, 'extend');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Party settings');
  expect(texts(r)).toMatch(/what you asked for/i);
  await press(r, 'Add a question or theme');
  await narrow(r, 'add to a party');
  await type(r, 'Question or theme', ' What would it cost? ');
  await press(r, 'Add');
  await settle(4);
  expect(extend.mock.calls[0][1]).toBe('What would it cost?');
  await press(r, 'Party settings');
  expect(texts(r)).toContain('Added later:\nWhat would it cost?');
  await done(r);
});

test('several models for a role: ticked in one sheet, sent as a pool, and changed later', async () => {
  const create = jest.spyOn(partiesApi, 'create');
  const change = jest.spyOn(partiesApi, 'change');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await type(r, 'Goal', 'Name the app');
  await press(r, 'Models for researchers');
  const rows = () => r.root.findAll(n => n.props.accessibilityRole === 'radio' && typeof n.props.onPress === 'function' && !/^(\d+|App crew)$/.test(n.props.accessibilityLabel));
  const on = () => rows().filter(n => n.props.accessibilityState?.selected);
  expect(on().length).toBe(1);
  await ReactTestRenderer.act(async () => on()[0].props.onPress());
  expect(on().length).toBe(1); // the last one stays
  await ReactTestRenderer.act(async () => rows().find(n => !n.props.accessibilityState?.selected)!.props.onPress());
  expect(on().length).toBe(2);
  await narrow(r, 'several models');
  await press(r, 'Throw');
  await settle(4);
  const {pools, models} = create.mock.calls[0][0];
  expect(pools!.researcher).toHaveLength(2);
  expect([Object.keys(pools!), models]).toEqual([['researcher'], {}]);
  await press(r, 'Party settings');
  await press(r, 'Models for researchers');
  await ReactTestRenderer.act(async () => on()[on().length - 1].props.onPress());
  expect(change.mock.calls[change.mock.calls.length - 1][1].pools!.researcher).toHaveLength(1);
  await done(r);
});

test('crashing a party: from its settings, with a word on why, after saying what it does', async () => {
  const crash = jest.spyOn(partiesApi, 'crash');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Party settings');
  await press(r, 'Crash the party');
  expect(crash).not.toHaveBeenCalled();
  await narrow(r, 'crash');
  await type(r, 'What bothers you', ' It is too complicated ');
  await press(r, 'Crash it');
  await settle(4);
  expect(crash.mock.calls[0][1]).toBe('It is too complicated');
  expect(texts(r)).toContain('Under review');
  // Said by the party itself, above the coordinator's last word.
  expect(texts(r)).toMatch(/You crashed the party, .*You said: It is too complicated.*1 of 3 critics done.*We know why the start is slow/s);
  await narrow(r, 'crashed');
  await done(r);
});

test("an agent's face says whose model it runs on, once it has started", async () => {
  const faces = async (el: React.ReactElement) => {
    let r!: R;
    await ReactTestRenderer.act(async () => {
      r = ReactTestRenderer.create(el);
    });
    const marks = r.root.findAll(n => typeof n.type !== 'string' && !!n.props.model?.id && n.props.size).map(n => [n.props.model.id, modelMaker(n.props.model)]);
    const badges = r.root.findAll(n => (n.type as unknown) === 'View' && n.props.importantForAccessibility === 'no-hide-descendants').length;
    await done(r);
    return {marks, badges};
  };
  expect(await faces(<RoleFace role="engineer" model="codex:sol" />)).toEqual({marks: [['codex:sol', 'openai']], badges: 1});
  expect(await faces(<RoleFace role="engineer" model="swarm" />)).toEqual({marks: [], badges: 1});   // nobody's: a chip
  expect(await faces(<RoleFace role="engineer" />)).toEqual({marks: [], badges: 0});
  const a = {chat_id: 'c_1', model: 'claude:opus'} as PartyAgent;
  expect([runsOn(a), runsOn({...a, runs_on: 'local:qwen'}), runsOn({...a, chat_id: null}), runsOn()]).toEqual(['claude:opus', 'local:qwen', undefined, undefined]);
});

test('firing the coordinator: what it does, a model and a word on why', async () => {
  const fire = jest.spyOn(partiesApi, 'fire');
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Party settings');
  await press(r, 'Fire the coordinator');
  expect(fire).not.toHaveBeenCalled();
  await narrow(r, 'fire');
  await press(r, 'Model for the new coordinator');
  await press(r, /Sonnet/);
  await type(r, 'What went wrong', ' It forgets things ');
  await press(r, 'Fire it');
  await settle(4);
  expect(fire.mock.calls[0].slice(1)).toEqual([expect.stringContaining('sonnet'), 'It forgets things']);
  expect(texts(r)).toMatch(/You fired the coordinator, and a new one is taking over.*We know why the start is slow/s);
  await press(r, 'Model history');
  await settle(4);
  await narrow(r, 'model history');
  expect(texts(r)).toContain('Mistral 5 Nano → Sonnet|Its model was off: Not being served · 1 turn on it');
  expect(texts(r)).toContain("Researcher 1's checker|Haiku|Started · 1 turn on it");
  await done(r);
});

test("a party's title opens its project, and Back comes back", async () => {
  const r = await startApp();
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  await press(r, 'Open the project Party');
  await settle(4);
  expect(r.root.findAll(n => typeof n.type !== 'string' && n.props.projectId === 'p_party').length).toBeGreaterThan(0);
  await press(r, 'Back');
  expect(texts(r)).toContain('We know why the start is slow');
  await done(r);
});

test('pictures in the feed: a tap opens them, and a grid counts what it leaves out', async () => {
  const r = await startApp();
  const real = partiesApi.get;
  const images = Array.from({length: 6}, (_, i) => ({id: `i_${i}.png`, name: `shot ${i}.png`, w: 900, h: 1600}));
  jest.spyOn(partiesApi, 'get').mockImplementation(async id => {
    const d = await real(id);
    return {...d, threads: d.threads.map(th => (th.id === 2 ? {...th, images} : th.id === 3 ? {...th, images: images.slice(0, 1)} : th))};
  });
  await press(r, 'Parties');
  await press(r, /^Party Make/);
  expect(texts(r)).toContain('+2');
  await narrow(r, 'feed with pictures');
  await press(r, 'Picture shot 1.png');
  expect(texts(r)).toContain('2 / 6 · Where the start time goes');
  await done(r);
});

test.each(['question', 'thread'])('a question shows its pictures, on its card and where you answer it (from its %s)', async from => {
  const r = await startApp();
  const images = ['a', 'b', 'c'].map(n => ({id: `i_${n}.png`, name: `${n}.png`, w: 1752, h: 1990}));
  const {questions, thread} = {...partiesApi};
  jest.spyOn(partiesApi, 'questions').mockImplementation(async () => (await questions()).map(q => (from === 'question' ? {...q, images} : q)));
  jest.spyOn(partiesApi, 'thread').mockImplementation(async (p, id) => {
    const d = await thread(p, id);
    return from === 'thread' ? {...d, thread: {...d.thread, images}} : d;
  });
  const drawn = () => new Set(r.root.findAll(n => n.props.accessibilityLabel === 'Picture b.png' && !!n.props.onPress).map(n => n.props.onPress)).size;
  await press(r, 'Parties');
  await press(r, 'For you');
  await settle(4);
  expect(drawn()).toBe(1);
  await press(r, 'Something else');
  expect(drawn()).toBe(2);
  await narrow(r, 'answer with pictures');
  await type(r, 'Your answer', 'The second');
  const inSheet = r.root.findAll(n => n.props.accessibilityLabel === 'Picture b.png' && !!n.props.onPress).pop()!;
  await ReactTestRenderer.act(async () => inSheet.props.onPress());
  await settle(4);
  expect(texts(r)).toContain('2 / 3 · ');
  // The sheet is out of the way, and what was typed is still there after it.
  expect(drawn()).toBeLessThan(2);
  await press(r, 'Back');
  await press(r, 'Something else');
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Your answer' && n.props.value === 'The second').length).toBeGreaterThan(0);
  await done(r);
});

test.each([false, true])('throwing a party throws confetti, unless less motion is asked for (%s)', async still => {
  jest.spyOn(AccessibilityInfo, 'isReduceMotionEnabled').mockResolvedValue(still);
  const r = await startApp();
  const falling = () => r.root.findAll(n => (n.type as unknown) === 'View' && n.props.testID === 'confetti').length;
  await press(r, 'Parties');
  await press(r, 'Throw a party');
  await type(r, 'Goal', 'Have a good time');
  expect(falling()).toBe(0);
  // Animations end at once under jest: this one takes its time.
  const alert = jest.spyOn(Alert, 'alert');
  const timing = Animated.timing;
  jest.spyOn(Animated, 'timing').mockImplementation((v, c) => (c.duration !== 3600 ? timing(v, c) : {start: (end?: Animated.EndCallback) => void setTimeout(() => end?.({finished: true}), c.duration), stop: () => {}} as Animated.CompositeAnimation));
  await press(r, 'Throw');
  await settle(4);
  expect(falling()).toBe(still ? 0 : 1);
  await settle(40);
  expect(falling()).toBe(0);
  expect(alert).not.toHaveBeenCalled();
  await done(r);
});
