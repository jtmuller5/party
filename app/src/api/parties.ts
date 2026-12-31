/**
 * PARTIES (docs/api.md, "Parties"): a goal given to a coordinator, who starts engineers,
 * researchers and verifiers, each with a checker, all talking in one forum: the
 * app shows its threads as a feed of posts. A thread
 * has comments one layer deep.
 */
import type {Look} from '../parties/look';
import {call} from './client';

export type PartyStatus = 'running' | 'stalled' | 'done' | 'stopped';
export type AgentRole = 'engineer' | 'researcher' | 'verifier';
export type AuthorRole = AgentRole | 'coordinator' | 'checker' | 'user' | 'party';
export type CheckState = '' | 'ok' | 'flag' | 'unclear';
export type ModelKey = 'coordinator' | AgentRole | 'checker';
export type PartyModels = Record<ModelKey, string>;
/** Several models for a kind of agent; what is left out has the one in `models`. */
export type PartyPools = Partial<Record<AgentRole, string[]>>;

/** Each pool of agents that has a model of its own, in the order they are shown. */
export const MODEL_KEYS: {key: ModelKey; label: string}[] = [
  {key: 'coordinator', label: 'Coordinator'},
  {key: 'engineer', label: 'Engineers'},
  {key: 'researcher', label: 'Researchers'},
  {key: 'verifier', label: 'Verifiers'},
  {key: 'checker', label: 'Checkers'},
];

export const MAX_AGENTS = [1, 2, 3, 4, 6, 8, 12];

export type Party = {
  id: string;
  project_id: string;
  project_name: string;
  title: string;
  goal: string;
  status: PartyStatus;
  /** Why it is stalled, or what a stop said. */
  note: string;
  /** The coordinator's closing report. */
  summary: string;
  models: PartyModels;
  max_agents: number;
  coordinator_chat: string;
  coordinator_busy: boolean;
  turns: number;
  created_at: number;
  updated_at: number;
  ended_at: number | null;
  agents: number;
  agents_working: number;
  flags: number;
  threads: number;
  /** The coordinator's last update, in a sentence. */
  headline?: string;
  ask?: AskMode;
  /** The models allowed for each kind of agent, for the coordinator to choose from. */
  pools?: PartyPools;
  /** You crashed it: everybody has stopped, and critics are going over the work. */
  crashing?: boolean;
  /** Meanwhile, how far they are. */
  critics?: {of: number; done: number} | null;
  /** While the coordinator's model is off: what it runs on instead. */
  model_note?: string;
  /** What the coordinator's turns really run on; empty is what chats use. */
  coordinator_runs_on?: string;
  /** When the phone is told of progress: of finished steps too, or only of the end. */
  notify?: 'steps' | 'end';
  /** Questions for the user nobody has answered. */
  questions: number;
};

export type PartyAgent = {
  id: string;
  role: AgentRole;
  name: string;
  title: string;
  task: string;
  /** Idle: one of yours, with no task yet. */
  status: 'idle' | 'queued' | 'starting' | 'working' | 'checking' | 'waiting' | 'done' | 'failed' | 'stuck' | 'stopped';
  chat_id: string | null;
  checker_chat: string | null;
  thread_id: number | null;
  branch: string | null;
  check_state: CheckState;
  check_note: string;
  created_at: number;
  updated_at: number;
  merged: boolean;
  busy: boolean;
  /** Set for one of your own agents (api/roster.ts); empty and 0 for the coordinator's. */
  roster_id?: string;
  look?: Look | null;
  level?: number;
  /** While its own model is off: what it runs on instead. */
  model_note?: string;
  /** The model it runs on, once it has started; empty is what chats use. */
  model?: string;
  /** What its turns really run on: `model`, or what stands in while that is off. */
  runs_on?: string;
  /** While it waits for a job or a time, not for an answer: what for. */
  waiting_for?: string;
  /** The plain reason a failed or stuck turn ended. */
  failure_reason?: string;
  /** While it works: what it last said it was doing. */
  doing?: string;
};

