/**
 * A project's loops (docs/loops.md), against a fake server that answers Loopland's paths
 * as Party's server keeps them: the Loops section on the project page, a loop's page (its
 * runs, Run, a run opening as a Party chat), a new loop, and the narrow large-text check.
 */
import React from 'react';
import {Dimensions, PixelRatio} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';
import {saveConnection} from '../src/api/client';
import {Navigator} from '../src/nav';
import ProjectScreen from '../src/screens/ProjectScreen';
import LoopScreen from '../src/loops/LoopScreen';
import LoopSettingsScreen from '../src/loops/LoopSettingsScreen';
import NewLoopScreen from '../src/loops/NewLoopScreen';
import {loopLine} from '../src/loops/LoopsSection';
import {layout, unboundedRowTexts} from './helpers';

const now = Date.now() / 1000;
const LONG = 'A loop with a very long name that goes on and on past the edge of a folded phone';
const loopBase = {
  project_id: 'p1', session: 'fresh', session_chat_id: null, listening: false, refreshing: false, model: 'claude',
  runs_done: 3, archived_at: null, last_status: 'ok', icon: '', color: '', health: {fail_streak: 0},
  burst_left: 0, burst_total: 0, burst_goal: '', max_burst: 10,
};
const daily = {...loopBase, id: 'l1', name: 'Build', enabled: true, running: false, hours: 24, last_run: now - 3 * 3600, next_run: now + 2 * 3600};
const watch = {...loopBase, id: 'l2', name: LONG, enabled: false, running: false, hours: -1, last_run: null, next_run: null, health: {fail_streak: 2}};
const busy = {...loopBase, id: 'l3', name: 'Constant', enabled: true, running: true, hours: 0, last_run: now - 60, next_run: null};
const old = {...loopBase, id: 'l4', name: 'Old one', enabled: false, running: false, hours: 24, last_run: now - 9 * 86400, next_run: null, archived_at: now - 86400};
const detail = {
  ...daily, prompt: '# Build\n\nWork the project.', default_prompt: 'Look after it.', inbox: true, email_after: false, notify_after: false,
  wake_on_inbox: true, review_every: 5, review_options: [0, 5, 10, 20], review_prompt: '', default_review_prompt: 'Review.',
  review_pending: false, review_after_next: false, runs_until_review: 2, review_running: false, refresh_prompt: '',
  default_refresh_prompt: '', refresh_ctx_pct: 60, refresh_every: 0, session_no: 1, session_ticks: 0, machine_id: 'chonky',
  workdir: '/home/joe/projects/facetious', workdir_override: '', has_global: false, shared_prompts: [], runs: [],
  icon_own: '', color_own: '',
};
const timeline = {
  persistent: false,
  current_chat_id: null,
  more: false,
  segments: [
    {
      chat_id: 'c3', kind: 'run', number: 3, review: false, started_at: now - 3 * 3600, busy: false, ended: true,
      messages: [
        {id: 1, role: 'user', content: '# Build\n\nWork the project.', created_at: now - 3 * 3600, gus_prompt: true, truncated: false, tick: null, kind: ''},
        {id: 2, role: 'assistant', content: 'Run 3 is done: the tests pass.', created_at: now - 3 * 3500, gus_prompt: false},
      ],
    },
  ],
};
const project = {id: 'p1', name: 'Facetious', path: '/p', machine: 'chonky', kind: 'app', color: '#088', pinned: false, archived: false,
  created_at: 0, updated_at: 0, last_active: 0, chats: 0, busy: false, xp: 0};
const quiet = {...project, id: 'p2', name: 'Quiet'};
const chat = {id: 'c3', project_id: 'p1', title: 'Run 3', session_id: 's', model: 'claude', busy: false, archived: false,
  created_at: now, updated_at: now, last_text: '', error: ''};

let calls: {method: string; path: string; body: any}[] = [];

beforeEach(async () => {
  calls = [];
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    const method = init?.method ?? 'GET';
    const path = url.replace('http://srv:8140', '').split('?')[0];
    calls.push({method, path, body: init?.body ? JSON.parse(init.body) : undefined});
    const body =
      path === '/projects' ? [project, quiet]
      : path === '/projects/p1' ? {project, chats: [], requests: [], secrets: [], drops: [], agents: []}
      : path === '/projects/p2' ? {project: quiet, chats: [], requests: [], secrets: [], drops: [], agents: []}
      : path === '/projects/p1/loops' && method === 'GET' ? [old, daily, watch, busy]
      : path === '/projects/p1/loops' || (path === '/projects/p2/loops' && method === 'POST') ? {...detail, id: 'l9', name: 'Nightly', enabled: false}
      : path === '/projects/p2/loops' && method === 'GET' ? []
      : path === '/loops/l1' || path === '/loops/l1/run' || path === '/loops/l1/burst' ? {...detail, running: path === '/loops/l1/run'}
      : path === '/loops/l9' || path === '/loops/l9/run' ? {...detail, id: 'l9', name: 'Nightly'}
      : path === '/loops/l1/timeline' || path === '/loops/l9/timeline' ? timeline
      : path === '/chats/c3' ? {chat, messages: [], steps: []}
      : path === '/todos' ? {enabled: false, error: '', todos: []}
      : {};
    return {ok: true, status: 200, text: async () => JSON.stringify(body)};
  });
  jest.useFakeTimers();
});
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

