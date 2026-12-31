/**
 * Party end to end against the demo server (src/api/mock.ts): first run, the units,
 * the project page, cards answered in place, the character editor, filters, chats and
 * New project.
 */
import ReactTestRenderer from 'react-test-renderer';

import App from '../App';
import ChatScreen from '../src/screens/ChatScreen';

import {mockDb} from '../src/api/mock';
import {layout, press, settle, startApp, texts, type} from './helpers';
import {deferDays} from '../src/requests/Sections';

beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

test('first run asks for a server, and Try the demo opens the party', async () => {
  const r = await startApp(false);
  expect(texts(r)).toContain('Connect to your server');
  await press(r, 'Try the demo');
  await settle();
  // It opens on the parties, the first tab.
  const tabs = r.root.findAll(n => n.props.accessibilityRole === 'tab' && typeof n.type === 'string');
  expect(tabs.map(n => n.props.accessibilityLabel)).toEqual(['Parties', 'Projects', 'Agents', 'Competitions', 'Settings']);
  expect(tabs.map(n => n.props.accessibilityState?.selected)).toEqual([true, false, false, false, false]);
  await press(r, 'Projects');
  const s = texts(r);
  expect(s).toContain('Party');
  expect(s).toContain('Lv|31'); // the level badge
  expect(s).not.toContain('Lv.31 Ledger'); // not in the name's slot
  expect(s).toContain('Ledger API');
  expect(s).toContain('2 requests for you');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the tab survives the layout being swapped (a fold), not a fresh start', async () => {
  const selected = (x: ReactTestRenderer.ReactTestRenderer) =>
    x.root.find(n => n.props.accessibilityRole === 'tab' && typeof n.type === 'string' && n.props.accessibilityState?.selected).props.accessibilityLabel;
  let r = await startApp(true, 'Agents');
  await ReactTestRenderer.act(async () => r.unmount());
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<App />);
  });
  await settle();
  expect(selected(r)).toBe('Agents');
  await ReactTestRenderer.act(async () => r.unmount());
  r = await startApp(true, null);
  expect(selected(r)).toBe('Parties');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a tap on an icon opens the project page, with its sessions; no card in between', async () => {
  const r = await startApp();
  await layout(r, 412);
  expect(texts(r)).not.toContain('|HP|');
  await press(r, 'Level 31 Ledger API');
  await settle();
  const s = texts(r);
  expect(s).toContain('Rate limits on /transfers');
  expect(s).toContain('Which database for the ledger?');
  expect(s).toContain('New signing key');
  expect(s).toContain('Rotate the signing key');
  expect(s).toContain('|Level 31|');
  // The secret: hidden until Reveal.
  expect(s).not.toContain('sk-demo');
  await press(r, 'Reveal API key');
  expect(texts(r)).toContain('sk-demo-1f2e3d4c5b6a');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a request is answered in place on the project page, then folds under Answered', async () => {
  const r = await startApp();
  await press(r, 'Level 14 Party');
  await settle();
  let s = texts(r);
  expect(s).toContain('Requests · 1 open');
  expect(s).toContain('Release settings');
  expect(s).toContain('Write the README'); // a live session
  const submit = () => r.root.findAll(n => n.props.accessibilityLabel === 'Submit' && n.props.onPress).pop()!;
  expect(submit().props.disabled).toBe(true);
  await press(r, 'Play Store');
  await press(r, 'Yes');
  expect(submit().props.disabled).toBe(false);
  await press(r, 'Submit');
  await settle();
  const req = mockDb().requests.find(x => x.id === 'release-settings')!;
  expect(req.status).toBe('answered');
  expect(req.answers).toEqual({store: 'Play Store', name: 'Party', notes: null, platforms: ['Android'], beta: true, version: 1, region: null});
  s = texts(r);
  expect(s).not.toContain('Requests · 1 open');
  expect(s).toContain('Answered (1)');
  await press(r, 'Show answered requests');
  expect(texts(r)).toContain('Which store first? → ');
  expect(texts(r)).toContain('Play Store');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a deferred request leaves the page and the count until it is brought back', async () => {
  const r = await startApp();
  await press(r, 'Level 14 Party');
  await settle();
  expect(texts(r)).toContain('Requests · 1 open');
  await press(r, 'Defer Release settings');
  await press(r, 'Next week');
  await settle();
  const req = () => mockDb().requests.find(x => x.id === 'release-settings')!;
  const until = new Date(req().deferred_until! * 1000);
  expect([until.getDay(), until.getHours(), req().status]).toEqual([1, 0, 'open']);
  expect(until.getTime()).toBeGreaterThan(Date.now());
  expect(texts(r)).not.toContain('Which store first?');
  expect(texts(r)).toContain('Deferred (1)');
  await press(r, 'Show deferred requests');
  await press(r, 'Bring back Release settings');
  await settle();
  expect(req().deferred_until).toBeNull();
  expect(texts(r)).toContain('Which store first?');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('next week is a Monday and next month a 1st, from any day', () => {
  const days = (y: number, m: number, d: number) => deferDays(new Date(y, m, d, 23, 30)).map(x => x.day.toDateString());
  expect(days(2026, 11, 22)).toEqual(['Wed Dec 23 2026', 'Mon Dec 28 2026', 'Fri Jan 01 2027']);
  expect(days(2026, 11, 28)[1]).toBe('Mon Jan 04 2027'); // a Monday: the one after
  expect(days(2026, 11, 27)[1]).toBe('Mon Dec 28 2026'); // a Sunday
  expect(days(2027, 0, 31)[2]).toBe('Mon Feb 01 2027');
});

