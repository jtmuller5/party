import type {AgentNote, AgentSkill, Learned, PartyGroup, PartyNote, RosterAgent, SkillVersion} from './roster';
import type {ModelChange, Party, PartyAgent, PartyComment, PartyDetail, PartyQuestion, PartyThread, PartyUpdate} from './parties';

/** The demo's parties: one in the middle of its work, with a question for you and a flag. */
type Demo = {party: Party; agents: PartyAgent[]; threads: PartyThread[]; updates: PartyUpdate[]; comments: Record<number, PartyComment[]>};

const models = {coordinator: '', engineer: '', researcher: '', verifier: '', checker: ''};

function demo(now: number): Demo {
  const agent = (id: string, role: PartyAgent['role'], title: string, over: Partial<PartyAgent>): PartyAgent => ({
    id, role, name: `${role[0].toUpperCase()}${role.slice(1)} 1`, title, task: title, status: 'working', chat_id: null, checker_chat: null,
    thread_id: null, branch: null, check_state: '', check_note: '', created_at: now - 3000, updated_at: now - 300, merged: false, busy: true, ...over,
  });
  const comment = (id: number, author: string, role: PartyComment['role'], kind: PartyComment['kind'], body: string, ago: number): PartyComment => ({
    id, author, role, kind, body, created_at: now - ago,
  });
  const thread = (id: number, author: string, role: PartyThread['role'], kind: PartyThread['kind'], title: string, body: string, ago: number, over: Partial<PartyThread> = {}): PartyThread => ({
    id, author, role, kind, title, body, to: '', created_at: now - ago, updated_at: now - ago, comments: 0, open: false, ...over,
  });
  return {
    party: {
      id: 'pt_demo', project_id: 'p_party', project_name: 'Party', title: 'Make the app start faster',
      goal: 'Find out why the app takes four seconds to start, and fix what is worth fixing.', status: 'running', note: '', summary: '',
      models, max_agents: 4, headline: 'We know why the start is slow, and the fix is being checked', notify: 'steps', coordinator_chat: 'c_coord', coordinator_busy: false, turns: 6, created_at: now - 3600, updated_at: now - 120,
      ended_at: null, agents: 4, agents_working: 2, flags: 1, threads: 5, questions: 1,
    },
    agents: [
      agent('m1', 'researcher', 'Where the start time goes', {status: 'done', busy: false, check_state: 'ok', check_note: 'The trace backs up the numbers.', thread_id: 2, chat_id: 'c_res1', runs_on: 'local:qwen'}),
      agent('m2', 'engineer', 'Load the icons after the first screen', {doing: 'Timing ten cold starts with the old build first.', check_state: 'flag', check_note: 'It says the start is twice as fast, but nothing was measured.', branch: 'party/pt-demo-engineer1', thread_id: 3, chat_id: 'c_eng1', runs_on: 'codex:sol'}),
      agent('m3', 'verifier', 'Measure ten cold starts', {status: 'queued', busy: false, thread_id: 5}),
      agent('m4', 'verifier', '', {name: 'Max', task: '', status: 'idle', busy: false, roster_id: 'pa_max', look: null, level: 4}),
    ],
    threads: [
      thread(5, 'Coordinator', 'coordinator', 'task', 'Measure ten cold starts', 'Before and after the change, on the same phone.', 1400, {agent: 'Verifier 1', agent_status: 'queued'}),
      thread(4, 'Coordinator', 'coordinator', 'question', 'May the splash screen change?', 'Keeping it for half a second longer hides the grid being laid out. Is that all right?', 120, {to: 'user', open: true}),
      thread(3, 'Coordinator', 'coordinator', 'task', 'Load the icons after the first screen', 'Move the icon loading behind the first frame. Keep the letter tiles until then.', 1500, {agent: 'Engineer 1', agent_status: 'working', check_state: 'flag'}),
      thread(2, 'Coordinator', 'coordinator', 'task', 'Where the start time goes', 'Trace a cold start and say what takes longest.', 3000, {agent: 'Researcher 1', agent_status: 'done', check_state: 'ok', by: 'Researcher 1', by_role: 'researcher', overview: 'I timed a cold start: loading the 40 icons takes 2.1 of the 4 seconds. Nothing else comes close.'}),
      thread(1, 'Coordinator', 'coordinator', 'progress', 'Plan', 'First measure, then fix the largest cause, then measure again.', 3300),
    ],
    updates: [
      {id: 3, headline: 'We know why the start is slow, and the fix is being checked', body: 'Loading the icons takes half of the four seconds. They now load after the first screen.\n\n**Next:** ten timed starts before and after, to see whether it helps as much as it should.', finished: false, created_at: now - 480},
      {id: 2, headline: 'The cause is found: the icons', body: 'They take 2.1 of the 4 seconds.', finished: true, created_at: now - 1900},
      {id: 1, headline: 'First I measure, then I fix the largest cause', body: '', finished: false, created_at: now - 3300},
    ],
    comments: {
      2: [
        comment(21, 'Researcher 1', 'researcher', 'result', 'Loading 40 icons takes **2.1 s** of the 4 s. Reading the settings takes 0.3 s.', 2000),
        comment(22, "Researcher 1's checker", 'checker', 'check', 'The trace backs up the numbers.', 1900),
      ],
      3: [
        comment(31, 'Engineer 1', 'engineer', 'result', 'The icons load after the first frame now. The start is twice as fast.', 500),
        comment(32, "Engineer 1's checker", 'checker', 'flag', 'It says the start is twice as fast, but nothing was measured.', 400),
        comment(33, 'Engineer 1', 'engineer', 'comment', 'Right. I am timing it before and after now.', 300),
      ],
    },
  };
}

