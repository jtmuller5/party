/**
 * YOUR OWN AGENTS (docs/api.md, "The roster"): each has a name, a role, a prompt and perhaps
 * a model of its own. You pick which join a party, tag them there as @Name, and they level up.
 */
import {call} from './client';
import type {Look} from '../parties/look';
import type {AgentRole} from './parties';

export type RosterAgent = {
  id: string;
  name: string;
  role: AgentRole;
  prompt: string;
  /** Empty follows the party's model for its role. */
  model: string;
  /** Null until you dress it: then it is drawn from its id (parties/look.ts). */
  look: Look | null;
  /** Tasks finished that its checker passed. */
  tasks: number;
  parties: number;
  working: boolean;
  level: number;
  xp: number;
  /** Where this level starts, and where the next one does. */
  xp_level: number;
  xp_next: number;
  created_at: number;
  updated_at: number;
};

export type AgentFields = Pick<RosterAgent, 'name' | 'role' | 'prompt' | 'model' | 'look'>;
export type AgentDraft = Pick<RosterAgent, 'name' | 'role' | 'prompt'>;

const e = encodeURIComponent;

export const rosterApi = {
  list: () => call<RosterAgent[]>('GET', '/roster'),
  /** The fields for an agent described in words. Nothing is saved. */
  draft: (text: string) => call<AgentDraft>('POST', '/roster/draft', {text}),
  add: (a: AgentFields) => call<RosterAgent>('POST', '/roster', a),
  change: (id: string, a: Partial<AgentFields>) => call<RosterAgent>('PATCH', `/roster/${e(id)}`, a),
  /** For an agent a party's coordinator made: a name and a prompt from what it did, */
  draftFrom: (partyId: string, member: string) => call<Pick<AgentFields, 'name' | 'role' | 'prompt'>>('POST', `/parties/${e(partyId)}/agents/${e(member)}/draft`),
  /** and it is one of yours from then on. */
  keep: (partyId: string, member: string, f: AgentFields) => call<RosterAgent>('POST', `/parties/${e(partyId)}/agents/${e(member)}/keep`, f),
  retire: (id: string) => call<void>('DELETE', `/roster/${e(id)}`),
};

/** What the coordinator keeps in mind from party to party. */
export type PartyNote = {
  id: number;
  /** Roster ids; none for a note on working in general. */
  about: string[];
  text: string;
  /** Where it was learnt; empty for one you wrote. */
  party_id: string;
  party_title: string;
  project_name: string;
  created_at: number;
  updated_at: number;
};

export const memoryApi = {
  list: (agent = '') => call<PartyNote[]>('GET', `/party-memories${agent ? `?agent=${e(agent)}` : ''}`),
  add: (text: string, about: string[]) => call<PartyNote>('POST', '/party-memories', {text, about}),
  change: (id: number, text: string) => call<PartyNote>('PATCH', `/party-memories/${id}`, {text}),
  remove: (id: number) => call<void>('DELETE', `/party-memories/${id}`),
};

/** Agents who go together: one tap ticks them all when a party starts. */
export type PartyGroup = {id: string; name: string; /** Roster ids. */ agents: string[]; created_at: number; updated_at: number};
type GroupFields = Pick<PartyGroup, 'name' | 'agents'>;

export const groupsApi = {
  list: () => call<PartyGroup[]>('GET', '/party-groups'),
  add: (g: GroupFields) => call<PartyGroup>('POST', '/party-groups', g),
  change: (id: string, g: Partial<GroupFields>) => call<PartyGroup>('PATCH', `/party-groups/${e(id)}`, g),
  remove: (id: string) => call<void>('DELETE', `/party-groups/${e(id)}`),
};

/** Whether [picked] is exactly the group. */
export const isGroup = (g: PartyGroup, picked: string[]) => g.agents.length === picked.length && g.agents.every(id => picked.includes(id));

export const ROLES: {value: AgentRole; label: string; detail: string}[] = [
  {value: 'engineer', label: 'Engineer', detail: 'Changes code and files.'},
  {value: 'researcher', label: 'Researcher', detail: 'Finds things out and reports. Changes nothing.'},
  {value: 'verifier', label: 'Verifier', detail: 'Tests and checks what the others did.'},
];
export const roleLabel = (r: AgentRole) => ROLES.find(x => x.value === r)?.label ?? r;