test('an answered request shows each question with its answer', async () => {
  const r = await startApp();
  await press(r, 'Level 9 Garden Planner');
  await settle();
  await press(r, 'Show answered requests');
  const s = texts(r);
  expect(s).toContain('Bed size → ');
  expect(s).toContain('4×8 ft');
  expect(s).toContain('Yes');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a long press on a project starts a new chat in it', async () => {
  const r = await startApp();
  const before = mockDb().chats.length;
  await press(r, 'Level 9 Garden Planner', 'onLongPress');
  await settle();
  const page = r.root.findAll(n => n.type === (ChatScreen as unknown))[0];
  expect([page.props.projectId, page.props.chatId]).toEqual(['p_garden', undefined]);
  expect(texts(r)).not.toContain('Change icon');
  expect(mockDb().chats.length).toBe(before); // nothing until you send
  await ReactTestRenderer.act(async () => r.unmount());
});

test("the menu on a project's page; Change icon picks one of the icons found", async () => {
  const r = await startApp();
  await press(r, 'Level 9 Garden Planner');
  await settle();
  await press(r, 'More');
  expect(texts(r)).toContain('Change icon');
  await press(r, 'Pin');
  await settle();
  expect(mockDb().projects.find(p => p.id === 'p_garden')!.pinned).toBe(true);
  await press(r, 'More');
  await press(r, 'Change icon');
  await settle();
  expect(texts(r)).toContain('Icon for Garden Planner');
  expect(texts(r)).toContain('FOUND IN THE FOLDER');
  await press(r, 'Icon web/favicon.png');
  await settle();
  expect(mockDb().projects.find(p => p.id === 'p_garden')!.icon_path).toBe('web/favicon.png');
  await press(r, 'Letters');
  await settle();
  expect(mockDb().projects.find(p => p.id === 'p_garden')!.icon_path).toBe('none');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the filter sheet keeps only projects that need you, and counts on its badge', async () => {
  const r = await startApp();
  await press(r, 'Filter and sort');
  await press(r, 'Only projects that need you');
  await press(r, 'Close');
  const s = texts(r);
  expect(s).toContain('2 shown');
  expect(s).not.toContain('Garden Planner');
  const badge = r.root.findAll(n => n.props.accessibilityLabel === 'Filter and sort' && n.props.onPress)[0];
  expect(badge.props.badge ?? texts(badge)).toBeTruthy();
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a new chat sends its first message and the demo replies', async () => {
  const r = await startApp();
  await press(r, /^Level \d+ Party$/);
  await settle();
  expect(texts(r)).toContain('Port the units screen');
  await press(r, 'New chat');
  expect(texts(r)).toContain('A new Claude Code session in Party');
  await type(r, 'Message', 'Add a README');
  await press(r, 'Send');
  await settle(30);
  expect(texts(r)).toContain('This is a demo server, so nothing ran.');
  // A new chat adds a level; the others keep theirs.
  expect(mockDb().projects.find(p => p.id === 'p_party')!.chats).toBe(15);
  expect(mockDb().projects.find(p => p.id === 'p_api')!.chats).toBe(31);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('New project: a name makes its folder where the others live, and opens it', async () => {
  const r = await startApp();
  await press(r, 'New project');
  expect(texts(r)).toContain('Start a git repository');
  const {type} = require('./helpers');
  await type(r, 'Name', 'My New App');
  expect(texts(r)).toContain('/home/demo/projects/my-new-app');
  await press(r, 'Create project');
  await settle();
  const p = mockDb().projects.find(x => x.name === 'My New App')!;
  expect(p.path).toBe('/home/demo/projects/my-new-app');
  expect(texts(r)).toContain('Sessions');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the Competitions tab lists every running competition, with its project, and opens one', async () => {
  const r = await startApp();
  await press(r, 'Competitions');
  await settle();
  const s = texts(r);
  expect(s).toContain('Competitions');
  expect(s).toContain('Most accurate stick figure');
  expect(s).toContain('Party · ');
  await press(r, /Most accurate stick figure/);
  await settle();
  expect(texts(r)).toContain('Most accurate stick figure');
  await press(r, 'Back');
  await press(r, 'Projects');
  await ReactTestRenderer.act(async () => r.unmount());
});
