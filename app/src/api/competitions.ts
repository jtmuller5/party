/**
 * A PROJECT'S COMPETITIONS (docs/api.md, Competitions): Kaggle-style boards another process
 * writes into the project's folder. Party only reads them.
 */
import {call} from './client';

export type CompetitionStatus = 'setup' | 'running' | 'judging' | 'done' | 'stopped' | 'failed';

/** One competition as the project page lists it. */
export type CompetitionSummary = {
  slug: string;
  title: string;
  goal: string;
  status: CompetitionStatus;
  round: number;
  max_rounds: number | null;
  target: number | null;
  winner: string | null;
  entries: number;
  top: {label: string; model: string; score: number; dq: boolean} | null;
  /** An ISO time from the files, or epoch seconds, or null. */
  updated: string | number | null;
};

export type Axis = {score?: number; weight?: number; why?: string};

export type Entry = {
  rank: number;
  label: string;
  model?: string;
  kind?: string;
  score?: number;
  dq?: boolean;
  dq_reasons?: string[];
  axes?: Record<string, Axis>;
  summary?: string;
  nudges?: string[];
  branch?: string;
  sha?: string;
  /** Paths relative to the competition's folder. */
  evidence?: string[];
  /** Change since this label's score in the previous round; null in the first. */
  delta: number | null;
};

export type HistoryPoint = {round: number; label: string; score: number; dq?: boolean};

export type CompetitionEvent = {ts?: string | number; round?: number; kind?: string; who?: string; text?: string};

export type Competition = CompetitionSummary & {
  spec: Record<string, unknown>;
  leaderboard: {round?: number; updated?: string; target?: number; entries: Entry[]; history: HistoryPoint[]} | null;
  brief: string;
  rubric: string;
  events: CompetitionEvent[];
};

const enc = encodeURIComponent;

export const competitionsApi = {
  list: (projectId: string) => call<CompetitionSummary[]>('GET', `/projects/${enc(projectId)}/competitions`),
  get: (projectId: string, slug: string) => call<Competition>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}`),
};

/** Where the server serves one evidence image (load it with the token, as icons are). */
export function evidenceUri(base: string, projectId: string, slug: string, path: string): string {
  return `${base}/projects/${enc(projectId)}/competitions/${enc(slug)}/evidence?path=${enc(path)}`;
}

/** Still moving: the board changes under you, so the page polls quickly. */
export const isLive = (s: CompetitionStatus) => s === 'running' || s === 'judging';

/** "round 2/3 · running", or "setup · 3 rounds" before the first round. */
export function statusLine(c: Pick<CompetitionSummary, 'status' | 'round' | 'max_rounds' | 'winner'>): string {
  if (c.round <= 0) return [c.status, c.max_rounds ? `${c.max_rounds} rounds` : null].filter(Boolean).join(' · ');
  const round = c.max_rounds ? `round ${c.round}/${c.max_rounds}` : `round ${c.round}`;
  const won = c.status === 'done' && c.winner ? `${c.winner} won` : c.status;
  return `${round} · ${won}`;
}

/** 8.6 → "8.6", 9 → "9.0". */
export const fmtScore = (n: number | undefined | null) => (typeof n === 'number' && isFinite(n) ? n.toFixed(1) : '–');

/** "+0.7", "−0.3", "±0" */
export function fmtDelta(d: number | null): string | null {
  if (d === null || d === undefined) return null;
  if (Math.abs(d) < 0.05) return '±0';
  return `${d > 0 ? '+' : '−'}${Math.abs(d).toFixed(1)}`;
}

/** Epoch seconds from an ISO string or a number; 0 when there is neither. */
export function seconds(v: string | number | null | undefined): number {
  if (typeof v === 'number') return v;
  if (!v) return 0;
  const t = Date.parse(v);
  return isNaN(t) ? 0 : t / 1000;
}
