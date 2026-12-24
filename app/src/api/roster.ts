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
  retire: (id: string) => call<void>('DELETE', `/roster/${e(id)}`),
};

export const ROLES: {value: AgentRole; label: string; detail: string}[] = [
  {value: 'engineer', label: 'Engineer', detail: 'Changes code and files.'},
  {value: 'researcher', label: 'Researcher', detail: 'Finds things out and reports. Changes nothing.'},
  {value: 'verifier', label: 'Verifier', detail: 'Tests and checks what the others did.'},
];
export const roleLabel = (r: AgentRole) => ROLES.find(x => x.value === r)?.label ?? r;
