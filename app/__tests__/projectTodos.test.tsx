/**
 * A project's todos on its page, against a fake server: the newest three until Show all,
 * the circle closes a task, and a decision is answered by picking an option.
 */
import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {Navigator} from '../src/nav';
import ProjectScreen from '../src/screens/ProjectScreen';

jest.mock('react-native-safe-area-context', () => {
  const mock = require('react-native-safe-area-context/jest/mock');
  return mock.default ?? mock;
});

const now = Date.now() / 1000;
const base = {detail: '', why: '', options: [] as string[], recommend: '', project_id: 'p1', project_name: 'Facetious', project_path: '/p'};
const todos = [
  {...base, id: 't1', kind: 'task', text: 'Reboot chonky', created_at: now - 3600},
  {...base, id: 't2', kind: 'decision', text: 'Ship 1.3.2?', options: ['Yes', 'No'], recommend: 'Yes', created_at: now - 7200},
  {...base, id: 't3', kind: 'task', text: 'Renew the domain', created_at: now - 86400},
  {...base, id: 't4', kind: 'task', text: 'An old ask', created_at: now - 90 * 86400},
];
const project = {id: 'p1', name: 'Facetious', path: '/p', machine: 'chonky', kind: 'app', color: '#088', pinned: false, archived: false,
  created_at: 0, updated_at: 0, last_active: 0, chats: 0, busy: false, xp: 0};
let patches: {url: string; body: any}[] = [];

beforeEach(async () => {
  patches = [];
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    if (init?.method === 'PATCH') patches.push({url, body: JSON.parse(init.body)});
    const path = url.replace('http://srv:8140', '').split('?')[0];
    const body =
      path === '/todos' ? {enabled: true, error: '', todos}
      : path === '/projects' ? [project]
      : path === '/projects/p1' ? {project, chats: [], requests: [], secrets: [], drops: [], agents: []}
      : {};
    return {ok: true, status: 200, text: async () => JSON.stringify(body)};
  });
  jest.useFakeTimers();
});
afterEach(() => jest.useRealTimers());

type R = ReactTestRenderer.ReactTestRenderer;
const texts = (r: R) =>
  r.root
    .findAll(n => (n.type as unknown) === 'Text')
    .map(n => n.children.filter(c => typeof c === 'string').join(''))
    .join('|');
const flush = async () => {
  for (let i = 0; i < 4; i++) await ReactTestRenderer.act(async () => { await Promise.resolve(); });
};
const press = async (r: R, label: string) => {
  const all = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props.onPress === 'function');
  if (!all.length) throw new Error(`nothing labelled ${label}`);
  await ReactTestRenderer.act(async () => all[all.length - 1].props.onPress());
  await flush();
};

test("a project's page shows its todos, closes and answers them", async () => {
  let r!: R;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<Navigator root={<ProjectScreen projectId="p1" />} />);
  });
  await flush();
  expect(texts(r)).toContain('Todos · 4 open');
  expect(texts(r)).toContain('Reboot chonky');
  expect(texts(r)).not.toContain('An old ask');
  await press(r, 'Show all 4 todos');
  expect(texts(r)).toContain('An old ask');

  await press(r, 'Done: Reboot chonky');
  expect(patches).toContainEqual({url: 'http://srv:8140/todos/t1', body: {done: true}});

  await press(r, 'Answer: Ship 1.3.2?');
  await press(r, 'Yes (suggested)');
  expect(patches).toContainEqual({url: 'http://srv:8140/todos/t2', body: {done: true, answer: 'Yes'}});
  r.unmount();
});

test('the grid shows each project its open todos as a badge', async () => {
  const {UnitsGrid} = require('../src/units/UnitsGrid');
  let r!: R;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(
      <UnitsGrid projects={[project, {...project, id: 'p2', name: 'Quiet'}]} defaultProjectId="" seen={{}} onOpen={() => {}} onMenu={() => {}} onRefresh={async () => {}} />,
    );
  });
  await flush();
  const labels = r.root.findAll(n => typeof n.props.accessibilityLabel === 'string' && (n.type as unknown) === 'View').map(n => n.props.accessibilityLabel);
  expect(labels).toContain('4 open todos');
  expect(labels.filter((l: string) => l.endsWith('open todos') || l.endsWith('open todo'))).toHaveLength(1);
  r.unmount();
});