/** Something an agent wants from you, with the answers it offers. */
export type PartyQuestion = {
  /** Its thread. */
  id: number;
  party_id: string;
  party_title: string;
  project_id: string;
  project_name: string;
  author: string;
  role: AuthorRole;
  title: string;
  body: string;
  options: string[];
  /** Pictures shown with it. Missing from an older server: its thread has them. */
  images?: PartyImage[];
  created_at: number;
  /** False when the work goes on without your answer. */
  blocking?: boolean;
  /** You asked whether it still matters, and the coordinator is looking. */
  checking?: boolean;
  /** When the coordinator last said that it does, and why. */
  kept_at?: number | null;
  kept_note?: string;
};

/** When the phone is told of a question: at once and again while it waits, at once, or not. */
export type AskMode = 'remind' | 'once' | 'off';

/** Where the party stands, as the coordinator tells you. */
export type PartyUpdate = {id: number; headline: string; body: string; /** Something you wait for is done. */ finished: boolean; created_at: number; /** Empty is the coordinator's word; the others are Party's own (parties/Special.tsx). */ kind?: '' | 'crash' | 'review' | 'fire' | 'model'};

/** A model an agent's turns ran on, from one change to the next. */
export type ModelChange = {
  id: number;
  who: string;
  role: AuthorRole;
  reason: 'start' | 'fired' | 'picked' | 'off' | 'back';
  from_model: string;
  to_model: string;
  from_name: string;
  to_name: string;
  /** What it is set to: another than to_model while that is off. */
  own_model: string;
  why: string;
  turns: number;
  created_at: number;
};

/** A picture an agent shows with a post. */
export type PartyImage = {id: string; name: string; w: number; h: number};

export type PartyThread = {
  id: number;
  author: string;
  role: AuthorRole;
  kind: 'task' | 'question' | 'discussion' | 'progress' | 'result';
  title: string;
  /** Short in the list, whole in the thread itself. */
  body: string;
  to: string;
  created_at: number;
  updated_at: number;
  comments: number;
  /** A question nobody has answered. */
  open: boolean;
  agent?: string | null;
  agent_status?: PartyAgent['status'] | null;
  check_state?: CheckState;
  last?: {author: string; role: AuthorRole; kind: string; text: string} | null;
  /** Whose post it is in the feed: the agent that has it or did it, else who opened it. */
  by?: string;
  by_role?: AuthorRole;
  /** Where it stands, as a tweet from them, written by the server; empty until it is. */
  overview?: string;
  /** In its agent's voice, for you alone: `body` is what the agents read. Empty without a voice, or until it is written. */
  voiced?: string;
  /** In the feed the pictures last shown in it, in the thread its opening post's own. */
  images?: PartyImage[];
};

export type PartyComment = {
  id: number;
  author: string;
  role: AuthorRole;
  kind: 'comment' | 'result' | 'check' | 'flag';
  body: string;
  voiced?: string;
  to?: string;
  created_at: number;
  images?: PartyImage[];
};

export type PartyDetail = {party: Party; agents: PartyAgent[]; threads: PartyThread[]; /** Newest first. */ updates?: PartyUpdate[]; questions?: PartyQuestion[]};
export type ThreadDetail = {thread: PartyThread; comments: PartyComment[]};
export type PartyInput = {
  goal: string;
  /** Empty makes a new project for it. */
  project_id: string;
  title?: string;
  models?: Partial<PartyModels>;
  max_agents?: number;
  /** Your own agents that come along, by roster id. */
  crew?: string[];
  pools?: PartyPools;
};

const e = encodeURIComponent;

