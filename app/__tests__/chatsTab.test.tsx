/** The Chats tab (2026-12-13): every project's chats that are not archived, newest first. */
import ReactTestRenderer from 'react-test-renderer';

import {mockDb} from '../src/api/mock';
import {SheetRow} from '../src/components/Sheet';
import {press, settle, startApp, texts} from './helpers';

beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

test('every project’s chats, newest first; one opens; an archived one is gone', async () => {
  const r = await startApp();
  await press(r, 'Chats');
  await settle();
  const s = texts(r);
  const order = ['Port the units screen', 'Fix the sitemap', 'Draw a launcher icon', 'Rate limits on /transfers'].map(x => s.indexOf(x));
  expect(order.every(i => i >= 0)).toBe(true);
  expect([...order].sort((a, b) => a - b)).toEqual(order);
  expect(s).toContain('1 working');
  expect(s).toContain('Ledger API · Added a token bucket per account; tests pass.'); // whose it is

  await press(r, 'Chat Fix the sitemap', 'onLongPress');
  // The sheet's Archive, not a row's own swipe button (they share the label): the one among the sheet's rows.
  const menu = r.root.findAll(n => n.type === (SheetRow as unknown) && n.props.label === 'Archive')[0];
  await ReactTestRenderer.act(async () => menu.props.onPress());
  await settle();
  expect(mockDb().chats.find(c => c.id === 'c_seo')!.archived).toBe(true);
  expect(texts(r)).not.toContain('Fix the sitemap');

  await press(r, 'Chat Rate limits on /transfers');
  await settle();
  expect(texts(r)).toContain('Add rate limits to /transfers.');
  await ReactTestRenderer.act(async () => r.unmount());
});
