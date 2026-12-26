import {mockGroups, mockLearned, mockNotes, mockParties, mockQuestions, mockRoster, resetParties} from './mockParties';
import type {Agent, Card, Chat, Drop, Message, Model, Project, Upload, Request, Root, Settings, Step, Suggestion} from './types';

/**
 * DEMO MODE: a whole Party server in memory, answering the calls in docs/api.md. It is
 * what screenshots, the tests and "Try the demo" run on, so it carries every case a
 * screen has to draw: a pinned and a default project, a long name, every job, a busy
 * chat, agents waiting with an ask card (every question type) and a secret card, and
 * drops: a text and a file drop on Ledger API, and a loose one for the Units sheet.
 * Changes (answers, pins, looks, new chats) last until the app restarts.
 */
type DB = {
  projects: Project[];
  chats: Chat[];
  messages: Message[];
  steps: Step[];
  agents: Agent[];
  settings: Settings;
  models: Model[];
  /** The gateway the demo server says it uses: '' (none) unless a test sets one. */
  gateway: string;
  uploads: Record<string, Upload>;
  secrets: Record<number, Record<string, string>>;
  /** Each project's `.party/requests/*.json`, as the server reads them. */
  requests: Request[];
  /** Drops (server memory); a delivery records only the size, as the server does. */
  drops: Drop[];
  roots: Root[];
  suggestions: Suggestion[];
  /** The demo machine's folders: path to child names. Projects are the leaves with a .git. */
  fs: Record<string, {dirs: string[]; git?: boolean}>;
  ids: {message: number; step: number; card: number; chat: number};
  /** Each project's chats beyond the few the demo carries, so its level stays as seeded. */
  older: Record<string, number>;
};

let db: DB | null = null;

const H = 3600;
const D = 86400;