export const partiesApi = {
  checkQuestion: (id: string, thread: number) => call<PartyQuestion>('POST', `/parties/${e(id)}/threads/${thread}/check`),
  questions: () => call<PartyQuestion[]>('GET', '/party-questions'),
  list: (projectId = '') => call<Party[]>('GET', `/parties${projectId ? `?project_id=${e(projectId)}` : ''}`),
  defaults: () => call<{models: PartyModels; max_agents: number; crew?: string[]; pools?: PartyPools}>('GET', '/parties/defaults'),
  create: (p: PartyInput) => call<Party>('POST', '/parties', p),
  get: (id: string) => call<PartyDetail>('GET', `/parties/${e(id)}`),
  change: (id: string, c: {title?: string; models?: Partial<PartyModels>; max_agents?: number; notify?: 'steps' | 'end'; ask?: AskMode; pools?: PartyPools}) => call<Party>('PATCH', `/parties/${e(id)}`, c),
  stop: (id: string) => call<Party>('POST', `/parties/${e(id)}/stop`),
  resume: (id: string) => call<Party>('POST', `/parties/${e(id)}/resume`, {}),
  /** Stops everybody, has critics go over the work, and starts again with their notes. */
  models: (id: string) => call<ModelChange[]>('GET', `/parties/${e(id)}/models`),
  crash: (id: string, text: string) => call<Party>('POST', `/parties/${e(id)}/crash`, {text}),
  /** A new coordinator in place of this one; no model is the same as before. */
  fire: (id: string, model: string | undefined, text: string) => call<Party>('POST', `/parties/${e(id)}/fire`, {model, text}),
  /** One more question or theme: part of the goal from now on. */
  extend: (id: string, text: string) => call<Party>('POST', `/parties/${e(id)}/extend`, {text}),
  remove: (id: string) => call<{kept: string[]}>('DELETE', `/parties/${e(id)}`),
  stopAgent: (id: string, agent: string) => call<unknown>('POST', `/parties/${e(id)}/agents/${e(agent)}/stop`),
  /** One of your own agents joins a party that is under way. */
  bring: (id: string, agent: string) => call<unknown>('POST', `/parties/${e(id)}/crew`, {agent}),
  thread: (id: string, thread: number) => call<ThreadDetail>('GET', `/parties/${e(id)}/threads/${thread}`),
  comment: (id: string, thread: number, body: string) => call<ThreadDetail>('POST', `/parties/${e(id)}/threads/${thread}/comments`, {body}),
};

/** Where the server has a picture (load it with the token, as icons are); [width] asks for a small one. */
export const imageUri = (base: string, partyId: string, image: string, width?: number) =>
  `${base}/parties/${e(partyId)}/images/${e(image)}${width ? `?w=${Math.round(width)}` : ''}`;

