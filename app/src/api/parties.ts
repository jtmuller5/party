/**
 * PARTIES (docs/api.md, "Parties"): a goal given to a coordinator, who starts engineers,
 * researchers and verifiers, each with a checker, all talking in one forum. A forum thread
 * has comments one layer deep.
 */
import type {Look} from '../parties/look';
import {call} from './client';

export type PartyStatus = 'running' | 'stalled' | 'done' | 'stopped';
export type AgentRole = 'engineer' | 'researcher' | 'verifier';
export type AuthorRole = AgentRole | 'coordinator' | 'checker' | 'user';
export type CheckState = '' | 'ok' | 'flag' | 'unclear';
export type ModelKey = 'coordinator' | AgentRole | 'checker';
export type PartyModels = Record<ModelKey, string>;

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
  status: 'idle' | 'queued' | 'starting' | 'working' | 'checking' | 'waiting' | 'done' | 'failed' | 'stopped';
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
};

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
};

export type PartyComment = {
  id: number;
  author: string;
  role: AuthorRole;
  kind: 'comment' | 'result' | 'check' | 'flag';
  body: string;
  to?: string;
  created_at: number;
};

export type PartyDetail = {party: Party; agents: PartyAgent[]; threads: PartyThread[]};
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
};

const e = encodeURIComponent;

export const partiesApi = {
  list: (projectId = '') => call<Party[]>('GET', `/parties${projectId ? `?project_id=${e(projectId)}` : ''}`),
  defaults: () => call<{models: PartyModels; max_agents: number; crew?: string[]}>('GET', '/parties/defaults'),
  create: (p: PartyInput) => call<Party>('POST', '/parties', p),
  get: (id: string) => call<PartyDetail>('GET', `/parties/${e(id)}`),
  change: (id: string, c: {title?: string; models?: Partial<PartyModels>; max_agents?: number}) => call<Party>('PATCH', `/parties/${e(id)}`, c),
  stop: (id: string) => call<Party>('POST', `/parties/${e(id)}/stop`),
  resume: (id: string) => call<Party>('POST', `/parties/${e(id)}/resume`, {}),
  remove: (id: string) => call<{kept: string[]}>('DELETE', `/parties/${e(id)}`),
  stopAgent: (id: string, agent: string) => call<unknown>('POST', `/parties/${e(id)}/agents/${e(agent)}/stop`),
  /** One of your own agents joins a party that is under way. */
  bring: (id: string, agent: string) => call<unknown>('POST', `/parties/${e(id)}/crew`, {agent}),
  thread: (id: string, thread: number) => call<ThreadDetail>('GET', `/parties/${e(id)}/threads/${thread}`),
  post: (id: string, title: string, body: string) => call<ThreadDetail>('POST', `/parties/${e(id)}/threads`, {title, body}),
  comment: (id: string, thread: number, body: string) => call<ThreadDetail>('POST', `/parties/${e(id)}/threads/${thread}/comments`, {body}),
};

const n = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`;

/** Something here waits for the user: a question, or a party that ran out of road. */
export const waitsForYou = (p: Party) => p.questions > 0 || p.status === 'stalled';

/** A party's state in a word or three: "Asks you", "3 working", "Done". */
export function partyState(p: Party): string {
  if (p.questions > 0) return n(p.questions, 'question');
  if (p.status === 'stalled') return 'Stalled';
  if (p.status === 'done') return 'Done';
  if (p.status === 'stopped') return 'Stopped';
  return p.agents_working ? `${p.agents_working} working` : p.coordinator_busy ? 'Coordinating' : 'Running';
}

/** The room's subtitle: its project, its state, and what the checkers flagged. */
export function partyLine(p: Party): string {
  return [partyState(p), n(p.agents, 'agent'), p.flags ? `${p.flags} flagged` : null, p.project_name].filter(Boolean).join(' · ');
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

/** Codex and Gemini cannot run the read-only checker (it needs Claude Code's tool list). */
export const canCheck = (model: string) => !/^(codex|gemini)/i.test(model);

/** "party:<project>:<party>", the loop_id of a notification about a party. */
export function partyOfNote(loopId: string): string | null {
  return /^party:[^:]*:([^:]+)$/.exec(loopId)?.[1] ?? null;
}