function seed(): DB {
  const now = Date.now() / 1000;
  const p = (
    id: string,
    name: string,
    kind: string,
    color: string,
    chats: number,
    idle: number,
    extra: Partial<Project> = {},
  ): Project => ({
    id,
    name,
    path: `/home/demo/projects/${name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`,
    machine: 'atlas',
    kind,
    color,
    pinned: false,
    archived: false,
    created_at: now - 90 * D,
    updated_at: now - idle,
    last_active: now - idle,
    chats,
    busy: false,
    look: null,
    ...extra,
  });
  const projects = [
    p('p_party', 'Party', 'app', '#3b6fc4', 14, 0.2 * H, {pinned: true, busy: true}),
    p('p_site', 'Lighthouse', 'site', '', 6, 3 * H),
    p('p_api', 'Ledger API', 'service', '#b8432f', 31, 26 * H, {pinned: true}),
    p('p_notes', 'Notes', 'files', '', 3, 5 * D),
    p('p_garden', 'Garden Planner', 'app', '#3f8f4f', 9, 2 * D),
    p('p_infra', 'Home Server', 'service', '', 1234, 9 * D), // a four-digit level, for the badge
    p('p_recipes', 'Recipes', 'files', '#e0a030', 2, 20 * D),
    p('p_long', 'A Project With A Very Long Name Indeed', 'other', '', 1, 45 * D),
    p('p_poems', 'Poems', 'files', '#8a5bb8', 0, 0),
    p('p_bot', 'Discord Bot', 'service', '#2f9e9e', 7, 70 * D, {look: {job: 'whiteMage', hair_style: 'tied', cape: true}, missing: true}),
  ];
  projects.find(x => x.id === 'p_poems')!.last_active = 0;
  const chat = (id: string, project_id: string, title: string, ago: number, last: string, busy = false): Chat => ({
    id,
    project_id,
    title,
    session_id: `sess-${id}`,
    model: '',
    busy,
    archived: false,
    created_at: now - ago - D,
    updated_at: now - ago,
    last_text: last,
    error: '',
  });
  const chats = [
    chat('c_units', 'p_party', 'Port the units screen', 0.1 * H, 'Reading units_view.dart…', true),
    {...chat('c_coord', 'p_party', 'Coordinator · Make the app start faster', 0.1 * H, 'Two agents are at work.'), source: 'party'},
    {...chat('c_eng1', 'p_party', 'Engineer 1 · Load the icons after the first screen', 0.1 * H, 'Timing ten cold starts with the old build first.'), source: 'party'},
    chat('c_icon', 'p_party', 'Draw a launcher icon', 5 * H, 'Done: a knight on a stone block, five densities.'),
    chat('c_seo', 'p_site', 'Fix the sitemap', 3 * H, 'The sitemap now lists all 48 pages.'),
    chat('c_rate', 'p_api', 'Rate limits on /transfers', 26 * H, 'Added a token bucket per account; tests pass.'),
    {...chat('c_beds', 'p_garden', 'Raised bed layout', 2 * D, 'Three beds of 4×8 ft fit with a 3 ft path.'), error: 'the turn ran past 3600 s and was stopped', error_unseen: true},
    chat('c_ups', 'p_infra', 'Why did the UPS beep', 9 * D, 'It was a self-test; the battery is fine.'),
  ];
  let mid = 0;
  const messages: Message[] = [];
  const say = (chat_id: string, role: 'user' | 'assistant', text: string, ago: number) =>
    messages.push({id: ++mid, chat_id, role, text, created_at: now - ago});
  say('c_units', 'user', 'Port the units screen from Gus to React Native.', 0.15 * H);
  say('c_coord', 'user', 'Engineer 1 finished "Load the icons after the first screen".\nIts checker: FLAGGED. It says the start is twice as fast, but nothing was measured.', 0.12 * H);
  messages[messages.length - 1].kind = 'party';
  say('c_coord', 'assistant', 'Engineer 1 measures it again. I hold the merge until then.', 0.11 * H);
  say('c_eng1', 'user', 'Load the icons after the first screen.', 0.4 * H);
  say('c_eng1', 'user', 'Verifier 1 commented in thread 3, "Load the icons after the first screen":\n\n@Engineer 1 ten starts are enough, **five before and five after**.', 0.3 * H);
  messages[messages.length - 1].kind = 'party';
  say('c_eng1', 'assistant', 'The icons load after the first frame now. I am timing ten cold starts to be sure.', 0.1 * H);
  say('c_icon', 'user', 'Draw a launcher icon: a pixel knight on a stone block.', 5.2 * H);
  say(
    'c_icon',
    'assistant',
    'Done: a **knight** on a stone block, rendered from the sprite code at five densities.\n\n- `mipmap-mdpi` 48 px\n- `mipmap-xxxhdpi` 192 px\n\nThe adaptive icon keeps the knight inside the safe zone.',
    5 * H,
  );
  say('c_seo', 'user', 'The sitemap is missing the blog posts.', 3.1 * H);
  say('c_seo', 'assistant', 'The sitemap now lists all 48 pages, blog posts included.', 3 * H);
  say('c_rate', 'user', 'Add rate limits to /transfers.', 26.2 * H);
  say('c_rate', 'assistant', 'Added a token bucket per account; tests pass.', 26 * H);
  say('c_beds', 'user', 'How do I lay out three raised beds in a 12×16 ft yard?', 2.1 * D);
  say('c_beds', 'assistant', 'Three beds of 4×8 ft fit with a 3 ft path between them.', 2 * D);
  // A reply that asks (the server's ask_user tool): the chat draws it as a card.
  say('c_beds', 'assistant', 'Two things decide the layout.', 1.9 * D);
  Object.assign(messages[messages.length - 1], {
    questions: [
      {question: 'Which way does the yard face?', header: 'Sun', options: [{label: 'South', description: 'Full sun most of the day'}, {label: 'North', description: 'Shade after noon'}, {label: 'East or west'}]},
      {question: 'What will you grow?', header: 'Crops', multiSelect: true, options: [{label: 'Tomatoes'}, {label: 'Greens'}, {label: 'Herbs'}, {label: 'Squash', description: 'Needs a wide bed of its own'}]},
    ],
  });
  say('c_ups', 'user', 'The UPS beeped twice at 3am. Why?', 9.1 * D);
  say('c_ups', 'assistant', 'It was a self-test; the battery is fine.', 9 * D);
  let sid = 0;
  const steps: Step[] = [];
  const step = (chat_id: string, turn: number, kind: Step['kind'], name: string, summary: string, ago: number) =>
    steps.push({id: ++sid, chat_id, turn, kind, name, summary, created_at: now - ago});
  step('c_icon', 1, 'tool', 'Read', 'src/units/pixels.ts', 5.1 * H);
  step('c_icon', 1, 'tool', 'Bash', 'node tool/render-icon.js', 5.05 * H);
  step('c_eng1', 1, 'tool', 'Edit', 'app/src/App.tsx', 0.39 * H);
  step('c_eng1', 1, 'text', '', 'The icons are behind the first frame now. Building it to **time the start**.', 0.37 * H);
  step('c_eng1', 1, 'tool', 'Bash', 'sleep 595; cat build.log', 0.35 * H);
  step('c_eng1', 1, 'tool', 'mcp__party__forum_comment', 'Timing it before and after.', 0.2 * H);
  step('c_eng1', 1, 'text', '', 'The icons load after the first frame now. I am timing…', 0.11 * H);
  step('c_units', 1, 'thinking', '', 'The grid sizes its columns like a max-extent grid.', 0.14 * H);
  step('c_units', 1, 'tool', 'Read', 'lib/units/units_view.dart', 0.13 * H);
  step('c_units', 1, 'tool', 'Bash', 'npx jest __tests__/sprites.test.ts', 0.11 * H);

  const card = (id: number, session_id: string, kind: Card['kind'], title: string, body: Card['body']): Card => ({
    id,
    session_id,
    kind,
    title,
    body,
    status: 'open',
    reply: null,
    created_at: now - 0.3 * H,
  });
  const agent = (a: Partial<Agent> & Pick<Agent, 'session_id' | 'title' | 'project_id'>): Agent => ({
    machine: 'atlas',
    cwd: projects.find(x => x.id === a.project_id)?.path ?? '/home/demo',
    branch: 'main',
    status: 'idle',
    status_text: '',
    links: [],
    url: '',
    started_at: now - 2 * H,
    seen_at: now - 0.5 * H,
    ended_at: null,
    cards: [],
    ...a,
  });
  const agents = [
    agent({
      session_id: 'a-release',
      project_id: 'p_party',
      title: 'Ship the first release',
      status: 'needs_you',
      status_text: 'Waiting on you: which store first?',
      seen_at: now - 0.2 * H,
      url: 'https://claude.ai/code',
      links: [{url: 'https://github.com/example/party/pull/12', label: 'PR #12'}],
    }),
    agent({
      session_id: 'a-key',
      project_id: 'p_api',
      title: 'Rotate the signing key',
      status: 'idle',
      status_text: 'Made a new key; it is in the card.',
      seen_at: now - 1 * H,
      cards: [card(2, 'a-key', 'secret', 'New signing key', {names: ['API key'], note: 'Paste it into the CI secrets.', expires_at: now + 3000})],
    }),
    agent({
      session_id: 'a-docs',
      project_id: 'p_party',
      title: 'Write the README',
      status: 'working',
      status_text: 'Taking screenshots for the README',
      branch: 'docs/readme',
      seen_at: now - 60,
    }),
    // Sessions mid-turn: their characters work on the units screen.
    agent({
      session_id: 'a-site',
      project_id: 'p_site',
      title: 'Fix the broken links',
      status: 'working',
      status_text: 'Checking every page for dead links',
      seen_at: now - 30,
    }),
    agent({
      session_id: 'a-infra',
      project_id: 'p_infra',
      title: 'Renew the certificates',
      status: 'working',
      status_text: 'Restarting the proxy',
      seen_at: now - 90,
    }),
    agent({
      session_id: 'a-notes',
      project_id: 'p_notes',
      title: 'Tidy the meeting notes',
      status: 'working',
      status_text: 'Merging duplicate pages',
      seen_at: now - 45,
    }),
    agent({
      session_id: 'a-garden',
      project_id: 'p_garden',
      title: 'Watering schedule',
      status: 'idle',
      status_text: 'Done for now.',
      seen_at: now - 2 * D + H,
    }),
    agent({
      session_id: 'a-loose',
      project_id: null,
      cwd: '/tmp/scratch',
      machine: 'laptop',
      title: 'Scratch session',
      status: 'idle',
      seen_at: now - 4 * H,
    }),
  ];
  const request = (r: Partial<Request> & Pick<Request, 'id' | 'project_id' | 'title' | 'questions'>): Request => ({
    version: 1,
    session_id: null,
    status: 'open',
    answers: null,
    note: null,
    created_at: now - 0.3 * H,
    updated_at: now - 0.3 * H,
    answered_at: null,
    by: null,
    ...r,
  });
  const requests: Request[] = [
    request({
      id: 'release-settings',
      project_id: 'p_party',
      session_id: 'a-release',
      title: 'Release settings',
      intro: 'A few choices before the **first release**.',
      created_at: now - 0.2 * H,
      questions: [
        {id: 'store', label: 'Which store first?', type: 'choice', options: ['Play Store', 'F-Droid', 'Both']},
        {id: 'name', label: 'App name', type: 'text', default: 'Party'},
        {id: 'notes', label: 'Release notes', type: 'long', optional: true, placeholder: 'What is new'},
        {id: 'platforms', label: 'Platforms', type: 'multi', options: ['Android', 'macOS', 'iOS'], default: ['Android']},
        {id: 'beta', label: 'Open a public beta?', type: 'yes_no'},
        {id: 'version', label: 'Version code', type: 'number', default: 1, help: 'Must go up with every release.'},
        {
          id: 'region',
          label: 'Launch region',
          type: 'choice',
          options: ['Everywhere', 'North America', 'Europe', 'Asia', 'Oceania', 'Africa', 'South America'],
          optional: true,
        },
      ],
    }),
    request({
      id: 'ledger-db',
      project_id: 'p_api',
      session_id: 'a-key',
      title: 'Which database for the ledger?',
      created_at: now - 1.5 * H,
      questions: [
        {id: 'db', label: 'Database', type: 'choice', options: ['Postgres', 'SQLite']},
        {id: 'why', label: 'Anything I should know?', type: 'long', optional: true},
      ],
    }),
    request({
      id: 'bed-size',
      project_id: 'p_garden',
      session_id: 'a-garden',
      title: 'Raised bed size',
      status: 'answered',
      created_at: now - 1.2 * D,
      answered_at: now - 1 * D,
      updated_at: now - 1 * D,
      by: 'app',
      questions: [
        {id: 'size', label: 'Bed size', type: 'choice', options: ['4×4 ft', '4×8 ft']},
        {id: 'count', label: 'How many beds?', type: 'number'},
        {id: 'cedar', label: 'Cedar boards?', type: 'yes_no'},
      ],
      answers: {size: '4×8 ft', count: 3, cedar: true},
    }),
  ];
  const drop = (id: string, project_id: string | null, label: string, kind: 'text' | 'file', dest: string, extra: Partial<Drop> = {}): Drop => ({
    id,
    project_id,
    session_id: 'a-key',
    label,
    kind,
    dest,
    overwrite: false,
    status: 'waiting',
    created_at: now - 0.3 * H,
    expires_at: now + 23 * H,
    delivered_at: null,
    size: null,
    ...extra,
  });
  const drops: Drop[] = [
    drop('d_stripe', 'p_api', 'Stripe secret key', 'text', '/home/demo/projects/ledger-api/.secrets/stripe_key', {
      hint: 'starts with sk_live_',
      note: 'Dashboard > Developers > API keys > Secret key (Reveal).',
    }),
    drop('d_gcp', 'p_api', 'Google service account', 'file', '/home/demo/.config/ledger/service-account.json', {
      hint: 'JSON',
      note: 'Cloud console > IAM > Service accounts > ledger-sync > Keys > Add key.',
      created_at: now - 0.1 * H,
    }),
    drop('d_loose', null, 'Hugging Face token', 'text', '/home/demo/.cache/huggingface/token', {hint: 'starts with hf_'}),
  ];
  return {
    requests,
    drops,
    projects,
    chats,
    messages,
    steps,
    agents,
    settings: {default_project: 'p_party', chat_model: ''},
    uploads: {},
    gateway: '',
    models: [
      ...[['', 'Claude Code default'], ['opus', 'Opus'], ['sonnet', 'Sonnet'], ['haiku', 'Haiku']].map(([id, label]) => ({
        id, label, base_url: '', name: id, has_key: false, context: null, max_output: null, builtin: true,
      })),
      {id: 'm_qwen', label: 'Local Qwen on the workstation', base_url: 'http://workstation.local:8000', name: 'qwen3-coder-30b-instruct', has_key: false, context: 120000, max_output: 8000, builtin: false},
      {id: 'm_small', label: 'The quick one', base_url: 'http://workstation.local:8002', name: 'quick', has_key: false, context: 32768, max_output: 8000, builtin: false},
      {id: 'm_big', label: 'The big one', base_url: 'http://workstation.local:8001', name: 'big', has_key: false, context: null, max_output: null, unavailable: 'Its server does not answer', builtin: false},
    ],
    secrets: {2: {'API key': 'sk-demo-1f2e3d4c5b6a'}},
    roots: [
      {
        id: 'r1',
        path: '/home/demo/projects',
        depth: 1,
        mode: 'git',
        exclude: [],
        created_at: now - 90 * D,
        last_scan: now - 2 * H,
        found: 9,
      },
    ],
    suggestions: [
      {path: '/home/demo/work/client-site', sessions: 4, last_seen: now - 3 * H},
      {path: '/home/demo/scratch/experiments', sessions: 1, last_seen: now - 6 * D},
    ],
    fs: {
      '/home/demo': {dirs: ['projects', 'work', 'scratch', 'Documents']},
      '/home/demo/projects': {
        dirs: projects.filter(x => x.path.startsWith('/home/demo/projects/')).map(x => x.path.split('/').pop()!).concat(['old-blog']),
      },
      '/home/demo/work': {dirs: ['client-site', 'invoices']},
      '/home/demo/work/client-site': {dirs: ['src', 'public'], git: true},
      '/home/demo/projects/old-blog': {dirs: ['posts'], git: true},
      '/home/demo/scratch': {dirs: ['experiments']},
      '/home/demo/scratch/experiments': {dirs: []},
      '/home/demo/Documents': {dirs: ['Taxes', 'Letters']},
    },
    ids: {message: mid, step: sid, card: 10, chat: 100},
    older: Object.fromEntries(projects.map(x => [x.id, x.chats - chats.filter(c => c.project_id === x.id).length])),
  };
}