type R = ReactTestRenderer.ReactTestRenderer;
const texts = (r: R) =>
  r.root
    .findAll(n => (n.type as unknown) === 'Text')
    .map(n => n.children.filter(c => typeof c === 'string').join(''))
    .join('|');
const flush = async () => {
  for (let i = 0; i < 5; i++) await ReactTestRenderer.act(async () => { await Promise.resolve(); });
};
const press = async (r: R, label: string, prop: 'onPress' | 'onLongPress' = 'onPress') => {
  const all = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props[prop] === 'function');
  if (!all.length) throw new Error(`nothing labelled ${label}`);
  await ReactTestRenderer.act(async () => all[all.length - 1].props[prop]());
  await flush();
};
const mount = async (el: React.ReactElement) => {
  let r!: R;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<Navigator root={el} />);
  });
  await flush();
  return r;
};

test("a project's page lists its loops: name, schedule, state, last run", async () => {
  const r = await mount(<ProjectScreen projectId="p1" />);
  const s = texts(r);
  expect(s).toContain('Loops · 4');
  expect(s).toContain('Build');
  expect(s).toContain('every 24 h · last run 3h ago · next in 2h');
  expect(s).toContain('on events only · never run');
  expect(s).toContain('2 failed in a row');
  expect(s).toContain('constant · last run 1m ago');
  expect(s).toMatch(/\|on\|/);
  expect(s).toMatch(/\|paused\|/);
  expect(s).toMatch(/\|running\|/);
  // Archived, last, and still there to unarchive.
  expect(s.indexOf('Old one')).toBeGreaterThan(s.indexOf('Constant'));
  expect(s).toMatch(/\|archived\|/);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a project with no loops shows only the way to add one', async () => {
  const r = await mount(<ProjectScreen projectId="p2" />);
  expect(texts(r)).toContain('Add a loop');
  expect(texts(r)).not.toContain('Loops ·');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the page still opens when the server has no loop routes', async () => {
  const real = (globalThis as any).fetch;
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) =>
    url.includes('/loops') ? {ok: false, status: 404, text: async () => '{"detail":"Not Found"}'} : real(url, init),
  );
  const r = await mount(<ProjectScreen projectId="p1" />);
  expect(texts(r)).toContain('Facetious');
  expect(texts(r)).not.toContain('Add a loop');
  expect(texts(r)).not.toContain('Not Found');
  await ReactTestRenderer.act(async () => r.unmount());
});

test("a loop's page: its runs, Run, and a run opens as a Party chat", async () => {
  const r = await mount(<ProjectScreen projectId="p1" />);
  await press(r, 'Loop Build, on');
  expect(calls.some(c => c.path === '/loops/l1')).toBe(true);
  expect(calls.some(c => c.path === '/loops/l1/timeline')).toBe(true);
  const s = texts(r);
  expect(s).toContain('Run 3');
  expect(s).toContain('Run 3 is done: the tests pass.');
  expect(s).toContain("The loop's prompt for this run");
  await press(r, 'Run');
  expect(calls).toContainEqual({method: 'POST', path: '/loops/l1/run', body: undefined});
  await press(r, 'Open Run 3');
  expect(calls.some(c => c.method === 'GET' && c.path === '/chats/c3')).toBe(true);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the long press sheet pauses a loop', async () => {
  const r = await mount(<ProjectScreen projectId="p1" />);
  await press(r, 'Loop Build, on', 'onLongPress');
  await press(r, 'Pause');
  expect(calls).toContainEqual({method: 'PATCH', path: '/loops/l1', body: {enabled: false}});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a new loop is made in its project, paused, then switched on and run', async () => {
  const r = await mount(<ProjectScreen projectId="p2" />);
  await press(r, 'Add a loop');
  expect(texts(r)).toContain('In Quiet');
  const name = r.root.findAll(n => n.props.accessibilityLabel === 'Name' && typeof n.props.onChangeText === 'function');
  await ReactTestRenderer.act(async () => name[name.length - 1].props.onChangeText('Nightly'));
  await press(r, 'Create');
  const made = calls.find(c => c.method === 'POST' && c.path === '/projects/p2/loops');
  expect(made?.body).toMatchObject({name: 'Nightly', hours: 24, review_every: 10, session: 'persistent'});
  expect(made?.body).not.toHaveProperty('model'); // the server's default: what chats use
  expect(calls).toContainEqual({method: 'PATCH', path: '/loops/l9', body: {enabled: true}});
  expect(calls.some(c => c.method === 'POST' && c.path === '/loops/l9/run')).toBe(true);
  await ReactTestRenderer.act(async () => r.unmount());
});