const n = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`;

/** Something here waits for the user: a question, or a party that ran out of road. */
export const waitsForYou = (p: Party) => p.questions > 0 || p.status === 'stalled';

/** A party's state in a word or three: "Asks you", "3 working", "Done". */
export function partyState(p: Party): string {
  if (p.questions > 0) return n(p.questions, 'question');
  if (p.status === 'stalled') return 'Stalled';
  if (p.status === 'done') return 'Done';
  if (p.status === 'stopped') return 'Stopped';
  if (p.crashing) return 'Under review';
  return p.agents_working ? `${p.agents_working} working` : p.coordinator_busy ? 'Coordinating' : 'Running';
}

/** Somebody in it is at work now, whatever else its state says (it may ask you something meanwhile). */
export const partyWorking = (p: Party) => p.agents_working > 0 || p.coordinator_busy || (p.status === 'running' && !!p.crashing);

/** A finished party's old questions wait for nobody. */
export const asksYou = (p: Party, th: PartyThread) => th.open && th.to === 'user' && (p.status === 'running' || p.status === 'stalled');

type Task = {thread: PartyThread; agent?: PartyAgent};

/** The work handed out, by where it is. An agent has one task at a time: a task of its own
 * that it has moved on from is done. */
export function tasksOf(d: PartyDetail): {now: Task[]; next: Task[]; done: Task[]} {
  const all: Task[] = d.threads
    .filter(th => th.kind === 'task' || th.agent)
    .map(thread => ({thread, agent: d.agents.find(a => a.thread_id === thread.id)}));
  const is = (...s: PartyAgent['status'][]) => all.filter(x => !!x.agent && s.includes(x.agent.status));
  const now = is('starting', 'working', 'checking', 'waiting');
  const next = is('queued').reverse();
  const done = all.filter(x => !now.includes(x) && !next.includes(x));
  return {now, next, done: done.sort((a, b) => (b.agent?.updated_at ?? b.thread.updated_at) - (a.agent?.updated_at ?? a.thread.updated_at))};
}

export const atWork = (a: Pick<PartyAgent, 'status'>) => a.status === 'starting' || a.status === 'working' || a.status === 'checking';

export type FeedPost = Task & {/** Whose post it is, when it is an agent here. */ by?: PartyAgent; /** The chat of the agent that has it: its whole session. */ session?: string};

/** The threads as a feed: what is being worked on, then the newest activity. A question for
 * you is left out while it is asked above the feed. */
export function feedOf(d: PartyDetail): FeedPost[] {
  const asked = new Set((d.questions ?? []).map(q => q.id));
  const on = (x: Task) => (x.agent && atWork(x.agent) ? 0 : 1);
  return d.threads
    .filter(th => !asked.has(th.id))
    .map(thread => {
      const has = d.agents.find(a => a.thread_id === thread.id);
      // An agent of yours that has moved on to its next task did this one in the same session.
      const did = has || thread.kind !== 'task' ? has : d.agents.find(a => a.name === (thread.by_role && thread.by_role !== 'coordinator' ? thread.by : thread.last?.author));
      return {thread, agent: has, by: did ?? d.agents.find(a => a.name === (thread.by ?? thread.author)), session: did?.chat_id || undefined};
    })
    .sort((a, b) => on(a) - on(b) || b.thread.updated_at - a.thread.updated_at);
}

/** The page's posts: the coordinator's newest word pinned (the result, once there is one), then
 * what is being worked on, then threads and its earlier updates by time. What happened to the
 * party since that word (a crash, a new coordinator) is `special`, and goes above it. */
export function newsOf(d: PartyDetail): {special: PartyUpdate[]; pinned?: PartyUpdate; posts: (FeedPost | PartyUpdate)[]} {
  const {party} = d;
  const result = {id: -1, headline: 'Finished', body: party.summary, finished: true, created_at: party.ended_at ?? party.updated_at};
  const all: PartyUpdate[] = [...(party.summary && party.status === 'done' ? [result] : []), ...(d.updates ?? [])];
  const pinned = all.find(u => !u.kind);
  const special = all.slice(0, pinned ? all.indexOf(pinned) : undefined);
  const before = pinned ? all.slice(all.indexOf(pinned) + 1) : [];
  const on = (x: FeedPost | PartyUpdate) => ('thread' in x && x.agent && atWork(x.agent) ? 0 : 1);
  const at = (x: FeedPost | PartyUpdate) => ('thread' in x ? x.thread.updated_at : x.created_at);
  return {special, pinned, posts: [...feedOf(d), ...before].sort((a, b) => on(a) - on(b) || at(b) - at(a))};
}

/** An update as a post: its first whole sentences, and whether there is more to open. */
export function updatePreview(u: PartyUpdate): {text: string; more: boolean} {
  const body = plain(u.body);
  if (!body || body === plain(u.headline)) return {text: '', more: false};
  const first = u.body.trim().split(/\n\s*\n/)[0];
  const text = /^\s*(\||```)/m.test(first) ? '' : tweet(first);   // a table does not read as a sentence
  return {text, more: text !== body};
}