export function resetMock() {
  db = null;
  demoPosts = null;
  demoNotes = null;
  resetParties();
}

const sentWith = (d: DB, ids?: string[]) => (ids ?? []).map(i => d.uploads[i]).filter(Boolean);

class MockError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const sorted = (ps: Project[]) =>
  [...ps].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.last_active - a.last_active);

function recount(d: DB) {
  for (const p of d.projects) {
    const cs = d.chats.filter(c => c.project_id === p.id);
    p.chats = (d.older[p.id] ?? 0) + cs.filter(c => !c.archived).length;
    p.busy = cs.some(c => c.busy);
  }
}

/** A short fake turn: two steps, then a reply. */
function runTurn(d: DB, chat: Chat, text: string) {
  const now = () => Date.now() / 1000;
  chat.busy = true;
  const turn = d.messages.filter(m => m.chat_id === chat.id && m.role === 'user').length;
  recount(d);
  setTimeout(() => {
    d.steps.push({id: ++d.ids.step, chat_id: chat.id, turn, kind: 'tool', name: 'Read', summary: 'README.md', created_at: now()});
  }, 600);
  setTimeout(() => {
    d.steps.push({id: ++d.ids.step, chat_id: chat.id, turn, kind: 'tool', name: 'Bash', summary: 'git status', created_at: now()});
  }, 1400);
  setTimeout(() => {
    if (!chat.busy) return;
    const reply = `This is a demo server, so nothing ran. You said:\n\n> ${text.split('\n')[0]}`;
    d.messages.push({id: ++d.ids.message, chat_id: chat.id, role: 'assistant', text: reply, created_at: now()});
    chat.busy = false;
    chat.last_text = 'This is a demo server, so nothing ran.';
    chat.updated_at = now();
    const p = d.projects.find(x => x.id === chat.project_id);
    if (p) p.last_active = now();
    recount(d);
  }, 2600);
}

const delay = () => new Promise<void>(r => setTimeout(r, 120));

/** React Native's URLSearchParams has no `get`. */
function query(qs: string): {get: (k: string) => string | null} {
  const m = new Map<string, string>();
  for (const part of qs.split('&')) {
    if (!part) continue;
    const [k, v = ''] = part.split('=');
    m.set(decodeURIComponent(k), decodeURIComponent(v));
  }
  return {get: k => m.get(k) ?? null};
}

