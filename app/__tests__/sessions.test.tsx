import ReactTestRenderer from 'react-test-renderer';

import type {Agent, Chat} from '../src/api/types';
import {mockDb} from '../src/api/mock';
import {sessionsOf} from '../src/screens/ProjectScreen';
import {press, settle, startApp, texts} from './helpers';

jest.useFakeTimers();

test('one order: waiting on you, working, then the newest, whoever started it', () => {
  const chat = (id: string, updated_at: number, busy = false) => ({id, updated_at, busy}) as Chat;
  const agent = (session_id: string, seen_at: number, status: Agent['status'] = 'idle') => ({session_id, seen_at, status}) as Agent;
  const got = sessionsOf(
    [chat('old', 10), chat('busy', 20, true), chat('new', 50)],
    [agent('idle', 40), agent('asks', 5, 'needs_you'), agent('works', 30, 'working')],
  );
  expect(got.map(s => s.chat?.id ?? s.agent!.session_id)).toEqual(['asks', 'works', 'busy', 'new', 'idle', 'old']);
});

test('a project has one list of sessions, chats and outside sessions together', async () => {
  const r = await startApp();
  const d = mockDb();
  const p = d.projects.find(x => x.id === 'p_party')!;
  const chats = d.chats.filter(c => c.project_id === p.id && !c.archived);
  const agents = d.agents.filter(a => a.project_id === p.id && a.status !== 'ended');
  expect(chats.length).toBeGreaterThan(0);
  expect(agents.length).toBeGreaterThan(0);
  await press(r, /^Level \d+ Party$/);
  await settle();
  const s = texts(r);
  expect(s).toContain(`Sessions · ${chats.length + agents.length}`);
  expect(s).not.toMatch(/\|Chats · /); // no separate Chats section on the page
  const labelled = (label: string) => r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.type === 'string').length;
  expect(labelled('Reply here')).toBe(chats.length);
  expect(labelled('Opens in Remote Control') + labelled('In a terminal only')).toBe(agents.length);
  // A chat line still opens the chat.
  await press(r, `Chat ${chats[0].title}`);
  await settle();
  expect(texts(r)).toContain(chats[0].title);
  await ReactTestRenderer.act(async () => r.unmount());
});
