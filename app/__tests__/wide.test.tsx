import ReactTestRenderer from 'react-test-renderer';

import {StyleSheet} from 'react-native';

import {mockDb} from '../src/api/mock';
import {restsOpen} from '../src/components/SplitPane';
import {press, settle, startApp, texts} from './helpers';

jest.useFakeTimers();
const g = globalThis as unknown as {__windowWidth?: number};
beforeAll(() => (g.__windowWidth = 884));
afterAll(() => delete g.__windowWidth);

const has = (r: ReactTestRenderer.ReactTestRenderer, label: string) => r.root.findAll(n => n.props.accessibilityLabel === label).length > 0;

const handle = (r: ReactTestRenderer.ReactTestRenderer) =>
  r.root.findAll(n => (n.type as unknown) === 'View' && n.props.accessibilityLabel === 'Resize the list')[0];

/** How wide the list is drawn: the clipped view around it. */
const listWidth = (r: ReactTestRenderer.ReactTestRenderer) => {
  const pane = r.root.findAll(n => typeof n.type === 'string' && 'accessibilityElementsHidden' in n.props && StyleSheet.flatten(n.props.style)?.overflow === 'hidden')[0];
  return StyleSheet.flatten(pane.props.style).width;
};

/** A finger on the handle, through [to] (each measured from where it went down), and up. */
async function drag(r: ReactTestRenderer.ReactTestRenderer, to: number[], held?: () => void, step = 500) {
  let now = 1000;
  const ev = (x: number, before: number, down: number) => {
    const touch = {touchActive: true, startPageX: 500, startPageY: 400, startTimeStamp: 1000, currentPageX: 500 + x, currentPageY: 400, currentTimeStamp: now, previousPageX: 500 + before, previousPageY: 400, previousTimeStamp: now - step};
    return {nativeEvent: {touches: down ? [touch] : []}, touchHistory: {touchBank: [touch], numberActiveTouches: down, indexOfSingleActiveTouch: 0, mostRecentTimeStamp: now}};
  };
  await ReactTestRenderer.act(async () => {
    handle(r).props.onStartShouldSetResponder(ev(0, 0, 1));
    handle(r).props.onResponderGrant(ev(0, 0, 1));
  });
  let at = 0;
  for (const x of to) {
    now += step;
    await ReactTestRenderer.act(async () => handle(r).props.onResponderMove(ev(x, at, 1)));
    at = x;
  }
  held?.();
  await ReactTestRenderer.act(async () => handle(r).props.onResponderRelease(ev(at, at, 0)));
  await settle();
}

/** The list on the Fold open (884 dp): the rail and the list fill the left half, up to the hinge. */
const L = 884 / 2 - 76;

test('let go, the list rests where it is nearer, carried on by a flick', () => {
  expect(restsOpen(200, 0, 340)).toBe(true);
  expect(restsOpen(140, 0, 340)).toBe(false);
  expect(restsOpen(300, -1.5, 340)).toBe(false);
  expect(restsOpen(40, 1.5, 340)).toBe(true);
});

test("the Fold open: the grid, then a project's sessions beside its newest chat", async () => {
  const r = await startApp();
  for (const l of ['New chat', 'Projects', 'Competitions', 'Chats', 'Settings', 'New project']) expect(has(r, l)).toBe(true);
  // The grid the whole width, and no list beside it.
  expect(has(r, 'Level 31 Ledger API')).toBe(true);
  expect(has(r, 'Hide the list')).toBe(false);
  expect(has(r, 'Resize the list')).toBe(false);

  // A project: its page as the list, its newest chat on the right.
  await press(r, 'Level 14 Party');
  await settle();
  const newest = mockDb()
    .chats.filter(c => c.project_id === 'p_party' && !c.archived)
    .sort((a, b) => b.updated_at - a.updated_at)[0];
  expect(texts(r)).toContain('Release settings'); // the project's page, in the list
  expect(has(r, 'Level 31 Ledger API')).toBe(false); // the grid made way
  expect(has(r, 'Hide the list')).toBe(true); // the chat's header
  expect(texts(r)).toContain(newest.title);

  // Another of its chats opens on the right, the list stays.
  const other = mockDb().chats.find(c => c.project_id === 'p_party' && c.id !== newest.id && !c.archived)!;
  const row = r.root.findAll(n => n.props.accessibilityLabel === `Chat ${other.title}` && typeof n.props.onPress === 'function')[0];
  await ReactTestRenderer.act(async () => row.props.onPress());
  await settle();
  expect(texts(r)).toContain('Release settings');

  // The list folds away and back; the back arrow goes to the grid.
  expect(listWidth(r)).toBe(L);
  await press(r, 'Hide the list');
  expect(listWidth(r)).toBe(0);
  await press(r, 'Show the list');
  expect(listWidth(r)).toBe(L);

  // The handle between them: dragged it follows the finger, let go it rests open or folded.
  await drag(r, [-100], () => expect(listWidth(r)).toBe(L - 100));
  expect(listWidth(r)).toBe(L);
  await drag(r, [-150, -300], () => expect(listWidth(r)).toBe(L - 300));
  expect(listWidth(r)).toBe(0);
  expect(has(r, 'Show the list')).toBe(true);
  await drag(r, [200, 900], () => expect(listWidth(r)).toBe(L));
  expect(listWidth(r)).toBe(L);
  expect(has(r, 'Hide the list')).toBe(true);
  // Moved fast, then held still before letting go: no flick, it rests where it is nearer.
  await drag(r, [-170], () => jest.advanceTimersByTime(2000), 20);
  expect(listWidth(r)).toBe(L);
  await drag(r, [-170], undefined, 20);
  expect(listWidth(r)).toBe(0);
  // A tap does the other one.
  await drag(r, []);
  expect(listWidth(r)).toBe(L);
  await drag(r, []);
  expect(listWidth(r)).toBe(0);
  await drag(r, []);
  expect(listWidth(r)).toBe(L);
  const back = r.root.findAll(n => n.props.accessibilityLabel === 'Back' && typeof n.props.onPress === 'function')[0];
  await ReactTestRenderer.act(async () => back.props.onPress());
  await settle();
  expect(has(r, 'Level 31 Ledger API')).toBe(true);

  await press(r, 'Settings');
  expect(texts(r)).toContain('Save and test');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('Chats on the rail: every chat in the list, the tapped one beside it, and For you behind the bell', async () => {
  const r = await startApp();
  await press(r, 'Chats');
  await settle();
  expect(texts(r)).toContain('Pick a chat to open it here.');
  await press(r, 'Chat Fix the sitemap');
  await settle();
  expect(texts(r)).toContain('The sitemap is missing the blog posts.');
  expect(has(r, 'Chat Draw a launcher icon')).toBe(true); // the list stays
  await press(r, 'For you');
  await settle();
  expect(texts(r)).toContain('Notifications');
  await ReactTestRenderer.act(async () => r.unmount());
});