export async function mockFetch(method: string, fullPath: string, body?: any): Promise<unknown> {
  if (!db) db = seed();
  const d = db;
  await delay();
  const [path, qs] = fullPath.split('?');
  const q = query(qs ?? '');
  const parts = path.split('/').filter(Boolean).map(decodeURIComponent);
  const now = Date.now() / 1000;
  const notFound = () => {
    throw new MockError('Not found', 404);
  };
  // A few todos and loop reports, so For you shows what it is for.
  const extra = d as unknown as {todos?: any[]; notes?: any[]};
  if (!extra.todos) {
    const [p1, p2] = d.projects;
    extra.todos = [
      {id: 'dt1', text: 'Rotate the Stripe test key', detail: 'It showed up in a build log.', why: '', kind: 'task',
       options: [], recommend: '', created_at: now - 3 * 3600, project_id: p1?.id ?? null, project_name: p1?.name ?? '',
       project_path: p1?.path ?? '', added_by: 'agent'},
      {id: 'dt2', text: 'Ship 1.3.2 to production?', detail: '', why: 'Crash-free 99.8% over 3 days', kind: 'decision',
       options: ['Yes, ship it', 'Not yet'], recommend: 'Yes, ship it', created_at: now - 26 * 3600,
       project_id: p2?.id ?? null, project_name: p2?.name ?? '', project_path: p2?.path ?? '', added_by: 'agent'},
    ];
    extra.notes = [
      {id: 2, loop_id: 'demo-loop', loop_name: 'Nightly build', project_id: p1?.id ?? null, chat_id: null, kind: 'run', ok: 1,
       title: 'Build is green, two flaky tests fixed', body: 'Both were timing out on the CI runner; they wait for the server now.',
       created_at: now - 2 * 3600},
      {id: 1, loop_id: 'demo-watch', loop_name: 'Uptime watch', project_id: p2?.id ?? null, chat_id: null, kind: 'run', ok: 0,
       title: 'The API answered 502 for four minutes', body: 'It recovered on its own at 03:12; the logs point at a deploy.',
       created_at: now - 9 * 3600},
    ];
  }
  if (path === '/todos' && method === 'GET') {
    // Waiting drops are todos too (2026-12-06); one from no project lands on the first.
    const dropTodos = d.drops
      .filter(x => x.status === 'waiting')
      .map(x => {
        const p = d.projects.find(y => y.id === x.project_id) ?? d.projects[0];
        return {id: x.id, text: x.label, detail: x.note ?? '', why: '', kind: 'drop', options: [], recommend: '',
                created_at: x.created_at, project_id: p?.id ?? null, project_name: p?.name ?? '', project_path: p?.path ?? '',
                added_by: 'agent', drop: {id: x.id, kind: x.kind, dest: x.dest, hint: x.hint, overwrite: x.overwrite, expires_at: x.expires_at}};
      });
    const all = [...dropTodos, ...extra.todos!];
    const pid = q.get('project_id');
    return {enabled: true, error: '', todos: pid ? all.filter(t => t.project_id === pid) : all};
  }
  if (parts[0] === 'todos' && parts[1] && method === 'PATCH') {
    const dr = d.drops.find(x => x.id === parts[1] && x.status === 'waiting');
    if (dr && body?.done) dr.status = 'dismissed';
    if (body?.done) extra.todos = extra.todos!.filter(t => t.id !== parts[1]);
    return {id: parts[1]};
  }
  if (parts[0] === 'todos' && parts[1] && method === 'DELETE') {
    extra.todos = extra.todos!.filter(t => t.id !== parts[1]);
    return {deleted: parts[1]};
  }
  if (path === '/notifications' && method === 'GET') return extra.notes;
  if (parts[0] === 'notifications' && parts[1] && method === 'DELETE') {
    extra.notes = extra.notes!.filter(n => String(n.id) !== parts[1]);
    return {deleted: Number(parts[1])};
  }
  // Nor loops (docs/loops.md): each project has none, so its page offers to add one.
  if (parts[0] === 'projects' && parts[2] === 'loops' && method === 'GET') return [];
  // One competition on the Party project, so the board can be seen without a server.
  // Making and running competitions in the demo: nothing really runs.
  if (parts[0] === 'projects' && parts[2] === 'competitions-options') {
    const claude = ['opus', 'sonnet', 'fable', 'haiku'].map(m => ({kind: 'claude', model: m, label: `Claude ${m[0].toUpperCase()}${m.slice(1)}`}));
    return {competitors: [...claude, {kind: 'gateway', model: 'local', label: 'Local model'}],
      judges: claude.map(c => ({model: c.model, label: c.label})), defaults: {judge: 'fable', rounds: 3, target: 9, minutes: 60}};
  }
  if (parts[0] === 'projects' && parts[2] === 'competitions' && !parts[3] && method === 'POST') return {slug: 'stick-figure', setup_chat: null};
  if (parts[0] === 'projects' && parts[2] === 'competitions' && parts[4] === 'start') return {started: true, pid: 1};
  if (parts[0] === 'projects' && parts[2] === 'competitions' && parts[4] === 'stop') return {stopping: true};
  if (parts[0] === 'projects' && parts[2] === 'competitions' && parts[4] === 'add-round') return {max_rounds: 4};
  // The demo competition's findings board; likes are kept for the session.
  if (parts[0] === 'projects' && parts[2] === 'competitions' && parts[4] === 'board') {
    const posts = (demoPosts ??= demoBoard(now));
    if (parts[5] && parts[6] === 'like') {
      const p = posts.find(x => x.id === parts[5]);
      if (!p) return notFound();
      const on = method === 'POST';
      if (p.liked !== on) Object.assign(p, {liked: on, likes: p.likes + (on ? 1 : -1)});
      return {id: p.id, liked: p.liked, likes: p.likes};
    }
    return {posts, contribution: {P1: 1, P2: 0, P3: 0}, owner: 'you'};
  }
  // Feedback on the demo competition, kept for the session.
  if (parts[0] === 'projects' && parts[2] === 'competitions' && parts[4] === 'feedback') {
    const notes = (demoNotes ??= [
      {index: 0, ts: new Date((now - 2400) * 1000).toISOString(), to: 'P2', text: 'Your forearms run long: measure them against the reference.',
        applies: {builds: 3, judging: null, seen: true}},
    ]);
    if (method === 'POST') {
      const n = {index: notes.length, ts: new Date(now * 1000).toISOString(), to: body?.to ?? 'all', text: String(body?.text ?? '').trim(),
        // Round 3, the last, is building: only its judging is left.
        applies: {builds: null, judging: body?.to === 'judge' || body?.to === 'all' ? 3 : null, seen: false}};
      notes.push(n);
      return n;
    }
    if (method === 'DELETE') {
      const i = Number(parts[5]);
      const [gone] = notes.splice(i, 1);
      notes.forEach((n, j) => (n.index = j));
      return {deleted: gone};
    }
    return {targets: ['all', 'judge', 'P1', 'P2', 'P3'], notes: [...notes].reverse()};
  }
  // Every project's competitions, for the Competitions tab: the one demo competition.
  if (parts[0] === 'projects' && parts[2] === 'competitions' && parts[4] === 'traces') {
    return {url: '/downloads/demo.zip', name: 'demo-traces.zip', size: 3 * 1048576, expires_in: 1800};
  }
  // How the demo's models do across competitions.
  if (path === '/competitions/models/head-to-head') {
    return {a: q.get('a'), b: q.get('b'), meetings: 2, a_wins: 2, b_wins: 0, ties: 0, a_share: 1, rounds: [
      {title: 'Most accurate stick figure', slug: 'stick-figure', round: 1, a: {label: 'P1', score: 7.9, dq: false}, b: {label: 'P2', score: 7.4, dq: false}, winner: 'a'},
      {title: 'Most accurate stick figure', slug: 'stick-figure', round: 2, a: {label: 'P1', score: 8.6, dq: false}, b: {label: 'P2', score: 7.1, dq: false}, winner: 'a'}]};
  }
  if (path === '/competitions/models') {
    const model = (key: string, label: string, group: string, beat: number, scores: number[], dqs: number, tokens: number) => ({
      key, kind: key.split('/')[0], model: key.split('/')[1], label, group, rounds: scores.length, competitions: 1, beat,
      avg_rank: 1 + (1 - beat) * 2, avg_score: scores.filter(x => x > 0).reduce((a, b) => a + b, 0) / Math.max(1, scores.filter(x => x > 0).length),
      avg_score_with_dqs: scores.reduce((a, b) => a + b, 0) / scores.length, best_score: Math.max(...scores),
      wins: beat > 0.8 ? scores.length : 0, competitions_won: 0, dqs, dq_rate: dqs / scores.length, improvement: 0.5,
      tokens_per_round: {prompt: tokens, completion: Math.round(tokens / 150), rounds_measured: scores.length}, minutes_per_round: 42,
      per_competition: [{project_id: 'p_party', project_name: 'Party', slug: 'stick-figure', title: 'Most accurate stick figure', won: false,
        rounds: scores.map((sc, i) => ({round: i + 1, label: 'P1', score: sc, dq: sc === 0, rank: 1, entries: 3, beat, ended: null, tokens: null, minutes: 42}))}],
    });
    return {competitions: 1, rounds: 2, note: '', models: [
      model('claude/opus', 'Opus (latest)', 'Claude', 1, [7.9, 8.6], 0, 9100000),
      model('gateway/local', 'Local model', 'Local', 0.5, [7.4, 7.1], 0, 700000),
      model('codex/sol', 'GPT Sol · Codex', 'Codex', 0, [6, 0], 1, 2400000)]};
  }
  if (parts[0] === 'party-questions') return mockQuestions(now);
  if (parts[0] === 'party-memories') return mockNotes(method, parts, qs ?? '', body, now) ?? notFound();
  if (parts[0] === 'party-groups') return mockGroups(method, parts, body, now) ?? notFound();
  if (parts[0] === 'roster-skills' || parts[0] === 'roster-notes') return mockLearned(method, parts, body, now) ?? notFound();
  if (parts[0] === 'roster') return mockRoster(method, parts, body, now) ?? notFound();
  if (parts[0] === 'parties') {
    return mockParties(method, parts, qs ?? '', body, now, id => d.projects.find(p => p.id === id)?.name ?? '') ?? notFound();
  }
  if (path === '/competitions' && method === 'GET') {
    const {spec: _s, leaderboard: _l, brief: _b, rubric: _r, events: _e, live: _v, rounds: _o, runner: _n, ...summary} = demoCompetition(now);
    return [{...summary, project_id: 'p_party', project_name: 'Party'}];
  }
  if (parts[0] === 'projects' && parts[2] === 'competitions' && method === 'GET') {
    const c = demoCompetition(now);
    if (parts[1] !== 'p_party') return parts[3] ? notFound() : [];
    if (!parts[3]) {
      const {spec: _s, leaderboard: _l, brief: _b, rubric: _r, events: _e, live: _v, rounds: _o, runner: _n, ...summary} = c;
      return [summary];
    }
    if (parts[3] !== c.slug) return notFound();
    if (parts[4] === 'rounds' && parts[5] && parts[6]) return demoCompetitor(c, Number(parts[5]), parts[6], now) ?? notFound();
    return c;
  }
  const visibleAgents = () => d.agents.filter(a => a.status !== 'ended' || a.cards.some(c => c.status === 'open'));
  const withOpen = (a: Agent): Agent => ({...a, cards: a.cards.filter(c => c.status === 'open')});
  const findCard = (id: number) => {
    for (const a of d.agents) {
      const c = a.cards.find(x => x.id === id);
      if (c) return {a, c};
    }
    return notFound();
  };
  const settle = (a: Agent) => {
    if (!a.cards.some(c => c.status === 'open') && a.status === 'needs_you') {
      a.status = 'working';
      a.status_text = 'Carrying on with your answer';
    }
  };

  const deferred = (r: Request) => r.status === 'open' && (r.deferred_until ?? 0) > Date.now() / 1000;
  const withRequests = (p: Project): Project => ({
    ...p,
    working:
      d.chats.filter(c => c.project_id === p.id && c.busy).length +
      d.agents.filter(a => a.project_id === p.id && a.status === 'working').length,
    requests_open: d.requests.filter(r => r.project_id === p.id && r.status === 'open' && !deferred(r)).length,
    requests_deferred: d.requests.filter(r => r.project_id === p.id && deferred(r)).length,
    drops_waiting: d.drops.filter(x => x.project_id === p.id && x.status === 'waiting').length,
    chats_failed: d.chats.filter(c => c.project_id === p.id && !c.archived && !c.busy && !!c.error && c.error_unseen).length,
    needs_you:
      d.requests.some(r => r.project_id === p.id && r.status === 'open' && !deferred(r)) ||
      d.drops.some(x => x.project_id === p.id && x.status === 'waiting') ||
      d.agents.some(a => a.project_id === p.id && a.status === 'needs_you'),
  });
  const isGit = (path: string) => !!d.fs[path]?.git || d.projects.some(x => x.path === path);
  switch (parts[0]) {
    case 'roots': {
      if (parts.length === 1) {
        if (method === 'POST') {
          if (d.roots.some(r => r.path === body.path)) throw new MockError('That folder is already watched', 409);
          const kids = d.fs[body.path]?.dirs ?? [];
          const r: Root = {
            id: `r${d.roots.length + 2}`,
            path: body.path,
            depth: body.depth ?? 1,
            mode: body.mode ?? 'git',
            exclude: body.exclude ?? [],
            created_at: now,
            last_scan: now,
            found: kids.filter(k => body.mode === 'any' || isGit(`${body.path}/${k}`)).length,
          };
          d.roots.push(r);
          return r;
        }
        return d.roots;
      }
      const r = d.roots.find(x => x.id === parts[1]) ?? notFound();
      if (method === 'DELETE') {
        d.roots = d.roots.filter(x => x !== r);
        return null;
      }
      r.last_scan = now;
      return r;
    }
    case 'fs': {
      const path = (q.get('path') || '/home/demo').replace(/\/+$/, '') || '/';
      const node = d.fs[path];
      const kids = node?.dirs ?? [];
      const parent = path === '/' ? null : path.split('/').slice(0, -1).join('/') || '/';
      return {
        path,
        parent,
        dirs: kids.map(name => {
          const full = `${path === '/' ? '' : path}/${name}`;
          return {
            name,
            path: full,
            is_project: isGit(full),
            is_git: isGit(full),
            registered: d.projects.find(x => x.path === full)?.id ?? null,
          };
        }),
      };
    }
    case 'releases':
      // The demo has no builds to offer.
      throw new MockError('No release published', 404);
    case 'health':
      return {ok: true, version: '0.1.0', name: 'Demo party'};
    case 'models': {
      if (parts[1] === 'test') {
        if (!body.base_url) return {ok: true, detail: 'runs on the plan Claude Code is logged in to'};
        return /^https?:\/\//.test(body.base_url)
          ? {ok: true, detail: `${body.name} answered`}
          : {ok: false, detail: `could not reach ${body.base_url}`};
      }
      if (parts.length === 1) {
        if (method === 'POST') {
          if (!body.label?.trim()) throw new MockError('label: give the model a name', 400);
          const m: Model = {
            id: `m_${Math.random().toString(36).slice(2, 6)}`, label: body.label.trim(), base_url: body.base_url ?? '', name: body.name,
            has_key: !!body.api_key, context: body.context ?? null, max_output: body.max_output ?? null, builtin: false,
          };
          d.models.push(m);
          return m;
        }
        return {models: d.models, gateway: d.gateway};
      }
      const m = d.models.find(x => x.id === parts[1] && !x.builtin);
      if (!m) throw new MockError('no such model', 404);
      if (method === 'DELETE') {
        d.models = d.models.filter(x => x !== m);
        if (d.settings.chat_model === m.id) d.settings.chat_model = '';
        return null;
      }
      const {api_key, ...rest} = body;
      Object.assign(m, rest, api_key !== undefined ? {has_key: !!api_key} : {});
      return m;
    }
    case 'settings':
      if (method === 'PATCH') Object.assign(d.settings, body);
      return {...d.settings};
    case 'projects': {
      if (parts[1] === 'suggestions') {
        if (parts[2] === 'dismiss') {
          d.suggestions = d.suggestions.filter(x => x.path !== body.path);
          return {ok: true};
        }
        return d.suggestions;
      }
      if (parts.length === 1) {
        if (method === 'POST') {
          const p: Project = {
            id: `p_${Math.random().toString(36).slice(2, 6)}`,
            name: body.name || body.path.split('/').pop(),
            path: body.path,
            machine: body.machine || 'atlas',
            kind: body.kind || 'other',
            color: body.color || '',
            pinned: false,
            archived: false,
            created_at: now,
            updated_at: now,
            last_active: 0,
            chats: 0,
            busy: false,
            look: null,
          };
          if (d.projects.some(x => x.path === body.path && !x.archived)) throw new MockError('Another project has that folder', 409);
          d.projects.push(p);
          d.suggestions = d.suggestions.filter(x => x.path !== body.path);
          return p;
        }
        return sorted(d.projects.filter(p => p.archived === (q.get('archived') === '1'))).map(withRequests);
      }
      const p = d.projects.find(x => x.id === parts[1]) ?? notFound();
      // The demo has no folders to look in: two made-up paths, so the chooser has something.
      if (parts[2] === 'icons') {
        const p = d.projects.find(x => x.id === parts[1]);
        return {
          icons: [{path: 'ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-1024x1024@1x.png'}, {path: 'web/favicon.png'}],
          icon_path: p?.icon_path ?? '',
          shown: null,
        };
      }
      if (parts[2] === 'requests') {
        const r = d.requests.find(x => x.project_id === p.id && x.id === parts[3]) ?? notFound();
        if (r.status !== 'open') throw new MockError('That request is not open', 409);
        if (parts[4] === 'answer') {
          const missing = r.questions.find(x => !x.optional && (body.answers?.[x.id] == null || body.answers?.[x.id] === ''));
          if (missing) throw new MockError(`Answer "${missing.label}"`, 422);
          Object.assign(r, {status: 'answered', answers: body.answers, note: body.note ?? null, answered_at: now, updated_at: now, by: 'app'});
        } else if (parts[4] === 'dismiss') {
          Object.assign(r, {status: 'dismissed', updated_at: now, answered_at: now, by: 'app'});
        }
        if (parts[4] === 'defer' || parts[4] === 'undefer') {
          r.deferred_until = parts[4] === 'defer' ? new Date(`${body.until}T00:00:00`).getTime() / 1000 : null;
          return r;
        }
        const a = d.agents.find(x => x.session_id === r.session_id);
        if (a && a.status === 'needs_you') {
          a.status = 'working';
          a.status_text = 'Carrying on with your answer';
        }
        return r;
      }
      if (method === 'PATCH') {
        Object.assign(p, body);
        p.updated_at = now;
        return withRequests(p);
      }
      const reqs = d.requests.filter(r => r.project_id === p.id);
      const week = now - 7 * D;
      return {
        project: withRequests(p),
        requests: [
          ...reqs.filter(r => r.status === 'open' && !deferred(r)).sort((x, y) => x.created_at - y.created_at),
          ...reqs
            .filter(r => r.status !== 'open' && (r.answered_at ?? r.updated_at ?? 0) > week)
            .sort((x, y) => (y.answered_at ?? 0) - (x.answered_at ?? 0)),
        ],
        deferred: reqs.filter(deferred).sort((x, y) => (x.deferred_until ?? 0) - (y.deferred_until ?? 0)),
        drops: [
          ...d.drops.filter(x => x.project_id === p.id && x.status === 'waiting').sort((x, y) => x.created_at - y.created_at),
          ...d.drops.filter(x => x.project_id === p.id && x.status !== 'waiting'),
        ],
        secrets: d.agents
          .filter(a => a.project_id === p.id)
          .flatMap(a => a.cards.filter(c => c.kind === 'secret' && c.status === 'open')),
        chats: d.chats.filter(c => c.project_id === p.id && !c.archived).sort((a, b) => b.updated_at - a.updated_at),
        agents: visibleAgents().filter(a => a.project_id === p.id).map(withOpen),
      };
    }
    case 'uploads': {
      const mime = body.mime || (/\.(png|jpe?g|gif|webp)$/i.test(body.name) ? 'image/png' : 'application/octet-stream');
      const u = {id: `u_${Object.keys(d.uploads).length + 1}`, name: body.name, mime, size: body.size ?? 1000, kind: mime.startsWith('image/') ? ('image' as const) : ('file' as const)};
      d.uploads[u.id] = u;
      return u;
    }
    case 'chats': {
      if (parts.length === 1) {
        if (method === 'POST') {
          const c: Chat = {
            id: `c_${++d.ids.chat}`,
            project_id: body.project_id,
            title: body.text ? body.text.split('\n')[0].slice(0, 60) : 'New chat',
            session_id: null,
            model: body.model || '',
            effort: body.effort || '',
            busy: false,
            archived: false,
            created_at: now,
            updated_at: now,
            last_text: '',
            error: '',
          };
          d.chats.push(c);
          if (body.text || body.attachments?.length) {
            d.messages.push({id: ++d.ids.message, chat_id: c.id, role: 'user', text: body.text ?? '', created_at: now, attachments: sentWith(d, body.attachments)});
            runTurn(d, c, body.text ?? '');
          }
          recount(d);
          return c;
        }
        const pid = q.get('project_id');
        return d.chats
          .filter(c => !c.archived && (!pid || c.project_id === pid))
          .sort((a, b) => b.updated_at - a.updated_at);
      }
      const c = d.chats.find(x => x.id === parts[1]) ?? notFound();
      if (parts[2] === 'messages' && method === 'POST') {
        if (body.answer_to != null) {
          const asked = d.messages.find(x => x.id === body.answer_to && x.chat_id === c.id && x.questions);
          if (!asked) throw new MockError('answer_to: no question there', 404);
          if (asked.answers) throw new MockError('Those questions are already answered.', 409);
          asked.answers = body.answers ?? {};
        }
        const m: Message = {id: ++d.ids.message, chat_id: c.id, role: 'user', text: body.text ?? '', created_at: now, attachments: sentWith(d, body.attachments)};
        d.messages.push(m);
        c.updated_at = now;
        if (c.title === 'New chat' && body.text) c.title = body.text.split('\n')[0].slice(0, 60);
        if (!c.busy) runTurn(d, c, body.text ?? '');
        return m;
      }
      // The demo has no Claude app: the link is a made-up one, and nothing comes back.
      if (parts[2] === 'open-in-claude') {
        if (!c.session_id) throw new MockError('This chat has no session yet. Send a message first, then open it in the Claude app.', 409);
        c.claude_open = true;
        c.claude_url = `https://claude.ai/code/session_demo${c.id}`;
        return {chat: c, url: c.claude_url, already: false};
      }
      if (parts[2] === 'close-claude') {
        c.claude_open = false;
        c.claude_url = '';
        return {chat: c, imported: 0};
      }
      // Rewind and fork: a new chat with the messages up to the cut (the demo has no session).
      if (parts[2] === 'rewind' || parts[2] === 'fork') {
        const picked = d.messages.find(x => x.id === body.message_id && x.chat_id === c.id) ?? notFound();
        if (c.busy) throw new MockError(`Stop the running turn before you ${parts[2]}.`, 409);
        const mine = d.messages.filter(x => x.chat_id === c.id).sort((a, b) => a.id - b.id);
        const cut = picked.role === 'user' ? picked : mine.find(x => x.id > picked.id && x.role === 'user');
        const n: Chat = {...c, id: `c_${++d.ids.chat}`, title: parts[2] === 'fork' ? `${c.title} (fork)` : c.title, created_at: now, updated_at: now, archived: false};
        d.chats.push(n);
        for (const x of mine) if (!cut || x.id < cut.id) d.messages.push({...x, id: ++d.ids.message, chat_id: n.id});
        if (parts[2] === 'rewind') c.archived = true;
        recount(d);
        return {chat: n, draft: picked.role === 'user' ? picked.text : null};
      }
      if (parts[2] === 'stop') {
        c.busy = false;
        recount(d);
        return c;
      }
      if (method === 'PATCH') {
        Object.assign(c, body);
        recount(d);
        return c;
      }
      if (method === 'DELETE') {
        d.chats = d.chats.filter(x => x !== c);
        recount(d);
        return null;
      }
      const after = Number(q.get('after') ?? 0);
      if (!after) c.error_unseen = false; // opened: the failure has been seen
      const msgs = d.messages.filter(m => m.chat_id === c.id && m.id > after);
      const turn = d.messages.filter(m => m.chat_id === c.id && m.role === 'user').length;
      const steps = d.steps.filter(s => s.chat_id === c.id && (!after || (c.busy && s.turn === turn)));
      return {chat: c, messages: msgs, steps};
    }
    case 'agents': {
      if (method === 'DELETE') {
        d.agents = d.agents.filter(a => a.session_id !== parts[1]);
        return null;
      }
      const pid = q.get('project_id');
      const list = visibleAgents()
        .filter(a => !pid || a.project_id === pid)
        .map(withOpen)
        .sort((a, b) => {
          const na = a.status === 'needs_you' || a.cards.length > 0 ? 1 : 0;
          const nb = b.status === 'needs_you' || b.cards.length > 0 ? 1 : 0;
          return nb - na || b.seen_at - a.seen_at;
        });
      return {agents: list};
    }
    case 'drops': {
      if (parts.length === 1) {
        const status = q.get('status');
        return d.drops.filter(x => (!status || x.status === status) && (q.get('loose') !== '1' || x.project_id === null));
      }
      const x = d.drops.find(y => y.id === parts[1]) ?? notFound();
      if (parts[2] === 'deliver' || parts[2] === 'dismiss') {
        if (x.status !== 'waiting') throw new MockError(`This drop is ${x.status}`, 409);
        if (parts[2] === 'dismiss') return Object.assign(x, {status: 'dismissed'});
        if (x.kind !== 'text') throw new MockError('A file drop takes a file', 415);
        const value = String(body?.value ?? '').trim();
        if (!value) throw new MockError('value is empty', 422);
        return Object.assign(x, {status: 'delivered', delivered_at: now, size: value.length});
      }
      return x;
    }
    case 'cards': {
      const {a, c} = findCard(Number(parts[1]));
      if (parts[2] === 'secret') return {values: d.secrets[c.id] ?? {}};
      if (parts[2] === 'answer') {
        const qs2 = ((c.body as any).questions ?? []) as {id: string; optional?: boolean}[];
        const missing = qs2.find(x => !x.optional && (body.answers?.[x.id] == null || body.answers?.[x.id] === ''));
        if (missing) throw new MockError(`Answer "${missing.id}"`, 422);
        c.status = 'done';
        c.reply = body;
        settle(a);
        return c;
      }
      if (parts[2] === 'dismiss' || parts[2] === 'done') {
        c.status = parts[2] === 'done' ? 'done' : 'dismissed';
        delete d.secrets[c.id];
        settle(a);
        return c;
      }
      return c;
    }
  }
  return notFound();
}

