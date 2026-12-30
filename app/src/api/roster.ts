/**
 * YOUR OWN AGENTS (docs/api.md, "The roster"): each has a name, a role, a prompt and perhaps
 * a model of its own. You pick which join a party, tag them there as @Name, and they level up.
 */
import {call} from './client';
import type {Look} from '../parties/look';
import type {AgentRole, PartyAgent} from './parties';

/** Something an agent has to do, or did, in a party. */
export type AgentJob = {party_id: string; party_title: string; title: string; status: PartyAgent['status']; /** Its session, '' before its first turn. */ chat_id: string; updated_at: number};

export type RosterAgent = {
  id: string;
  name: string;
  role: AgentRole;
  prompt: string;
  /** Empty follows the party's model for its role. */
  model: string;
  /** Null until you dress it: then it is drawn from its id (parties/look.ts). */
  look: Look | null;
  /** How it sounds in the app's forum. The agents never see it. A server from before 2026-12-30 sends none. */
  voice?: string;
  /** What you find it by: a specialty, a stack. A server from before 2026-12-26 sends none. */
  tags?: string[];
  /** The projects it is ticked for by itself when you throw a party. */
  pins?: string[];
  /** How many skills it has, and whether it asks to change its prompt. */
  skills?: number;
  proposes?: boolean;
  /** Tasks finished that its checker passed. */
  tasks: number;
  parties: number;
  working: boolean;
  /** What it has to do in the parties that go on, and the last thing it did. A server from before 2026-12-30 sends neither. */
  now?: AgentJob[];
  last?: AgentJob | null;
  level: number;
  xp: number;
  /** Where this level starts, and where the next one does. */
  xp_level: number;
  xp_next: number;
  created_at: number;
  updated_at: number;
};

export type AgentFields = Pick<RosterAgent, 'name' | 'role' | 'prompt' | 'model' | 'look' | 'tags' | 'pins' | 'voice'>;
export type AgentDraft = Pick<RosterAgent, 'name' | 'role' | 'prompt' | 'tags' | 'voice'>;

const e = encodeURIComponent;

export const rosterApi = {
  list: () => call<RosterAgent[]>('GET', '/roster'),
  /** The fields for an agent described in words. Nothing is saved. */
  draft: (text: string) => call<AgentDraft>('POST', '/roster/draft', {text}),
  /** A short report in [voice], to hear it. */
  voiceSample: (voice: string) => call<{text: string}>('POST', '/roster/voice-sample', {voice}),
  add: (a: AgentFields) => call<RosterAgent>('POST', '/roster', a),
  change: (id: string, a: Partial<AgentFields>) => call<RosterAgent>('PATCH', `/roster/${e(id)}`, a),
  /** For an agent a party's coordinator made: a name and a prompt from what it did, */
  draftFrom: (partyId: string, member: string) => call<AgentDraft>('POST', `/parties/${e(partyId)}/agents/${e(member)}/draft`),
  /** and it is one of yours from then on. */
  keep: (partyId: string, member: string, f: AgentFields) => call<RosterAgent>('POST', `/parties/${e(partyId)}/agents/${e(member)}/keep`, f),
  /** Another like it, with its skills and notes, at level 1. [look] is how it is drawn now. */
  duplicate: (id: string, look: Look) => call<RosterAgent>('POST', `/roster/${e(id)}/duplicate`, {look}),
  retire: (id: string) => call<void>('DELETE', `/roster/${e(id)}`),
};

/** What an agent has learnt, and takes along to every project. */
export type AgentSkill = {
  id: string;
  name: string;
  /** When to use it. */
  description: string;
  body: string;
  version: number;
  updated_at: number;
  dropped: boolean;
  by: 'user' | 'agent';
  /** What it was last changed for, and in which project. */
  why: string;
  project_name: string;
};
export type SkillFields = Pick<AgentSkill, 'name' | 'description' | 'body'>;
export type SkillVersion = SkillFields & Pick<AgentSkill, 'version' | 'by' | 'why' | 'project_name'> & {created_at: number};
export type AgentNote = {id: number; text: string; /** The model it holds for; empty for all. */ model: string; updated_at: number; by: 'user' | 'agent'; project_name: string};
export type AgentRetro = {id: number; project_name: string; said: string; changes: {text: string; why: string}[]; created_at: number};
export type Learned = {skills: AgentSkill[]; notes: AgentNote[]; /** New wording it asks for. */ prompt: {text: string; why: string} | null; retros: AgentRetro[]};

export const learnedApi = {
  get: (id: string) => call<Learned>('GET', `/roster/${e(id)}/learned`),
  addSkill: (id: string, s: SkillFields) => call<AgentSkill>('POST', `/roster/${e(id)}/skills`, s),
  changeSkill: (skill: string, s: Partial<SkillFields>) => call<AgentSkill>('PATCH', `/roster-skills/${e(skill)}`, s),
  dropSkill: (skill: string) => call<void>('DELETE', `/roster-skills/${e(skill)}`),
  versions: (skill: string) => call<SkillVersion[]>('GET', `/roster-skills/${e(skill)}/versions`),
  /** An earlier version again; without one, a dropped skill comes back. */
  restore: (skill: string, version?: number) => call<AgentSkill>('POST', `/roster-skills/${e(skill)}/restore`, version ? {version} : {}),
  addNote: (id: string, text: string) => call<AgentNote>('POST', `/roster/${e(id)}/notes`, {text}),
  changeNote: (note: number, text: string) => call<AgentNote>('PATCH', `/roster-notes/${note}`, {text}),
  removeNote: (note: number) => call<void>('DELETE', `/roster-notes/${note}`),
  /** Use the wording it asks for, or not. */
  answerPrompt: (id: string, accept: boolean) => call<RosterAgent>('POST', `/roster/${e(id)}/prompt`, {accept}),
};

