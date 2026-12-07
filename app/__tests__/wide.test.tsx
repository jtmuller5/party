import ReactTestRenderer from 'react-test-renderer';

import {mockDb} from '../src/api/mock';
import {press, settle, startApp, texts} from './helpers';

jest.useFakeTimers();
const g = globalThis as unknown as {__windowWidth?: number};
beforeAll(() => (g.__windowWidth = 884));
afterAll(() => delete g.__windowWidth);

const has = (r: ReactTestRenderer.ReactTestRenderer, label: string) => r.root.findAll(n => n.props.accessibilityLabel === label).length > 0;

test("the Fold open: the grid, then a project's sessions beside its newest chat", async () => {
  const r = await startApp();
  for (const l of ['New chat', 'Projects', 'Competitions', 'For you', 'Settings', 'New project']) expect(has(r, l)).toBe(true);
  // The grid the whole width, and no list beside it.
  expect(has(r, 'Level 31 Ledger API')).toBe(true);
  expect(has(r, 'Hide the list')).toBe(false);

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
  await press(r, 'Hide the list');
  expect(texts(r)).not.toContain('Release settings');
  await press(r, 'Show the list');
  expect(texts(r)).toContain('Release settings');
  const back = r.root.findAll(n => n.props.accessibilityLabel === 'Back' && typeof n.props.onPress === 'function')[0];
  await ReactTestRenderer.act(async () => back.props.onPress());
  await settle();
  expect(has(r, 'Level 31 Ledger API')).toBe(true);

  await press(r, 'Settings');
  expect(texts(r)).toContain('Save and test');
  await ReactTestRenderer.act(async () => r.unmount());
});
