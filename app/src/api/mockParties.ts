import type {Party, PartyAgent, PartyComment, PartyDetail, PartyThread} from './parties';

/** The demo's parties: one in the middle of its work, with a question for you and a flag. */
type Demo = {party: Party; agents: PartyAgent[]; threads: PartyThread[]; comments: Record<number, PartyComment[]>};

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
      models, max_agents: 4, coordinator_chat: 'c_none', coordinator_busy: false, turns: 6, created_at: now - 3600, updated_at: now - 120,
      ended_at: null, agents: 3, agents_working: 2, flags: 1, threads: 4, questions: 1,
    },
    agents: [
      agent('m1', 'researcher', 'Where the start time goes', {status: 'done', busy: false, check_state: 'ok', check_note: 'The trace backs up the numbers.', thread_id: 2}),
      agent('m2', 'engineer', 'Load the icons after the first screen', {check_state: 'flag', check_note: 'It says the start is twice as fast, but nothing was measured.', branch: 'party/pt-demo-engineer1', thread_id: 3}),
      agent('m3', 'verifier', 'Measure ten cold starts', {status: 'queued', busy: false}),
    ],
    threads: [
      thread(4, 'Coordinator', 'coordinator', 'question', 'May the splash screen change?', 'Keeping it for half a second longer hides the grid being laid out. Is that all right?', 120, {to: 'user', open: true}),
      thread(3, 'Coordinator', 'coordinator', 'task', 'Load the icons after the first screen', 'Move the icon loading behind the first frame. Keep the letter tiles until then.', 1500, {agent: 'Engineer 1', agent_status: 'working', check_state: 'flag'}),
      thread(2, 'Coordinator', 'coordinator', 'task', 'Where the start time goes', 'Trace a cold start and say what takes longest.', 3000, {agent: 'Researcher 1', agent_status: 'done', check_state: 'ok'}),
      thread(1, 'Coordinator', 'coordinator', 'progress', 'Plan', 'First measure, then fix the largest cause, then measure again.', 3300),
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
export const resetParties = () => {
  demos = null;
};

/** Answers /parties… for the demo; undefined when there is no such thing. */
export function mockParties(method: string, parts: string[], query: string, body: any, now: number, projectName: (id: string) => string): unknown {
  const all = (demos ??= [demo(now)]);
  if (parts.length === 1) {
    if (method === 'POST') {
      const made = demo(now);
      made.party = {...made.party, id: `pt_${all.length}`, title: String(body.goal).slice(0, 80), goal: body.goal, project_id: body.project_id || 'p_party',
        project_name: projectName(body.project_id || 'p_party'), models: {...models, ...body.models}, max_agents: body.max_agents ?? 4, coordinator_busy: true,
        agents: 0, agents_working: 0, flags: 0, threads: 0, questions: 0, created_at: now, updated_at: now};
      Object.assign(made, {agents: [], threads: [], comments: {}});
      all.unshift(made);
      return made.party;
    }
    const project = /project_id=([^&]+)/.exec(query)?.[1];
    return all.map(d => d.party).filter(p => !project || p.project_id === decodeURIComponent(project));
  }
  if (parts[1] === 'defaults') return {models, max_agents: 4};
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
  if (parts[2] === 'agents') {
    const a = d.agents.find(x => x.id === parts[3]);
    if (!a) return undefined;
    Object.assign(a, {status: 'stopped', busy: false});
    d.party.agents_working = d.agents.filter(x => x.busy).length;
    return a;
  }
  if (method === 'DELETE') {
    all.splice(all.indexOf(d), 1);
    return {kept: []};
  }
  if (parts[2] === 'stop') return Object.assign(d.party, {status: 'stopped'});
  if (parts[2] === 'resume') return Object.assign(d.party, {status: 'running'});
  if (method === 'PATCH') {
    const {models: m, ...rest} = body ?? {};
    return Object.assign(d.party, rest, m ? {models: {...d.party.models, ...m}} : {});
  }
  return {party: d.party, agents: d.agents, threads: d.threads.map(row)} satisfies PartyDetail;
}