test('Run several times starts a burst with its goal', async () => {
  const r = await mount(<LoopSettingsScreen id="l1" name="Build" />);
  await press(r, 'Run several times');
  const goal = r.root.findAll(n => n.props.accessibilityLabel === 'Goal for these runs' && typeof n.props.onChangeText === 'function');
  await ReactTestRenderer.act(async () => goal[goal.length - 1].props.onChangeText('Ship the release'));
  await press(r, 'Start 3 runs');
  expect(calls).toContainEqual({method: 'POST', path: '/loops/l1/burst', body: {runs: 3, goal: 'Ship the release'}});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('the row line says a burst in flight', () => {
  expect(loopLine({...daily, burst_total: 5, burst_left: 2} as any)).toMatch(/^run 3 of 5 · /);
});

describe('at 340 px with text at 1.3x', () => {
  beforeEach(() => {
    jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
    jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
  });
  afterEach(() => jest.restoreAllMocks());

  const check = async (r: R, where: string) => {
    await layout(r as any, 340);
    await flush();
    expect({where, unbounded: unboundedRowTexts(r as any)}).toEqual({where, unbounded: []});
  };

  test('nothing in the loop screens runs off a narrow screen', async () => {
    const long = {...daily, name: LONG};
    (globalThis as any).fetch = ((real: any) => async (url: string, init: any) => {
      const path = url.replace('http://srv:8140', '').split('?')[0];
      if (path === '/projects/p1/loops') return {ok: true, status: 200, text: async () => JSON.stringify([long, watch, busy])};
      if (path === '/loops/l1') return {ok: true, status: 200, text: async () => JSON.stringify({...detail, name: LONG})};
      const lists: Record<string, unknown> = {
        '/loops/l1/checks': [{name: 'a-check-with-a-long-name.sh', file: 'checks/a-check-with-a-long-name.sh', schedule: 'every 3 hours', fire: 'on output', pattern: '', timeout_s: 60, problem: '', next_run: now + 600, last_run: null, running: false}],
        '/loops/l1/files': [{name: 'a-file-with-a-very-long-name-indeed-that-goes-on.md', size: 2048}],
        '/loops/l1/databases': [{name: 'jobs_with_a_long_database_name', format: 'csv', description: 'Jobs found', key: ['url'], fields: [{name: 'url', type: 'url', required: true}], count: 12}],
        '/loops/l1/prompts': [], '/prompts': [{id: 'x', name: 'A shared prompt with a long name', body: 'Be brief.', when: 'always'}],
        '/loops/l1/prompt_sets': [], '/prompt_sets': [],
        '/loops/l1/loaders': {dir: 'load', scripts: [{name: 'fetch-everything-first.sh', size: 300, mtime: now}], skipped: []},
        '/inbox/accounts': [{id: 'gus', name: 'Gus', address: 'gus@example.com', enabled: true, credential: true}],
        '/inbox/rules': [{id: 'r1', account_id: null, kind: 'sender', pattern: 'someone-with-a-long-address@example.com', project_id: 'p1', enabled: true}],
        '/loops/l1/hook': {url: null, wakes: false},
        '/loops/l1/folder': {root: '/p/.party/loops/build', path: '', dirs: ['notes'], files: [{name: 'LOOP.md', size: 900, mtime: now}]},
        '/inbox': [],
      };
      if (path in lists) return {ok: true, status: 200, text: async () => JSON.stringify(lists[path])};
      return real(url, init);
    })((globalThis as any).fetch);

    const r = await mount(<ProjectScreen projectId="p1" />);
    await check(r, 'project page with loops');
    await press(r, `Loop ${LONG}, on`, 'onLongPress');
    await check(r, 'loop sheet');
    await press(r, 'Close');
    await ReactTestRenderer.act(async () => r.unmount());

    const p2 = await mount(<ProjectScreen projectId="p2" />);
    await check(p2, 'project page without loops');
    await ReactTestRenderer.act(async () => p2.unmount());

    const l = await mount(<LoopScreen id="l1" name={LONG} />);
    await check(l, 'loop page');
    await ReactTestRenderer.act(async () => l.unmount());

    const st = await mount(<LoopSettingsScreen id="l1" name={LONG} />);
    await check(st, 'loop settings');
    await press(st, 'Run several times');
    await check(st, 'run several times');
    await ReactTestRenderer.act(async () => st.unmount());

    const pl = await mount(<LoopScreen id="l1" name={LONG} />);
    await press(pl, 'Pipeline');
    await check(pl, 'pipeline');
    await press(pl, 'Back');
    await press(pl, 'Add to the inbox');
    await check(pl, 'inbox sheet');
    await ReactTestRenderer.act(async () => pl.unmount());

    // Every page the settings menu opens.
    for (const page of ['Icon and colour', 'Schedule', 'Triggers', 'Model', 'Session', 'Notifications', 'Where it runs',
      'Instructions', 'Setup scripts', 'Prompts', 'Files', 'Review runs', 'Folder', 'Databases', 'Health and runs']) {
      const sp = await mount(<LoopSettingsScreen id="l1" name={LONG} />);
      await press(sp, page);
      await check(sp, page);
      await ReactTestRenderer.act(async () => sp.unmount());
    }

    const n = await mount(<NewLoopScreen projectId="p1" projectName={LONG} />);
    await check(n, 'new loop');
    await ReactTestRenderer.act(async () => n.unmount());
  });
});