/** A skill as the library shows it: the copies that read the same, and whose they are. */
export type SharedSkill = SkillFields & {/** The copy changed last. */ id: string; updated_at: number; users: {agent: RosterAgent; skill: AgentSkill}[]};

/** Every skill your agents have, the last changed first. */
export async function skillLibrary(): Promise<SharedSkill[]> {
  const agents = (await rosterApi.list()).filter(a => a.skills);
  const learned = await Promise.all(agents.map(a => learnedApi.get(a.id)));
  return shareSkills(agents.flatMap((agent, i) => learned[i].skills.filter(s => !s.dropped).map(skill => ({agent, skill}))));
}

export function shareSkills(all: {agent: RosterAgent; skill: AgentSkill}[]): SharedSkill[] {
  const same = new Map<string, SharedSkill>();
  for (const u of [...all].sort((a, b) => b.skill.updated_at - a.skill.updated_at)) {
    const {id, name, description, body, updated_at} = u.skill;
    const key = JSON.stringify([name, description, body.trim()]);
    const had = same.get(key);
    if (had) had.users.push(u);
    else same.set(key, {id, name, description, body, updated_at, users: [u]});
  }
  return [...same.values()];
}

/** The skills every word of [query] is found in: the name, what it is for, what it says, or who has it. */
export function findSkills(all: SharedSkill[], query: string): SharedSkill[] {
  const words = query.toLowerCase().split(/[\s,]+/).filter(Boolean);
  return all.filter(s => {
    const text = [s.name, s.description, s.body, ...s.users.map(u => u.agent.name)].join('\n').toLowerCase();
    return words.every(w => text.includes(w));
  });
}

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

/** The agents every word of [query] is found in: the name, the role, a tag or the prompt. Those named or tagged so come first. */
export function findAgents(all: RosterAgent[], query: string): RosterAgent[] {
  const words = query.toLowerCase().replace(/#/g, ' ').split(/[\s,]+/).filter(Boolean);
  if (!words.length) return all;
  const label = (a: RosterAgent) => [a.name, a.role, ...(a.tags ?? [])].join('\n').toLowerCase();
  const near = (a: RosterAgent) => words.every(w => label(a).includes(w));
  const found = all.filter(a => words.every(w => `${label(a)}\n${a.prompt.toLowerCase()}`.includes(w)));
  return [...found.filter(near), ...found.filter(a => !near(a))];
}

const isPinned = (a: RosterAgent, project: string) => !!project && !!a.pins?.includes(project);

/** Who is ticked at first for a party in [project]: those pinned to it. With none, the [last] party's, without those pinned to other projects. */
export function crewFor(project: string, all: RosterAgent[], last: string[]): string[] {
  const own = all.filter(a => isPinned(a, project)).map(a => a.id);
  return own.length ? own : last.filter(id => !all.find(a => a.id === id)?.pins?.length);
}

/** [crew], ticked by hand, when the project changes: those pinned to the old one make room for those of the new one. */
export function movedCrew(crew: string[], all: RosterAgent[], from: string, to: string): string[] {
  const stay = crew.filter(id => !all.some(a => a.id === id && isPinned(a, from)));
  return [...new Set([...stay, ...all.filter(a => isPinned(a, to)).map(a => a.id)])];
}

/** The tags in use, the most used first. */
export function tagsOf(all: RosterAgent[]): string[] {
  const n = new Map<string, number>();
  all.forEach(a => a.tags?.forEach(tag => n.set(tag, (n.get(tag) ?? 0) + 1)));
  return [...n.keys()].sort((a, b) => n.get(b)! - n.get(a)! || a.localeCompare(b));
}

/** [tags] with those typed in [text], commas between them. */
export function withTags(tags: string[], text: string): string[] {
  const out = [...tags];
  for (const raw of text.split(',')) {
    const tag = raw.trim().replace(/^[#\s]+/, '').replace(/\s+/g, ' ');
    if (tag && !out.some(x => x.toLowerCase() === tag.toLowerCase())) out.push(tag);
  }
  return out;
}

/** Whether [picked] is exactly the group. */
export const isGroup = (g: PartyGroup, picked: string[]) => g.agents.length === picked.length && g.agents.every(id => picked.includes(id));

export const ROLES: {value: AgentRole; label: string; detail: string}[] = [
  {value: 'engineer', label: 'Engineer', detail: 'Changes code and files.'},
  {value: 'researcher', label: 'Researcher', detail: 'Finds things out and reports. Changes nothing.'},
  {value: 'verifier', label: 'Verifier', detail: 'Tests and checks what the others did.'},
];
export const roleLabel = (r: AgentRole) => ROLES.find(x => x.value === r)?.label ?? r;
