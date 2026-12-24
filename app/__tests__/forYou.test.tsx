/**
 * For you, behind the bell on the Chats tab (2026-12-13; a tab before): every project's open todos, then the loops' notifications,
 * new ones counted on the bell until it has been looked at.
 */
import ReactTestRenderer from 'react-test-renderer';
import {Dimensions, PixelRatio} from 'react-native';

import {api} from '../src/api/client';
import * as loops from '../src/api/loops';
import {press, settle, startApp, texts, unboundedRowTexts} from './helpers';

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});
beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

test('todos and notifications, with the count on the bell', async () => {
  jest.spyOn(api, 'todos').mockResolvedValue({
    enabled: true,
    error: '',
    todos: [
      {id: 't1', text: 'Rotate the Stripe key', detail: '', why: '', kind: 'task', options: [], recommend: '', created_at: 1,
       project_id: null, project_name: 'A Project With A Very Long Name Indeed', project_path: '/x', added_by: 'agent'},
    ],
  } as any);
  jest.spyOn(loops, 'notifications').mockResolvedValue([
    {id: 7, loop_id: 'l1', loop_name: 'Model serving watch', chat_id: 'c1', kind: 'run', ok: 0,
     title: 'Two models are not answering on the Sparks this morning', body: 'Spark-3 and Spark-4 time out.', created_at: 1},
  ]);
  const r = await startApp();
  const bell = () => r.root.findAll(n => n.props.accessibilityLabel === 'For you' && typeof n.type === 'string')[0];
  await press(r, 'Chats');
  expect(texts(bell())).toContain('3'); // one todo, one new notification and a party's question
  await press(r, 'For you');
  await settle();
  const s = texts(r);
  expect(s).toContain('Todos · 1');
  expect(s).toContain('Rotate the Stripe key');
  expect(s).toContain('Two models are not answering on the Sparks this morning');
  expect(s).toContain('|1 todo|'); // looked at, so nothing is new any more
  expect(unboundedRowTexts(r)).toEqual([]);
  await press(r, 'Back');
  await settle();
  expect(texts(bell())).toContain('2'); // looked at: the todo and the question still count
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a long press offers the other actions: delete a todo, dismiss a notification', async () => {
  jest.spyOn(api, 'todos').mockResolvedValue({
    enabled: true,
    error: '',
    todos: [{id: 't1', text: 'Rotate the Stripe key', detail: '', why: '', kind: 'task', options: [], recommend: '', created_at: 1,
             project_id: null, project_name: '', project_path: '/x', added_by: 'agent'}],
  } as any);
  jest.spyOn(loops, 'notifications').mockResolvedValue([
    {id: 7, loop_id: 'l1', loop_name: 'Model serving watch', chat_id: 'c1', kind: 'run', ok: 1, title: 'All quiet', body: '', created_at: 1},
  ]);
  const del = jest.spyOn(api, 'deleteTodo').mockResolvedValue({deleted: 't1'});
  const dismiss = jest.spyOn(loops, 'dismissNotification').mockResolvedValue({deleted: 7});
  const r = await startApp();
  await press(r, 'Chats');
  await press(r, 'For you');
  await press(r, 'Rotate the Stripe key', 'onLongPress');
  const s = texts(r);
  expect(s).toContain('Mark done');
  expect(s).toContain('Hand to an agent');
  await press(r, 'Delete');
  expect(del).not.toHaveBeenCalled(); // asks once more
  await press(r, 'Tap again to delete it');
  expect(del).toHaveBeenCalledWith('t1');
  await press(r, 'Model serving watch: All quiet', 'onLongPress');
  expect(texts(r)).toContain('Open the run');
  await press(r, 'Dismiss');
  expect(dismiss).toHaveBeenCalledWith(7);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('sort and group: by project, oldest first', async () => {
  jest.spyOn(api, 'todos').mockResolvedValue({
    enabled: true,
    error: '',
    todos: [
      {id: 'a', text: 'Older todo in Alpha', detail: '', why: '', kind: 'task', options: [], recommend: '', created_at: 100,
       project_id: null, project_name: 'Alpha', project_path: '/a', added_by: 'agent'},
      {id: 'b', text: 'Newer todo in Beta', detail: '', why: '', kind: 'task', options: [], recommend: '', created_at: 300,
       project_id: null, project_name: 'Beta', project_path: '/b', added_by: 'agent'},
    ],
  } as any);
  jest.spyOn(loops, 'notifications').mockResolvedValue([
    {id: 9, loop_id: 'l1', loop_name: 'Beta watch', project_id: null, chat_id: null, kind: 'run', ok: 1, title: 'Beta is fine', body: '', created_at: 200},
  ]);
  const r = await startApp();
  await press(r, 'Chats');
  await press(r, 'For you');
  await press(r, 'Sort and group');
  await press(r, 'By project');
  await press(r, 'Oldest first');
  const s = texts(r);
  // Alpha's todo is the oldest item, so Alpha comes first; Beta's todo, then the watch's report.
  expect(s.indexOf('Older todo in Alpha')).toBeLessThan(s.indexOf('Newer todo in Beta'));
  expect(s).toContain('Alpha · 1 todo');
  await press(r, 'Newest first');
  const s2 = texts(r);
  expect(s2.indexOf('Newer todo in Beta')).toBeLessThan(s2.indexOf('Older todo in Alpha'));
  await press(r, 'Reset');
  expect(texts(r)).toContain('Todos · 2');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('swiping left: a todo offers Delete (asks once), a notification Dismiss', async () => {
  jest.spyOn(api, 'todos').mockResolvedValue({
    enabled: true,
    error: '',
    todos: [{id: 't9', text: 'Renew the domain', detail: '', why: '', kind: 'task', options: [], recommend: '', created_at: 1,
             project_id: null, project_name: '', project_path: '/x', added_by: 'agent'}],
  } as any);
  jest.spyOn(loops, 'notifications').mockResolvedValue([
    {id: 4, loop_id: 'l1', loop_name: 'Watch', chat_id: null, kind: 'run', ok: 1, title: 'Quiet night', body: '', created_at: 1},
  ]);
  const del = jest.spyOn(api, 'deleteTodo').mockResolvedValue({deleted: 't9'});
  const dismiss = jest.spyOn(loops, 'dismissNotification').mockResolvedValue({deleted: 4});
  del.mockClear();
  dismiss.mockClear();
  const r = await startApp();
  await press(r, 'Chats');
  await press(r, 'For you');
  await press(r, 'Delete');
  expect(del).not.toHaveBeenCalled();
  await press(r, 'Delete: tap again');
  expect(del).toHaveBeenCalledWith('t9');
  await press(r, 'Dismiss');
  expect(dismiss).toHaveBeenCalledWith(4);
  await ReactTestRenderer.act(async () => r.unmount());
});