/** A file drop's upload in the demo: progress in a few steps, then delivered. */
export async function mockDeliverFile(id: string, file: {name: string; size?: number | null}, onProgress?: (f: number) => void) {
  if (!db) db = seed();
  const x = db.drops.find(y => y.id === id);
  if (!x) throw new MockError('Not found', 404);
  if (x.status !== 'waiting') throw new MockError(`This drop is ${x.status}`, 409);
  for (const f of [0.25, 0.6, 1]) {
    await delay();
    onProgress?.(f);
  }
  return Object.assign(x, {status: 'delivered', delivered_at: Date.now() / 1000, size: file.size ?? 0});
}

/** For tests: the demo's data as it stands. */
export const mockDb = () => {
  if (!db) db = seed();
  return db;
};

let demoNotes: {index: number; ts: string; to: string; text: string; applies: {builds: number | null; judging: number | null; seen: boolean}}[] | null = null;

/** The demo's one competition: three entries two rounds in, one disqualified. */
function demoCompetition(now: number) {
  const iso = (ago: number) => new Date((now - ago) * 1000).toISOString();
  const entries = [
    {rank: 1, label: 'P1', model: 'opus', kind: 'claude', score: 8.6, dq: false, dq_reasons: [], delta: 0.7,
      axes: {Proportions: {score: 9, weight: 2.5, why: 'Limb lengths match the reference within a few percent.'},
        Pose: {score: 8, weight: 1.5, why: 'The squat reads well; the shoulders are a little stiff.'}},
      summary: 'The most faithful figure so far.', nudges: ['Loosen the shoulders at the bottom of the squat.'],
      branch: 'compete/stick-figure/p1', sha: 'a1b2c3d', evidence: ['rounds/2/P1/evidence/front.png', 'rounds/2/P1/evidence/side.png']},
    {rank: 2, label: 'P2', model: 'local', kind: 'gateway', score: 7.1, dq: false, dq_reasons: [], delta: -0.3,
      axes: {Proportions: {score: 7, weight: 2.5, why: 'The forearms run long.'}, Pose: {score: 7.5, weight: 1.5, why: 'Natural.'}},
      summary: 'Solid, with long arms.', nudges: ['Shorten the forearms.'], branch: 'compete/stick-figure/p2', sha: 'd4e5f6a',
      evidence: ['rounds/2/P2/evidence/front.png']},
    {rank: 3, label: 'P3', model: 'other', kind: 'gateway', score: 0, dq: true, dq_reasons: ['It does not render'], delta: -6,
      axes: {}, summary: 'A blank page.', nudges: [], branch: 'compete/stick-figure/p3', sha: 'b7c8d9e', evidence: []},
  ];
  return {
    slug: 'stick-figure', title: 'Most accurate stick figure', goal: 'Draw a stick figure whose proportions match the reference',
    status: 'running' as const, round: 3, max_rounds: 3, rounds: [1, 2, 3], runner: {alive: true, pid: 1, stopping: false},
    live: [
      {label: 'P1', model: 'opus', kind: 'claude', round: 3, state: 'building' as const, since: iso(1500), sha: null, score: null, dq: false, active_at: now - 20, selfchecks: 2},
      {label: 'P2', model: 'local', kind: 'gateway', round: 3, state: 'submitted' as const, since: iso(300), sha: 'e1f2a3b', score: null, dq: false, active_at: now - 320, selfchecks: 1},
      {label: 'P3', model: 'other', kind: 'gateway', round: 3, state: 'building' as const, since: iso(1500), sha: null, score: null, dq: false, active_at: now - 900, selfchecks: 0},
    ], target: 9, winner: null, entries: 3,
    top: {label: 'P1', model: 'opus', score: 8.6, dq: false}, updated: iso(600),
    spec: {}, brief: '# The brief\n\nDraw a stick figure whose proportions match the reference photo.',
    rubric: '# Rubric\n\n**Disqualified if** it does not render.\n\n- Proportions (2.5)\n- Pose (1.5)',
    leaderboard: {round: 2, updated: iso(600), target: 9, entries,
      history: [{round: 1, label: 'P1', score: 7.9}, {round: 1, label: 'P2', score: 7.4}, {round: 1, label: 'P3', score: 6},
        {round: 2, label: 'P1', score: 8.6}, {round: 2, label: 'P2', score: 7.1}, {round: 2, label: 'P3', score: 0, dq: true}]},
    events: [
      ...['P1', 'P2', 'P3'].map(w => ({ts: iso(7200), round: 1, kind: 'start', who: w, text: 'building'})),
      {ts: iso(5400), round: 1, kind: 'submitted', who: 'P1', text: '1a2b3c4'},
      {ts: iso(5300), round: 1, kind: 'harness', who: 'P1', text: 'exit 0'},
      {ts: iso(5200), round: 1, kind: 'submitted', who: 'P3', text: '5d6e7f8 (no new commits)'},
      {ts: iso(5100), round: 1, kind: 'judging', who: 'Judge', text: 'scoring entries'},
      {ts: iso(4000), round: 1, kind: 'scored', who: 'P1', text: '7.90'},
      ...['P1', 'P2', 'P3'].map(w => ({ts: iso(3600), round: 2, kind: 'start', who: w, text: 'building'})),
      {ts: iso(1300), round: 2, kind: 'harness', who: 'P3', text: 'exit 1'},
      {ts: iso(600), round: 2, kind: 'scored', who: 'P1', text: '8.60'},
      {ts: iso(600), round: 2, kind: 'scored', who: 'P3', text: '0.00 DQ'},
      ...['P1', 'P2', 'P3'].map(w => ({ts: iso(1500), round: 3, kind: 'start', who: w, text: 'building'})),
      {ts: iso(300), round: 3, kind: 'submitted', who: 'P2', text: 'e1f2a3b'},
    ],
  };
}