let demos: Demo[] | null = null;
let roster: RosterAgent[] | null = null;
let groups: PartyGroup[] | null = null;
let notes: PartyNote[] | null = null;
let learnt: Record<string, Learned> | null = null;
const earlier: Record<string, SkillVersion[]> = {};
export const resetParties = () => {
  demos = null;
  roster = null;
  groups = null;
  notes = null;
  learnt = null;
  checks.clear();
};

const mine = (id: string, name: string, role: RosterAgent['role'], prompt: string, level: number, now: number): RosterAgent => ({
  id, name, role, prompt, model: '', look: null, tags: [], pins: [], skills: 0, proposes: false, tasks: level * 2, parties: level, working: false, level,
  xp: 4 * (level - 1) ** 2 + 3, xp_level: 4 * (level - 1) ** 2, xp_next: 4 * level ** 2, created_at: now, updated_at: now,
});

const checks = new Set<number>();
const OPTIONS: Record<number, string[]> = {4: ['Keep the spinner', 'Show grey boxes']};
const asked = (d: Demo): PartyQuestion[] =>
  d.threads
    .filter(th => th.open && th.to === 'user' && (d.party.status === 'running' || d.party.status === 'stalled'))
    .map(th => ({
      id: th.id, party_id: d.party.id, party_title: d.party.title, project_id: d.party.project_id, project_name: d.party.project_name,
      author: th.author, role: th.role, title: th.title, body: th.body, options: OPTIONS[th.id] ?? [], blocking: false, created_at: th.created_at, checking: checks.has(th.id),
    }));

/** Answers /party-questions for the demo. */
export const mockQuestions = (now: number): PartyQuestion[] => (demos ??= [demo(now)]).flatMap(asked);

