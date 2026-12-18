import type {Project} from '../api/types';

/**
 * The numbers on a unit, from its project (Gus's units_view.dart, for Party's API):
 *
 * | On the card | From the project |
 * |---|---|
 * | Lv | its chats (no cap, at least 1) |
 * | HP | how recently it was worked in: full today, empty after 60 idle days |
 * | MP | its open requests, out of max(10, n) |
 * | CT | 100 while a chat turn runs in it |
 * | Job | its kind (app, site, service, files), or what the editor chose |
 *
 * What needs you is the project's open REQUESTS: files agents write to
 * `<project>/.party/requests/`, answered on the project page (`requests_open`).
 */

export const requestsOpen = (p: Project) => p.requests_open ?? 0;

/** Drops waiting for a secret or a file from you (`drops_waiting`). */
export const dropsWaiting = (p: Project) => p.drops_waiting ?? 0;

/** Everything that asks something of you here: requests and drops. */
export const asksOpen = (p: Project) => requestsOpen(p) + dropsWaiting(p);

/** Something here waits on you: an open request, or a session stopped for an answer. */
export const needsYou = (p: Project) => p.needs_you ?? asksOpen(p) > 0;

/** Lv: the work done in a project, from the server. No cap. (An older server: its chats.) */
export const unitLevel = (p: Project) => p.level ?? Math.max(1, p.chats ?? 0);

/** Exp: how far through the level, 0 to 99, or null when the server does not say. */
export function unitExp(p: Project): number | null {
  if (p.xp == null || p.xp_level == null || p.xp_next == null || p.xp_next <= p.xp_level) return null;
  return Math.min(99, Math.max(0, Math.floor(((p.xp - p.xp_level) * 100) / (p.xp_next - p.xp_level))));
}

export function unitLastActive(p: Project): number | null {
  const at = p.last_active ?? 0;
  return at > 0 ? at : null;
}

/** HP out of 100: full when worked in today, empty after 60 idle days. */
export function unitHp(p: Project, now = Date.now() / 1000): number {
  const at = unitLastActive(p);
  if (at == null) return 0;
  const days = (now - at) / 86400;
  return Math.min(100, Math.max(0, Math.round(100 - (days * 100) / 60)));
}

/** MP: open requests, out of at least 10. */
export const unitMp = (p: Project) => ({value: requestsOpen(p), max: Math.max(10, requestsOpen(p))});

/** Chats here whose last turn failed and that were not opened since. */
export const chatsFailed = (p: Project) => p.chats_failed ?? 0;

/** Whether something works in the project: a Claude Code session mid-turn, or a chat turn. */
export const isWorking = (p: Pick<Project, 'busy' | 'working'>) => (p.working ?? 0) > 0 || !!p.busy;

/** CT: 100 while a turn runs. */
export const unitCt = (p: Project) => (isWorking(p) ? 100 : 0);

export function idleText(p: Project, now = Date.now() / 1000): string {
  const at = unitLastActive(p);
  if (at == null) return 'Never worked in';
  const mins = Math.floor((now - at) / 60);
  if (mins < 60) return `Active ${Math.max(mins, 1)}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `Active ${hours}h ago`;
  return `Active ${Math.floor(hours / 24)}d ago`;
}

/** "5m", "3h", "2d": how long ago, short. */
export function ago(ts: number, now = Date.now() / 1000): string {
  if (!ts || ts <= 0) return '';
  const mins = Math.floor((now - ts) / 60);
  if (mins < 1) return 'now';
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}

/** "3h ago", or "just now". */
export function agoText(ts: number, now = Date.now() / 1000): string {
  const a = ago(ts, now);
  return a === 'now' ? 'just now' : a ? `${a} ago` : '';
}

export const SORTS = [
  {id: 'name', label: 'Name (A to Z)'},
  {id: 'needsYou', label: 'Needs you first'},
  {id: 'recent', label: 'Recently active'},
  {id: 'level', label: 'Level'},
  {id: 'pinned', label: 'Pinned, then server order'},
] as const;
export type UnitSort = (typeof SORTS)[number]['id'];

/** What the units screen shows and in which order. Kept on the device. */
export type UnitFilter = {sort: UnitSort; needsYouOnly: boolean; workingOnly: boolean};

/** Alphabetical under the pinned ones by default (2026-12-18). */
export const DEFAULT_FILTER: UnitFilter = {sort: 'name', needsYouOnly: false, workingOnly: false};

/** A filter read back from the device, older shapes included. */
export function cleanFilter(f: Partial<UnitFilter> & Record<string, unknown>): UnitFilter {
  const sort = SORTS.some(s => s.id === f.sort) ? (f.sort as UnitSort) : DEFAULT_FILTER.sort;
  return {sort, needsYouOnly: f.needsYouOnly === true, workingOnly: f.workingOnly === true};
}

/** How many choices differ from the defaults, for the button's badge. */
export const filterActive = (f: UnitFilter) =>
  (f.sort !== DEFAULT_FILTER.sort ? 1 : 0) + (f.needsYouOnly ? 1 : 0) + (f.workingOnly ? 1 : 0);

/** The projects to show, in order. Ties keep the server's order (pinned first). */
export function applyFilter(f: UnitFilter, projects: Project[]): Project[] {
  const order = new Map(projects.map((p, i) => [p.id, i]));
  const byServer = (a: Project, b: Project) => order.get(a.id)! - order.get(b.id)!;
  const byRecent = (a: Project, b: Project) => (b.last_active ?? 0) - (a.last_active ?? 0);
  const shown = projects.filter(p => {
    if (f.needsYouOnly && !needsYou(p)) return false;
    if (f.workingOnly && !isWorking(p)) return false;
    return true;
  });
  const cmp: (a: Project, b: Project) => number = {
    needsYou: (a: Project, b: Project) =>
      (needsYou(b) ? 1 : 0) - (needsYou(a) ? 1 : 0) || byRecent(a, b) || byServer(a, b),
    recent: (a: Project, b: Project) => byRecent(a, b) || byServer(a, b),
    level: (a: Project, b: Project) => unitLevel(b) - unitLevel(a) || byServer(a, b),
    name: (a: Project, b: Project) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()) || byServer(a, b),
    pinned: byServer,
  }[f.sort];
  return [...shown].sort(cmp);
}