/** One competitor's round in the demo: a short log, self-checks, and the verdict once judged. */
function demoCompetitor(c: ReturnType<typeof demoCompetition>, round: number, label: string, now: number) {
  const live = c.live.find(x => x.label === label);
  const entry = c.leaderboard.entries.find(e => e.label === label);
  if (!live || !entry || round < 1 || round > c.round) return null;
  const iso = (ago: number) => new Date((now - ago) * 1000).toISOString();
  const current = round === c.round;
  const {rank: _r, delta: _d, ...verdict} = entry;
  const steps = [
    {ts: iso(20), kind: 'tool', tool: 'Bash', text: 'python3 tools/shoot.py . rounds/3/P1/selfcheck'},
    {ts: iso(80), kind: 'result', tool: 'Edit', text: 'The file viewer/figure.js has been updated successfully.'},
    {ts: iso(81), kind: 'tool', tool: 'Edit', text: 'viewer/figure.js'},
    {ts: iso(140), kind: 'text', text: 'The shoulders are still stiff at the bottom of the squat; loosening the clavicle joint next.'},
    {ts: iso(200), kind: 'result', tool: 'Read', text: '(an image)'},
    {ts: iso(201), kind: 'tool', tool: 'Read', text: 'rounds/3/P1/selfcheck/front.png'},
  ];
  return {
    round, label, model: live.model, kind: live.kind, current, status: c.status,
    ...(current ? {state: live.state, since: live.since, sha: live.sha, score: live.score, dq: live.dq} : {state: 'scored', since: iso(4000), sha: entry.sha, score: entry.score, dq: entry.dq}),
    activity: {exists: true, finished: !current, turns: current ? 14 : 31, tool_calls: current ? 22 : 48, partial: false,
      last_step_at: iso(current ? 20 : 4200), updated_at: current ? live.active_at : now - 4200, size: 1, steps: current ? steps : steps.slice(1)},
    selfcheck: current ? [`rounds/3/${label}/selfcheck/front.png`, `rounds/3/${label}/selfcheck/side.png`] : [],
    evidence: current ? [] : entry.evidence,
    verdict: current ? null : verdict,
    submission: '',
    notes: `# ${label}'s lab notebook\n\n## Round 2\n- Tried a smaller grid: 212 ms, no better.\n- Next: cache the layout pass.\n`,
  };
}