/** Answers /party-memories… for the demo. */
export function mockNotes(method: string, parts: string[], query: string, body: any, now: number): unknown {
  const note = (id: number, about: string[], text: string, over: Partial<PartyNote> = {}): PartyNote => ({
    id, about, text, party_id: 'pt_demo', party_title: 'Make the app start faster', project_name: 'Party', created_at: now - 7200, updated_at: now - 7200, ...over});
  const all = (notes ??= [
    note(1, ['pa_ada', 'pa_max'], 'Start Max only when Ada has posted her numbers, or he measures the wrong build.'),
    note(2, ['pa_ada'], 'Give Ada the exact files to read. Without them she reads the whole project first.'),
    note(3, [], 'Small tasks with one file each finish sooner and get fewer flags.', {party_id: '', party_title: '', project_name: ''}),
  ]);
  if (parts.length === 1) {
    const agent = /agent=([^&]+)/.exec(query)?.[1];
    if (method === 'GET') return all.filter(x => !agent || x.about.includes(agent));
    all.unshift(note(10 + all.length, body.about, body.text, {party_id: '', party_title: '', project_name: ''}));
    return all[0];
  }
  const n = all.find(x => x.id === Number(parts[1]));
  if (!n) return undefined;
  if (method === 'DELETE') {
    all.splice(all.indexOf(n), 1);
    return {};
  }
  return Object.assign(n, body);
}

/** Answers /party-groups… for the demo. */
export function mockGroups(method: string, parts: string[], body: any, now: number): unknown {
  const all = (groups ??= [{id: 'pg_app', name: 'App crew', agents: ['pa_max', 'pa_ada'], created_at: now, updated_at: now}]);
  if (parts.length === 1) {
    if (method === 'GET') return [...all];
    const made = {id: `pg_${all.length}`, created_at: now, updated_at: now, ...body};
    all.push(made);
    return made;
  }
  const g = all.find(x => x.id === parts[1]);
  if (!g) return undefined;
  if (method === 'DELETE') {
    all.splice(all.indexOf(g), 1);
    return {};
  }
  return Object.assign(g, body);
}

/** Answers /roster… for the demo. */
export function mockRoster(method: string, parts: string[], body: any, now: number): unknown {
  const all = (roster ??= [
    {...mine('pa_max', 'Max', 'verifier', 'You try every screen on a small phone and report the steps.', 4, now), tags: ['React Native', 'accessibility'], skills: 1, proposes: true,
      last: {party_id: 'pt_demo', party_title: 'Make the app start faster', title: 'Tap through the first screen', status: 'done', chat_id: 'c_res1', updated_at: now - 7200}, now: []},
    {...mine('pa_ada', 'Ada', 'researcher', 'You quote your sources and say how sure you are.', 2, now), look: {body: {shape: 'cone', color: '#8a5bb8'}, arms: {shape: 'ball', color: '#e3bf45'}, head: {shape: 'ball', color: '#f0ead8'}, face: 'happy'}},
  ]);
  if (parts[1] === 'voice-sample') return {text: `Arr, the start screen be ready. (${body.voice})`};
  if (parts[1] === 'draft') return {name: 'Rae', role: 'engineer', prompt: `You work the way you were described: ${body.text}`, tags: ['React Native']};
  if (parts.length === 1) {
    if (method === 'GET') return [...all];
    const made = {...mine(`pa_${all.length}`, body.name, body.role, body.prompt, 1, now), model: body.model, look: body.look, tags: body.tags ?? [], pins: body.pins ?? [], voice: body.voice ?? '', xp: 0, tasks: 0, parties: 0};
    all.push(made);
    return made;
  }
  const a = all.find(x => x.id === parts[1]);
  if (!a) return undefined;
  if (parts[2] === 'duplicate') {
    const its = mockLearned('GET', ['roster', a.id, 'learned'], null, now, a) as Learned;
    const made = {...mine(`pa_${all.length}`, `${a.name} 2`, a.role, a.prompt, 1, now), model: a.model, look: body.look, tags: a.tags, xp: 0, tasks: 0, parties: 0};
    all.push(made);
    const skills = its.skills.filter(s => !s.dropped).map(s => ({...s, id: `${s.id}_${made.id}`, version: 1}));
    learnt![made.id] = {skills, notes: its.notes.map(n => ({...n, id: n.id + 1000 * all.length})), prompt: null, retros: []};
    return Object.assign(made, {skills: skills.length});
  }
  if (parts[2]) return mockLearned(method, parts, body, now, a);
  if (method === 'DELETE') {
    all.splice(all.indexOf(a), 1);
    return {};
  }
  return Object.assign(a, body);
}