/** Markdown as one line of plain words. */
export const plain = (text: string) =>
  text
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/(^|\s)(#{1,6}|[-*>])\s+/g, '$1')
    .replace(/[*`]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();

const TWEET = 280;

/** Whole sentences, as many as fit a post: the feed never stops in the middle of one it can end. */
export function tweet(text: string): string {
  const s = plain(text);
  if (s.length <= TWEET && !s.endsWith('…')) return s;
  const end = Math.max(...['. ', '! ', '? '].map(x => s.lastIndexOf(x, TWEET - 1)));
  if (end > 0) return s.slice(0, end + 1);
  return s.length <= TWEET ? s : `${s.slice(0, s.lastIndexOf(' ', TWEET - 1)).trimEnd()}…`;
}

/** How a thread goes, as a post that stands without its title: the server's words for it. Without them, what its agent
 * is at now, else what was said last, after what it is about: "Merged into the project." alone says nothing. */
export function overview(th: PartyThread, a?: PartyAgent): string {
  if (th.overview) return th.overview;
  const about = (text: string) => {
    const title = th.title.replace(/…$/, '');
    const said = tweet(text);
    return !said || plain(text).startsWith(plain(title)) ? said || th.title : `${th.title.replace(/([^.!?…])$/, '$1.')} ${said}`;
  };
  // Your own words stay yours, title and all.
  if (th.role === 'user') return about(th.body);
  if (a?.status === 'working' && a.check_state === 'flag') return about(`Fixing what my checker found: ${a.check_note || a.doing || th.body}`);
  if (a?.status === 'working' && a.doing) return about(a.doing);
  if (a?.status === 'queued') return tweet(`Up next: ${th.title}`);
  if (th.last?.role === 'user') return about(`You said: “${plain(th.last.text)}”`);
  // A checker's word is on the post as a tag; the work itself is what to read.
  if (th.last && th.last.role !== 'checker') return about(th.last.text);
  return about(th.body);
}

/** The room's subtitle: its state, how far it is, and its project. */
export function roomLine(d: PartyDetail): string {
  const {now, next, done} = tasksOf(d);
  const total = now.length + next.length + done.length;
  const state = d.party.crashing ? 'Under review' : d.party.status === 'running' ? (now.length || d.party.coordinator_busy ? 'Working' : 'Waiting') : partyState({...d.party, questions: 0});
  return [state, total ? `${done.length} of ${total} tasks done` : null, d.party.project_name].filter(Boolean).join(' · ');
}

const AGENT_STATUS: Record<PartyAgent['status'], string> = {
  idle: 'Nothing to do yet',
  queued: 'Queued',
  starting: 'Starting',
  working: 'Working',
  checking: 'Being checked',
  waiting: 'Waiting',
  done: 'Done',
  failed: 'Failed',
  stuck: 'Stuck',
  stopped: 'Stopped',
};
export const agentStatus = (s: PartyAgent['status']) => AGENT_STATUS[s] ?? s;

/** What the checker last said, short. */
export function checkText(s: CheckState | undefined): string {
  if (s === 'ok') return 'Check OK';
  if (s === 'flag') return 'Flagged';
  if (s === 'unclear') return 'Check unclear';
  return '';
}

/** What an agent's work needs, as on the server (models.py, AGENT_CONTEXT): with less, its
 * instructions and a look around fill the model, and it never gets to the work. */
const AGENT_CONTEXT = 64_000;
const inK = (n: number) => `${n % 1024 === 0 ? n / 1024 : Math.round(n / 1000)}k`;

/** Why a model that holds [context] tokens cannot run an agent; '' when it can, or nobody knows. */
export const tooSmall = (context?: number | null) =>
  context && context < AGENT_CONTEXT ? `Too small for an agent: it holds ${inK(context)} tokens, and an agent needs ${inK(AGENT_CONTEXT)}` : '';

/** Codex and Gemini cannot run the read-only checker (it needs Claude Code's tool list). */
export const canCheck = (model: string) => !/^(codex|gemini)/i.test(model);

/** "competition:<project>:<slug>:<round>": a round waiting for your scores (competition_human.py). */
export function judgingOfNote(loopId: string): {projectId: string; slug: string; round: number} | null {
  const m = /^competition:([^:]+):([^:]+):(\d+)$/.exec(loopId);
  return m ? {projectId: m[1], slug: m[2], round: Number(m[3])} : null;
}

/** "party:<project>:<party>", the loop_id of a notification about a party. */
export function partyOfNote(loopId: string): string | null {
  return /^party:[^:]*:([^:]+)$/.exec(loopId)?.[1] ?? null;
}