let demoPosts: ReturnType<typeof demoBoard> | null = null;

/** The demo's findings board: a finding someone used, a rewritten dead end, a removed post,
 * a judge's open problem and one awaiting review. */
function demoBoard(now: number) {
  const iso = (ago: number) => new Date((now - ago) * 1000).toISOString();
  const base = {note: '', original: null as string | null, liked: false, likes: 0, used: 0, confirmed: 0, uses: [] as any[], judge: false};
  return [
    {...base, id: 'e5e5e5', ts: iso(500), round: 3, author: 'P1', author_model: 'opus', kind: 'finding' as const,
      text: 'Bone lengths drift a few percent in the source clips; clamp them per frame.', status: 'pending' as const},
    {...base, id: 'd4d4d4', ts: iso(3000), round: 2, author: 'judge Arbiter', author_model: '', judge: true, kind: 'open_problem' as const,
      text: "Nobody handles the plank's hips: they sag in every entry.", status: 'visible' as const},
    {...base, id: 'c3c3c3', ts: iso(5000), round: 1, author: 'P3', author_model: 'other', kind: 'finding' as const,
      text: "Copy P1's figure file.", status: 'removed' as const, note: 'About another entry, not the problem.'},
    {...base, id: 'b2b2b2', ts: iso(5200), round: 1, author: 'P2', author_model: 'local', kind: 'dead_end' as const,
      text: 'Smoothing the joints with a moving average makes the pose lag.', status: 'rewritten' as const,
      note: 'Named its own approach; kept the finding.', original: 'My moving average in figure.js lags the pose by 3 frames.'},
    {...base, id: 'a1a1a1', ts: iso(5400), round: 1, author: 'P1', author_model: 'opus', kind: 'finding' as const,
      text: "The data's z axis is right-handed: the old viewer mirrored the body.", status: 'visible' as const,
      liked: true, likes: 1, used: 2, confirmed: 1,
      uses: [
        {by: 'P2', how: 'Dropped the z flip; the muscles now face the right way.', round: 2, ts: iso(3500), claimed: true, confirmed: true, confirmed_by: 'confirmed by Judge'},
        {by: 'P3', how: 'Tried it on the deadlift.', round: 2, ts: iso(3400), claimed: true, confirmed: false, confirmed_by: ''},
      ]},
  ];
}