/** Answers what an agent has learnt, for the demo: /roster/{id}/… with [a], /roster-skills… and /roster-notes…. */
export function mockLearned(method: string, parts: string[], body: any, now: number, a?: RosterAgent): unknown {
  const skill = (over: Partial<AgentSkill>): AgentSkill => ({
    id: `sk_${Math.random()}`, name: '', description: '', body: '', version: 1, updated_at: now, dropped: false, by: 'user', why: '', project_name: '', ...over});
  const note = (over: Partial<AgentNote>): AgentNote => ({id: Math.floor(Math.random() * 1e9), text: '', model: '', updated_at: now, by: 'user', project_name: '', ...over});
  const all = (learnt ??= {
    pa_max: {
      skills: [
        skill({id: 'sk_phone', name: 'small-phone-pass', description: 'When a screen changed: how to try it on a narrow phone with large text.', body: '1. Set 340 px and 1.3x text.\n2. Open every sheet.\n3. Report the steps to see each fault.',
          version: 2, by: 'agent', why: 'A clipped button got past the first pass.', project_name: 'Party', updated_at: now - 7200}),
        skill({id: 'sk_old', name: 'retry-flaky-tests', description: 'When a test fails now and then.', body: 'Run it again.', dropped: true, by: 'agent', project_name: 'Party', updated_at: now - 90000}),
      ],
      notes: [
        note({id: 1, text: 'Say which build you tested before you list what you found.', by: 'agent', project_name: 'Party', updated_at: now - 7200}),
        note({id: 2, text: 'Read a long log from its end, or it fills your memory.', model: 'Haiku', by: 'agent', project_name: 'Party', updated_at: now - 7200}),
      ],
      prompt: {text: 'You try every screen on a small phone and report the steps. You name the build you tested.', why: 'Twice the engineer could not tell which build a fault was in.'},
      retros: [{id: 1, project_name: 'Party', said: 'I check sheets as well as screens from now on.', changes: [{text: 'Improved skill: small-phone-pass', why: 'A clipped button got past the first pass.'}], created_at: now - 7200}],
    },
  });
  const count = (id: string) => {
    const x = roster?.find(r => r.id === id);
    if (x) Object.assign(x, {skills: all[id].skills.filter(s => !s.dropped).length, proposes: !!all[id].prompt});
  };
  if (a) {
    const its = (all[a.id] ??= {skills: [], notes: [], prompt: null, retros: []});
    if (parts[2] === 'learned') return {...its, skills: [...its.skills], notes: [...its.notes]};
    if (parts[2] === 'prompt') {
      if (body.accept) a.prompt = its.prompt!.text;
      its.prompt = null;
      count(a.id);
      return a;
    }
    const made = parts[2] === 'skills' ? skill(body) : note(body);
    (parts[2] === 'skills' ? its.skills : its.notes).push(made as any);
    count(a.id);
    return made;
  }
  for (const [id, its] of Object.entries(all)) {
    const n = parts[0] === 'roster-notes' && its.notes.find(x => x.id === Number(parts[1]));
    if (n) {
      if (method !== 'DELETE') return Object.assign(n, body, {updated_at: now});
      its.notes.splice(its.notes.indexOf(n), 1);
      return {};
    }
    const s = its.skills.find(x => x.id === parts[1]);
    if (!s) continue;
    const old = (earlier[s.id] ??= s.version > 1 ? [{version: 1, name: s.name, description: s.description, body: 'Try the screen on a narrow phone.', by: 'user', why: '', project_name: '', created_at: now - 90000}] : []);
    const current = (): SkillVersion => ({version: s.version, name: s.name, description: s.description, body: s.body, by: s.by, why: s.why, project_name: s.project_name, created_at: s.updated_at});
    if (parts[2] === 'versions') return [current(), ...old];
    if (method === 'DELETE') s.dropped = true;
    else if (parts[2] === 'restore' && !body.version) s.dropped = false;
    else {
      const from = parts[2] === 'restore' ? old.find(v => v.version === body.version)! : body;
      old.unshift(current());
      Object.assign(s, {name: from.name ?? s.name, description: from.description ?? s.description, body: from.body ?? s.body, version: s.version + 1, by: 'user', why: '', project_name: '', dropped: false, updated_at: now});
    }
    count(id);
    return s;
  }
  return undefined;
}

/** Answers /parties… for the demo; undefined when there is no such thing. */
export function mockParties(method: string, parts: string[], query: string, body: any, now: number, projectName: (id: string) => string): unknown {
  const all = (demos ??= [demo(now)]);
  if (parts.length === 1) {
    if (method === 'POST') {
      const made = demo(now);
      made.party = {...made.party, id: `pt_${all.length}`, title: String(body.goal).slice(0, 80), goal: body.goal, project_id: body.project_id || 'p_party',
        project_name: projectName(body.project_id || 'p_party'), models: {...models, ...body.models}, max_agents: body.max_agents ?? 4, pools: body.pools ?? {}, coordinator_busy: true, headline: '',
        agents: 0, agents_working: 0, flags: 0, threads: 0, questions: 0, created_at: now, updated_at: now};
      const crew = (roster ?? []).filter(a => body.crew?.includes(a.id));
      made.party.agents = crew.length;
      Object.assign(made, {updates: [], agents: crew.map(a => ({...made.agents[3], id: `m_${a.id}`, name: a.name, role: a.role, roster_id: a.id, look: a.look, level: a.level})), threads: [], comments: {}});
      all.unshift(made);
      return made.party;
    }
    const project = /project_id=([^&]+)/.exec(query)?.[1];
    return all.map(d => d.party).filter(p => !project || p.project_id === decodeURIComponent(project));
  }
  if (parts[1] === 'defaults') return {models, max_agents: 6, crew: ['pa_max']};
  const d = all.find(x => x.party.id === parts[1]);
  if (!d) return undefined;
  const row = (th: PartyThread): PartyThread => {
    const cs = d.comments[th.id] ?? [];
    const last = cs[cs.length - 1];
    return {...th, comments: cs.length, updated_at: last?.created_at ?? th.updated_at, last: last ? {author: last.author, role: last.role, kind: last.kind, text: last.body} : null};
  };
  const whole = (id: number) => {
    const th = d.threads.find(x => x.id === id);
    return th && {thread: row(th), comments: [...(d.comments[id] ?? [])]};
  };
  if (parts[2] === 'threads') {
    if (method === 'GET') return whole(Number(parts[3]));
    if (parts[4] === 'check') {
      checks.add(Number(parts[3]));
      return asked(d).find(q => q.id === Number(parts[3]));
    }
    if (parts[4] === 'comments') {
      const th = d.threads.find(x => x.id === Number(parts[3]));
      if (!th) return undefined;
      (d.comments[th.id] ??= []).push({id: 1000 + Math.floor(Math.random() * 1e6), author: 'You', role: 'user', kind: 'comment', body: body.body, created_at: now});
      if (th.open) {
        th.open = false;
        d.party.questions = 0;
      }
      return whole(th.id);
    }
    const id = Math.max(0, ...d.threads.map(x => x.id)) + 1;
    d.threads.unshift({id, author: 'You', role: 'user', kind: 'discussion', title: body.title || body.body.slice(0, 80), body: body.body, to: '', created_at: now, updated_at: now, comments: 0, open: false});
    d.party.threads++;
    return whole(id);
  }
  if (parts[2] === 'crew') {
    const a = roster?.find(x => x.id === body.agent);
    if (!a) return undefined;
    d.agents.push({...d.agents[0], id: `m_${a.id}`, name: a.name, role: a.role, title: '', task: '', status: 'idle', check_state: '', check_note: '', thread_id: null, roster_id: a.id, look: a.look, level: a.level});
    d.party.agents++;
    return d.party;
  }
  if (parts[2] === 'agents') {
    const a = d.agents.find(x => x.id === parts[3]);
    if (!a) return undefined;
    if (parts[4] === 'draft') return {name: 'Rae', role: a.role, prompt: 'You measure first, then you fix the largest cause.', tags: ['speed']};
    if (parts[4] === 'keep') {
      const kept = mockRoster('POST', ['roster'], body, now) as RosterAgent;
      const th = d.threads.find(x => x.id === a.thread_id);
      if (th) th.agent = kept.name;
      Object.assign(a, {name: kept.name, roster_id: kept.id, look: kept.look, level: kept.level});
      return kept;
    }
    Object.assign(a, {status: 'stopped', busy: false});
    d.party.agents_working = d.agents.filter(x => x.busy).length;
    return a;
  }
  if (method === 'DELETE') {
    all.splice(all.indexOf(d), 1);
    return {kept: []};
  }
  if (parts[2] === 'models') {
    const c = (id: number, who: string, role: ModelChange['role'], reason: ModelChange['reason'], from_name: string, to_name: string, turns: number, ago: number, why = ''): ModelChange => ({
      id, who, role, reason, from_name, to_name, from_model: from_name, to_model: to_name, own_model: why ? from_name : to_name, why, turns, created_at: now - ago});
    return [
      c(4, 'Coordinator', 'coordinator', 'back', 'Sonnet', 'Mistral 5 Nano', 2, 600),
      c(3, 'Coordinator', 'coordinator', 'off', 'Mistral 5 Nano', 'Sonnet', 1, 1500, 'Not being served'),
      c(2, "Researcher 1's checker", 'checker', 'start', '', 'Haiku', 1, 2000),
      c(1, 'Coordinator', 'coordinator', 'start', '', 'Mistral 5 Nano', 3, 3500),
    ];
  }
  if (parts[2] === 'stop') return Object.assign(d.party, {status: 'stopped'});
  if (parts[2] === 'crash') {
    d.agents.forEach(a => Object.assign(a, {status: a.status === 'idle' ? 'idle' : 'stopped', busy: false}));
    d.updates.unshift({id: Math.max(0, ...d.updates.map(u => u.id)) + 1, kind: 'crash', headline: 'You crashed the party, and critics are going over the work', body: `Everybody has stopped. 3 critics who had no part in it are looking at what was done.${body.text ? `\n\nYou said: ${body.text}` : ''}`, finished: false, created_at: now});
    return Object.assign(d.party, {status: 'running', crashing: true, critics: {of: 3, done: 1}, coordinator_busy: false, agents_working: 0});
  }
  if (parts[2] === 'fire') {
    d.updates.unshift({kind: 'fire', id: Math.max(0, ...d.updates.map(u => u.id)) + 1, headline: 'You fired the coordinator, and a new one is taking over', body: 'The new one is reading up on what was done.', finished: false, created_at: now});
    return Object.assign(d.party, {status: d.party.status === 'stalled' ? 'running' : d.party.status, coordinator_busy: true, models: {...d.party.models, coordinator: body.model ?? d.party.models.coordinator}});
  }
  if (parts[2] === 'extend') return Object.assign(d.party, {status: 'running', coordinator_busy: true, goal: `${d.party.goal}\n\nAdded later:\n${body.text}`});
  if (parts[2] === 'resume') return Object.assign(d.party, {status: 'running'});
  if (method === 'PATCH') {
    const {models: m, pools, ...rest} = body ?? {};
    return Object.assign(d.party, rest, m ? {models: {...d.party.models, ...m}} : {}, pools ? {pools: {...d.party.pools, ...pools}} : {});
  }
  return {party: d.party, agents: d.agents, threads: d.threads.map(row), updates: d.updates, questions: asked(d)} satisfies PartyDetail;
}
