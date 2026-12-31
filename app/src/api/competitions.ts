/**
 * A PROJECT'S COMPETITIONS (docs/api.md, Competitions): Kaggle-style boards another process
 * writes into the project's folder. Party only reads them.
 */
import {call} from './client';

export type CompetitionStatus = 'setup' | 'ready' | 'running' | 'judging' | 'awaiting_judge' | 'done' | 'stopped' | 'ended' | 'failed';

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
  /** Rolling rounds: each competitor at its own pace, with its own round numbers. */
  rolling?: boolean;
  /** Rolling: each label's number of judged entries. */
  judged?: Record<string, number> | null;
  /** An ISO time from the files, or epoch seconds, or null. */
  updated: string | number | null;
  /** A person (you) judges it with a slider per entry (skills/compete/human.py). */
  human_judge?: boolean;
  /** While a round waits for your scores. */
  awaiting?: {round: number; since: string | null; entries: number} | null;
  /** The chat finishing its setup, while it is being set up. */
  setup_chat?: string | null;
  /** Ended by you (End competition): when, why, and the round it ended in. */
  ended?: {at?: string; reason?: string; round?: number} | null;
  /** `bracket`: agents write bots for a 1v1 game and the bots play a knockout bracket. */
  format?: 'standard' | 'bracket' | 'arena';
  bracket?: BracketSummary | null;
  /** An arena competition (format arena): its live state. */
  arena?: ArenaSummary | null;
  /** When a competitor added now plays: a bracket's next season, an arena's next round boundary, else the next
   * round. `wait` says plainly that it won't play until then when a season or round is under way. */
  join?: JoinNote | null;
  /** Set on the list across projects (GET /competitions). */
  project_id?: string;
  project_name?: string;
};

export type Runner = {alive: boolean; pid: number | null; stopping: boolean};

/** A bracket's live state (skills/compete/bracket.py): building, qualifying, playing level N, reviewing, champion. */
export type BracketPhase = 'building' | 'qualifying' | 'playing' | 'reviewing' | 'champion';
export type BracketSummary = {
  phase: BracketPhase;
  level: number;
  levels: number | null;
  level_name: string | null;
  game: string | null;
  champion: string | null;
  /** Seasons (2026-12-13): the current one, and how many are wanted (Keep going adds one). */
  season?: number;
  max_seasons?: number;
};
export type GameStats = {hp?: number; shots?: number; hits?: number; damage_dealt?: number; damage_taken?: number; pickups?: number; faults?: number; timeouts?: number; avg_ms?: number};
export type BracketGame = {
  n: number;
  A: string;
  B: string;
  winner: string | null;
  reason: string;
  ticks?: number;
  stats?: Record<string, GameStats>;
  violations?: Record<string, string[]>;
  /** The game's folder (bracket/<match>/g<n>): its replay is index.html there. */
  dir: string;
  /** It has a recording (game.mp4), and its poster (relative to the competition's folder). */
  video?: boolean;
  poster?: string | null;
  /** Qualifier games: whose game it was and the baseline it played. */
  label?: string;
  baseline?: string;
};
export type BracketMatch = {
  id: string;
  a: string | null;
  b: string | null;
  seed_a?: number | null;
  seed_b?: number | null;
  games: BracketGame[];
  wins: Record<string, number>;
  winner: string | null;
  done: boolean;
  bye?: boolean;
  walkover?: boolean;
  how?: string;
};
export type BracketLevel = {level: number; name: string; matches: BracketMatch[]};
export type BracketTree = {
  phase: BracketPhase;
  level: number;
  levels?: number;
  game: string;
  best_of: number;
  champion?: string | null;
  competitors: Record<string, {model: string; kind: string; seed?: number; status?: string; dq?: string; bot?: string}>;
  tree?: BracketLevel[];
  qualifier?: {games: BracketGame[]};
  /** The current season (the top level is always it) and every finished one, oldest first. */
  season?: number;
  seasons?: BracketSeason[];
};
/** A finished season of a bracket, as bracket.json keeps it. */
export type BracketSeason = {
  season: number;
  levels?: number;
  champion?: string | null;
  tree?: BracketLevel[];
  qualifier?: {games: BracketGame[]} | null;
  placements?: Record<string, string | null>;
  competitors?: BracketTree['competitors'];
};
/** One row of a bracket's all-time table (every season): a competitor or a model. */
export type AllTimeRow = {
  label?: string;
  model: string;
  kind: string;
  seasons: number;
  titles: number;
  finals: number;
  wins: number;
  losses: number;
  games_won: number;
  games_lost: number;
  win_rate: number | null;
  best?: string | null;
  last?: string | null;
  competitors?: number;
};
export type AllTime = {seasons: number; competitors: AllTimeRow[]; models: AllTimeRow[]};
export type ArenaPhase = 'building' | 'playing' | 'reviewing' | 'done';
export type ArenaSummary = {
  phase: ArenaPhase;
  round: number;
  rounds: number | null;
  game: string | null;
  players: number | null;
  games_per_round: number | null;
  winner: string | null;
};
/** One free-for-all: who sat where (seats[i] is side A, B, C...), places, points, kills, its recording. */
export type ArenaGame = {
  round: number;
  n: number;
  seats: string[];
  players: number;
  winner: string | null;
  reason: string;
  ticks?: number;
  places: Record<string, number>;
  points: Record<string, number>;
  kills: Record<string, number>;
  stats?: Record<string, GameStats & {died?: number | null}>;
  dir: string;
  video?: boolean;
  poster?: string | null;
};
export type ArenaState = {
  phase: ArenaPhase;
  level: number;
  rounds_total?: number;
  game: string;
  players: number;
  games_per_round: number;
  winner?: string | null;
  competitors: Record<string, {model: string; kind: string; status?: string; dq?: string; bot?: string}>;
  rounds?: {round: number; done?: boolean; games: ArenaGame[]}[];
  collusion?: Record<string, {pair: string[]}[]>;
};

/** "building bots", "playing round 2 of 4", "review window after round 1", "P3 wins": an arena in a line. */
export function arenaLine(a: ArenaSummary | null | undefined, status: CompetitionStatus, winner?: string | null): string {
  if (status === 'setup' || status === 'ready') return status === 'ready' ? 'arena · ready to start' : 'arena · setting up';
  if (!a) return 'arena';
  const tail = status === 'running' || status === 'judging' || status === 'done' ? null : status;
  const of = a.rounds ? ` of ${a.rounds}` : '';
  const what =
    a.phase === 'done' || (status === 'done' && (a.winner || winner))
      ? `${a.winner || winner} wins`
      : a.phase === 'building'
      ? 'building bots'
      : a.phase === 'reviewing'
      ? `review window after round ${a.round}`
      : `playing round ${a.round}${of}`;
  return [what, tail].filter(Boolean).join(' · ');
}

export type Game = {name: string; title: string; summary: string; max_players?: number};

/** "building bots", "quarterfinals", "review window", "P5 is champion": a bracket's state in a line. */
export function bracketLine(b: BracketSummary | null | undefined, status: CompetitionStatus, winner?: string | null): string {
  if (status === 'setup' || status === 'ready') return status === 'ready' ? 'bracket · ready to start' : 'bracket · setting up';
  if (!b) return 'bracket';
  const season = (b.season ?? 1) > 1 || (b.max_seasons ?? 1) > 1 ? `Season ${b.season ?? 1}` : null;
  const tail = status === 'running' || status === 'judging' ? null : status === 'done' ? null : status;
  const what =
    b.phase === 'champion' || (status === 'done' && (b.champion || winner))
      ? `${b.champion || winner} is champion`
      : b.phase === 'building'
      ? 'building bots'
      : b.phase === 'qualifying'
      ? 'qualifying'
      : b.phase === 'reviewing'
      ? b.level
        ? `review window after ${(b.level_name || `level ${b.level}`).toLowerCase()}`
        : 'review window'
      : season
      ? (b.level_name || `level ${b.level}`).toLowerCase()
      : `playing ${(b.level_name || `level ${b.level}`).toLowerCase()}`;
  return [season, what, tail].filter(Boolean).join(' · ');
}

export type ModelChoice = {
  kind: 'claude' | 'codex' | 'antigravity' | 'gateway';
  model: string;
  label: string;
  context?: number | null;
  /** The provider, as the gateway groups its list: Claude, Codex, Gemini, Local. */
  group?: string;
};

/** A picker choice as the id the roster calls take: claude:opus, codex:sol, gemini:pro, or a local id. */
export function choiceId(m: Pick<ModelChoice, 'kind' | 'model'>): string {
  if (m.kind === 'claude') return `claude:${m.model}`;
  if (m.kind === 'codex') return `codex:${m.model}`;
  if (m.kind === 'antigravity') return `gemini:${m.model}`;
  return m.model;
}

/** How a choice runs, in a few words, for a picker row. */
export function choiceDetail(m: Pick<ModelChoice, 'kind' | 'model' | 'context'>): string {
  if (m.kind === 'claude') return 'Claude Code, on its own login';
  if (m.kind === 'codex') return 'The Codex CLI, on its own login';
  if (m.kind === 'antigravity') return 'The Antigravity CLI, on its own login';
  return `${m.model}, through the gateway${m.context ? ` · ${Math.round(m.context / 1024)}k context` : ''}`;
}
export type CompetitionOptions = {
  competitors: ModelChoice[];
  judges: {model: string; label: string}[];
  defaults: {judge: string; rounds: number; target: number; minutes: number};
  /** The project's 1v1 games (games/<name>/), for a bracket. */
  games?: Game[];
};
export type NewCompetition = {
  title: string;
  build: string;
  judge_by: string;
  competitors: {kind: string; model: string}[];
  judge: string;
  rounds: number;
  target: number;
  minutes: number;
  best_ball?: boolean;
  rolling?: boolean;
  auto_start?: boolean;
  research?: boolean;
  /** The researcher, picked from the gateway's list like a competitor (default Claude Opus). */
  research_model?: string;
  research_kind?: ModelChoice['kind'];
  format?: 'standard' | 'bracket' | 'arena';
  game?: string;
  best_of?: number;
  review_minutes?: number;
  /** Arena: games a round, every bot in every game. */
  games_per_round?: number;
};

/** The setup conversation's draft (POST …/competitions/draft): what Create sends. */
export type CompetitionDraft = {title: string; build: string; judge_by: string; ready: boolean};

export type JoinNote = {
  /** "joins next season (season 4)", "joins after round 2", "joins from round 5". */
  when: string;
  wait?: string | null;
  season?: number | null;
  round?: number | null;
  /** "season 4", "round 3": where a bench or a model swap lands. */
  from?: string;
};

export type Settings = {
  timeout_min?: number;
  target?: number;
  max_rounds?: number;
  /** A bracket: how many seasons, and the review between them. */
  max_seasons?: number;
  season_review_min?: number;
  best_ball?: boolean;
  rolling?: boolean;
  board_mode?: 'categories' | 'feed' | 'broadcast';
  selfchecks_per_build?: number;
};
export type CompetitorConfig = {model?: string; lean?: boolean; context?: number; max_output?: number; benched?: boolean};

export type Axis = {score?: number; weight?: number; why?: string};

export type Entry = {
  rank: number;
  label: string;
  /** Rolling rounds: the competitor's own round this entry is from. */
  round?: number;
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

export type HistoryPoint = {round: number; label: string; score: number; dq?: boolean; model?: string; kind?: string; ts?: string};

export type CompetitionEvent = {ts?: string | number; round?: number; kind?: string; who?: string; text?: string};

export type LiveState = 'waiting' | 'building' | 'submitted' | 'harness_ok' | 'harness_failed' | 'scored' | 'judging';

/** One competitor's place in the round in progress (from the runner's events). */
export type Live = {
  label: string;
  model: string;
  kind: string;
  round: number;
  state: LiveState;
  since: string | null;
  sha: string | null;
  score: number | null;
  dq: boolean;
  /** When its agent.log last changed (epoch seconds). */
  active_at: number | null;
  selfchecks: number;
  benched?: boolean;
  /** Out of a bracket for good: why. */
  disqualified?: string | null;
  /** Added late: the round it joined from. */
  joined?: number | null;
  /** Added to a bracket: the season it plays from. */
  joined_season?: number | null;
};

export type Step = {
  /** Its number in the log, in the order read: a stable key. */
  n: number;
  ts: string | null;
  kind: 'text' | 'tool' | 'result' | 'final' | 'raw';
  tool?: string;
  text: string;
  error?: boolean;
  sub?: boolean;
};

export type Activity = {
  exists: boolean;
  finished: boolean;
  turns: number;
  tool_calls: number;
  partial: boolean;
  last_step_at: string | null;
  updated_at: number | null;
  size: number;
  /** Newest first. */
  steps: Step[];
};

/** One competitor in one round: what it is doing, its self-checks, and its verdict once judged. */
export type CompetitorRound = {
  benched?: boolean;
  joined?: number | null;
  round: number;
  label: string;
  model: string;
  kind: string;
  current: boolean;
  status: CompetitionStatus;
  state: LiveState;
  since: string | null;
  sha: string | null;
  score: number | null;
  dq: boolean;
  activity: Activity;
  selfcheck: string[];
  evidence: string[];
  verdict: Omit<Entry, 'rank' | 'delta'> | null;
  submission: string;
  /** The competitor's private lab notebook (its round's copy, or the live file while it builds). */
  notes?: string;
  /** A judge's page only: how far it is through the evidence. */
  progress?: JudgeProgress | null;
};

/** A competitor that used a board post: how it says it did, and whether a judge confirmed it. */
export type PostUse = {
  by: string;
  how: string;
  round: number | null;
  ts: string | null;
  claimed: boolean;
  confirmed: boolean;
  confirmed_by: string;
  confirmed_round?: number | null;
};

/** One post on the findings board (board.jsonl), with its likes and uses. */
export type Post = {
  id: string;
  ts: string | null;
  round: number;
  /** "P1", or "judge <name>". */
  author: string;
  author_model: string;
  judge: boolean;
  kind: 'finding' | 'dead_end' | 'open_problem';
  text: string;
  status: 'pending' | 'visible' | 'rewritten' | 'removed';
  note: string;
  original: string | null;
  likes: number;
  liked: boolean;
  used: number;
  confirmed: number;
  uses: PostUse[];
  /** Its category: "universal" (the task, the measurement, the harness: useful to any approach) or
   * an approach label that came from the work. `filed`: the judge has filed it (older posts not). */
  category?: string;
  filed?: boolean;
  /** Feed mode: the competitors the feed routed it to (relevance 0-2, 0.65 and up), best first;
   * `urgent` (1.55 and up) also went to that competitor's inbox. */
  routed?: {label: string; score: number; urgent: boolean}[];
};

/** A board category: its one-line description, its moderated posts and how often others used them. */
export type BoardCategory = {name: string; description: string; posts: number; uses: number};

/** The one category a competitor reads besides universal in its latest build (null: none). */
export type CategoryPick = {round: number; category: string | null};

export type Board = {
  posts: Post[];
  contribution: Record<string, number>;
  owner: string;
  categories?: BoardCategory[];
  picks?: Record<string, CategoryPick>;
  /** How competitors read the board: by one category a build, a personal feed, or everything. */
  mode?: 'categories' | 'feed' | 'broadcast';
  /** Feed mode: posts in each competitor's feed, and how many of them were urgent. */
  feed?: Record<string, {posts: number; urgent: number}>;
};

/** "Feed: 7 posts, 1 urgent", or null without a feed for this competitor. */
export function feedText(f: {posts: number; urgent: number} | undefined | null): string | null {
  if (!f) return null;
  return `Feed: ${f.posts} ${f.posts === 1 ? 'post' : 'posts'}, ${f.urgent} urgent`;
}

/** "universal + vllm", or "universal only". */
export function pickText(p: CategoryPick | undefined | null): string | null {
  if (!p) return null;
  return p.category ? `reads universal + ${p.category}` : 'reads universal only';
}

export const KIND_NAMES: Record<Post['kind'], string> = {finding: 'Finding', dead_end: 'Dead end', open_problem: 'Open problem'};

/** "P1 (opus)", or "Judge Fable" for a judge's post. */
export function authorName(p: Pick<Post, 'author' | 'author_model' | 'judge'>): string {
  if (p.judge) {
    const name = p.author.replace(/^judge\s*/i, '').trim();
    return name ? `Judge ${name}` : 'Judge';
  }
  return p.author_model ? `${p.author} (${p.author_model})` : p.author;
}

/** The competitors a judge found using the post, from their diffs. */
export const confirmedUsers = (p: Pick<Post, 'uses'>) => p.uses.filter(u => u.confirmed).map(u => u.by);

/** One of your notes to the competitors or the judges (feedback.jsonl). */
export type Note = {
  index: number;
  ts: string;
  /** "all", "judge" or a competitor's label. */
  to: string;
  text: string;
  /** Which round's builds and judging first see it; null for none. */
  applies: {builds: number | null; judging: number | null; seen: boolean};
};

/** "Everyone", "Judge", "P1 (opus)". */
export function toName(to: string, models: Record<string, string> = {}): string {
  if (to === 'all') return 'Everyone';
  if (to === 'judge') return 'Judge';
  return models[to] ? `${to} (${models[to]})` : to;
}

/** When a note takes effect: "from round 3's build", "at round 2's judging", or both. */
export function appliesText(n: Pick<Note, 'applies'>): string {
  const {builds, judging, seen} = n.applies;
  const what = [builds ? `round ${builds}'s build` : null, judging ? `round ${judging}'s judging` : null].filter(Boolean).join(' and ');
  if (!what) return 'no round left to see it';
  return `${seen ? 'reached' : 'applies from'} ${what}`;
}

/** How far a judge is through the evidence: images opened, per entry. */
export type JudgeProgress = {seen: number; total: number; entries: {label: string; seen: number; total: number}[]};

export type JudgeNow = {
  name: string;
  model: string;
  started_at: string | null;
  active_at: number | null;
  exists: boolean;
  finished: boolean;
  turns: number;
  tool_calls: number;
  /** Its latest three steps, newest first. */
  steps: Step[];
  progress: JudgeProgress;
};

export type Judging = {
  round: number;
  active: boolean;
  done: boolean;
  judges: JudgeNow[];
  /** Rolling rounds: the batch being judged and its entries, each with its own round. */
  rolling?: boolean;
  batch?: number;
  entries?: {label: string; round: number}[];
};

/** "P1 round 4, P3 round 2": the entries a rolling batch is scoring. */
export const batchText = (entries: {label: string; round: number}[]) => entries.map(e => `${e.label} round ${e.round}`).join(', ');

/** The winner's PR under way: the chat Ship the winner started, and for which entry. */
export type Shipping = {chat?: string | null; label?: string; sha?: string | null; branch?: string | null; started?: string};

/** One model's record across competitions (GET /competitions/models). */
export type ModelRound = {
  round: number;
  label: string;
  score: number;
  dq: boolean;
  rank: number;
  entries: number;
  beat: number | null;
  ended: number | null;
  tokens: {prompt_tokens: number; completion_tokens: number} | null;
  minutes: number | null;
};
export type ModelStats = {
  key: string;
  kind: string;
  model: string;
  label: string;
  group: string;
  rounds: number;
  competitions: number;
  beat: number | null;
  avg_rank: number;
  avg_score: number | null;
  avg_score_with_dqs: number;
  best_score: number;
  wins: number;
  competitions_won: number;
  /** Arena rounds (free-for-alls): average place and points, and the share of games won. */
  arena?: {rounds: number; games: number; avg_place: number; avg_points: number; win_rate: number} | null;
  dqs: number;
  dq_rate: number;
  improvement: number | null;
  tokens_per_round: {prompt: number | null; completion: number | null; rounds_measured: number};
  minutes_per_round: number | null;
  per_competition: {project_id: string; project_name: string; slug: string; title: string; won: boolean; rounds: ModelRound[]}[];
};
export type ModelFilters = {since?: string; project?: string; slug?: string};
export type HeadToHead = {
  a: string;
  b: string;
  meetings: number;
  a_wins: number;
  b_wins: number;
  ties: number;
  a_share: number | null;
  rounds: {title: string; round: number; slug: string; a: {label: string; score: number; dq: boolean}; b: {label: string; score: number; dq: boolean}; winner: 'a' | 'b' | 'tie'}[];
};

const query = (f: ModelFilters) => {
  const q = Object.entries(f).filter(([, v]) => !!v).map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`);
  return q.length ? `?${q.join('&')}` : '';
};

/** "9.1M" or "52k": a token count in a few characters. */
export function fmtTokens(n: number | null | undefined): string {
  if (n == null) return '–';
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `${Math.round(n / 1e3)}k`;
  return String(n);
}

export const pct = (x: number | null | undefined) => (x == null ? '–' : `${Math.round(x * 100)}%`);

export type Competition = CompetitionSummary & {
  shipping?: Shipping | null;
  /** Axes a judge scored with no weight (their names match no rubric axis): they count for nothing. */
  unweighted_axes?: string[];
  /** While its status is judging: each judge at work. */
  judging?: Judging | null;
  rounds?: number[];
  live?: Live[];
  runner?: Runner;
  spec: Record<string, unknown>;
  leaderboard: {round?: number; updated?: string; target?: number; entries: Entry[]; history: HistoryPoint[]; season?: number; all_time?: AllTime} | null;
  brief: string;
  rubric: string;
  events: CompetitionEvent[];
  /** The researcher's map of the idea space (`research: true`), once written, and the approach
   * each competitor started from. */
  research?: Research | null;
  /** A bracket competition's whole tree, matches and games. */
  bracket_tree?: BracketTree | null;
  arena_state?: ArenaState | null;
};

export type Research = {map: string; approaches: number; assignments: Record<string, {id: string; name: string}>};

const enc = encodeURIComponent;

export const competitionsApi = {
  list: (projectId: string) => call<CompetitionSummary[]>('GET', `/projects/${enc(projectId)}/competitions`),
  /** Every project's; `active` keeps those still going (set up, ready, running, judging). */
  all: (active = true) => call<CompetitionSummary[]>('GET', `/competitions${active ? '?active=1' : ''}`),
  get: (projectId: string, slug: string) => call<Competition>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}`),
  feedback: (projectId: string, slug: string) =>
    call<{targets: string[]; notes: Note[]}>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}/feedback`),
  sendFeedback: (projectId: string, slug: string, to: string, text: string) =>
    call<Note>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/feedback`, {to, text}),
  deleteFeedback: (projectId: string, slug: string, note: Pick<Note, 'index' | 'ts'>) =>
    call<{deleted: Note}>(
      'DELETE',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/feedback/${note.index}?ts=${enc(note.ts)}`,
    ),
  options: (projectId: string) => call<CompetitionOptions>('GET', `/projects/${enc(projectId)}/competitions-options`),
  /** One turn of the setup conversation: the model's reply and the draft rewritten. */
  draft: (projectId: string, body: {messages: {role: 'user' | 'assistant'; text: string}[]; draft: CompetitionDraft | null; settings: Record<string, unknown>}) =>
    call<{reply: string; draft: CompetitionDraft; model: string}>('POST', `/projects/${enc(projectId)}/competitions/draft`, body),
  create: (projectId: string, body: NewCompetition) =>
    call<{slug: string; setup_chat: string | null}>('POST', `/projects/${enc(projectId)}/competitions`, body),
  start: (projectId: string, slug: string) => call<{started: boolean; pid: number; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/start`),
  stop: (projectId: string, slug: string) => call<{stopping: boolean; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/stop`),
  /** Stop it now and mark it finished: builds in progress are stopped and not judged. */
  end: (projectId: string, slug: string) =>
    call<{ended: boolean; already: boolean; stopped: number[]; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/end`),
  addCompetitor: (projectId: string, slug: string, body: {model: string; lean?: boolean}) =>
    call<{label: string; joins: number | null; joins_text?: string; wait?: string | null; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/roster`, body),
  bench: (projectId: string, slug: string, label: string, benched: boolean) =>
    call<{label: string; benched: boolean; from: number | null}>(
      'PATCH',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/roster/${enc(label)}`,
      {benched},
    ),
  /** Out of a bracket for good: there is no way back. */
  disqualify: (projectId: string, slug: string, label: string) =>
    call<{label: string; disqualified: string; competition?: Competition}>(
      'POST',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/roster/${enc(label)}/disqualify`,
    ),
  settings: (projectId: string, slug: string, body: Settings) =>
    call<{changes: string[]; competition?: Competition}>('PATCH', `/projects/${enc(projectId)}/competitions/${enc(slug)}`, body),
  configure: (projectId: string, slug: string, label: string, body: CompetitorConfig) =>
    call<{label: string; benched: boolean; from: number | null; changes: string[]; competition?: Competition}>(
      'PATCH',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/roster/${enc(label)}`,
      body,
    ),
  startFrom: (projectId: string, slug: string, label: string) =>
    call<{start_from: string; round: number; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/start-from`, {label}),
  clearStartFrom: (projectId: string, slug: string) =>
    call<{start_from: null; competition?: Competition}>('DELETE', `/projects/${enc(projectId)}/competitions/${enc(slug)}/start-from`),
  bail: (projectId: string, slug: string, round: number, label: string) =>
    call<{bailing: string; round: number; builds: number[]}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/${enc(label)}/bail`),
  /** More rounds; for a bracket, more SEASONS (`rounds` of them), with `reviewMin` for the review between seasons. */
  keepGoing: (projectId: string, slug: string, rounds: number, reviewMin?: number) =>
    call<{started: boolean; pid: number; max_rounds: number; max_seasons?: number; competition?: Competition}>(
      'POST',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/keep-going`,
      reviewMin ? {rounds, review_min: reviewMin} : {rounds},
    ),
  shipWinner: (projectId: string, slug: string) =>
    call<{chat_id: string; branch: string; label: string; shipping?: Shipping; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/ship-winner`),
  addRound: (projectId: string, slug: string) =>
    call<{max_rounds: number; competition?: Competition}>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/add-round`),
  models: (f: ModelFilters = {}) =>
    call<{models: ModelStats[]; competitions: number; rounds: number; note: string; traces?: string}>('GET', `/competitions/models${query(f)}`),
  headToHead: (a: string, b: string, f: ModelFilters = {}) =>
    call<HeadToHead>('GET', `/competitions/models/head-to-head${query({...f, a, b} as ModelFilters)}`),
  traces: (projectId: string, slug: string, round?: number, label?: string) =>
    call<{url: string; name: string; size: number; expires_in: number}>(
      'POST',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/traces`,
      {round: round ?? null, label: label ?? null},
    ),
  board: (projectId: string, slug: string) => call<Board>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}/board`),
  like: (projectId: string, slug: string, postId: string, on: boolean) =>
    call<{id: string; liked: boolean; likes: number}>(
      on ? 'POST' : 'DELETE',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/board/${enc(postId)}/like`,
    ),
  judging: (projectId: string, slug: string, round: number) =>
    call<Judging>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/judging`),
  judge: (projectId: string, slug: string, round: number, name: string, limit = 150, batch?: number) =>
    call<CompetitorRound>(
      'GET',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/judge/${enc(name)}?limit=${limit}${batch ? `&batch=${batch}` : ''}`,
    ),
  round: (projectId: string, slug: string, round: number, label: string, limit = 150) =>
    call<CompetitorRound>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/${enc(label)}?limit=${limit}`),
};

/**
 * A HUMAN-JUDGED ROUND (docs/api.md, Human judge): one card per entry under a letter, blind
 * until the verdict is in; then each card carries its label, model, score and note.
 */
export type HumanCard = {
  alias: string;
  dq: boolean;
  dq_reason: string | null;
  /** Screenshots, relative to the competition's folder (evidenceUri). */
  images: string[];
  /** Recordings, opened through a preview link. */
  videos: string[];
  /** It has a live page to open. */
  site: boolean;
  writeup: string;
  writeup_cut: boolean;
  label?: string;
  model?: string | null;
  kind?: string | null;
  score?: number | null;
  note?: string;
};
export type HumanRound = {
  round: number;
  awaiting: boolean;
  since: string | null;
  judge: string;
  cards: HumanCard[];
  verdict: {by: string; at: string; order: string[]} | null;
};
export type PreviewLink = {url: string | null; videos: string[]; expires_in: number};

export const bracketApi = {
  /** A short-lived link to one game's replay (the game's own viewer, sandboxed like a live preview). */
  replay: (projectId: string, slug: string, dir: string) =>
    call<{url: string | null; video?: string | null; poster?: string | null; expires_in: number}>(
      'POST',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/bracket/replay`,
      {dir},
    ),
};

export const humanApi = {
  round: (projectId: string, slug: string, round: number) =>
    call<HumanRound>('GET', `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/human`),
  submit: (projectId: string, slug: string, round: number, scores: Record<string, {score: number; note: string}>, order: string[]) =>
    call<{saved: boolean; runner_started: boolean; round: HumanRound}>(
      'POST',
      `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/verdict`,
      {scores, order},
    ),
  preview: (projectId: string, slug: string, round: number, alias: string) =>
    call<PreviewLink>('POST', `/projects/${enc(projectId)}/competitions/${enc(slug)}/rounds/${round}/${enc(alias)}/preview`),
};

/**
 * The judging stack's order: scored cards best first (ties keep their place), then the
 * unscored, in letter order. Disqualified cards go last.
 */
export function judgingOrder(cards: Pick<HumanCard, 'alias' | 'dq'>[], scores: Record<string, number | undefined>): string[] {
  const rank = (c: Pick<HumanCard, 'alias' | 'dq'>) => (c.dq ? 2 : scores[c.alias] === undefined ? 1 : 0);
  return [...cards]
    .map((c, i) => ({c, i}))
    .sort((a, b) => rank(a.c) - rank(b.c) || (scores[b.c.alias] ?? 0) - (scores[a.c.alias] ?? 0) || a.i - b.i)
    .map(x => x.c.alias);
}

/** Snap a slider value to 0–10 in steps of 0.5. */
export const snapScore = (x: number) => Math.max(0, Math.min(10, Math.round(x * 2) / 2));

/** Where the server serves one evidence image (load it with the token, as icons are). */
export function evidenceUri(base: string, projectId: string, slug: string, path: string, width?: number): string {
  const w = width ? `&w=${Math.round(width)}` : '';
  return `${base}/projects/${enc(projectId)}/competitions/${enc(slug)}/evidence?path=${enc(path)}${w}`;
}

/** Its agents or its judge are at work now; one that waits for your scores is not. */
export const competitionWorking = (c: Pick<CompetitionSummary, 'status' | 'awaiting'>) => (c.status === 'running' || c.status === 'judging') && !c.awaiting;

/** Still moving: the board changes under you, so the page polls quickly. */
export const isLive = (s: CompetitionStatus) => s === 'running' || s === 'judging' || s === 'awaiting_judge';

/** "round 2/3 · running", or "setup · 3 rounds" before the first round. */
export function statusLine(
  c: Pick<CompetitionSummary, 'status' | 'round' | 'max_rounds' | 'winner' | 'rolling' | 'judged'> & {
    ended?: CompetitionSummary['ended'];
    format?: CompetitionSummary['format'];
    bracket?: CompetitionSummary['bracket'];
    arena?: CompetitionSummary['arena'];
  },
): string {
  if (c.status === 'ended') return endedLine(c);
  if (c.format === 'bracket') return bracketLine(c.bracket, c.status, c.winner);
  if (c.format === 'arena') return arenaLine(c.arena, c.status, c.winner);
  if (c.rolling && c.round > 0) {
    // Each competitor has its own round: say how far the slowest and the fastest are.
    const n = Object.values(c.judged ?? {});
    const lo = n.length ? Math.min(...n) : 0;
    const hi = n.length ? Math.max(...n) : 0;
    const judged = lo === hi ? `${hi} judged so far` : `${lo} to ${hi} judged so far`;
    const end = c.status === 'done' && c.winner ? `${c.winner} won` : c.status === 'running' || c.status === 'judging' ? null : c.status;
    return ['rolling', judged, end].filter(Boolean).join(' · ');
  }
  if (c.round <= 0) {
    const word = c.status === 'setup' ? 'setting up' : c.status === 'ready' ? 'ready to start' : c.status;
    return [word, c.max_rounds ? `${c.max_rounds} rounds` : null].filter(Boolean).join(' · ');
  }
  const round = c.max_rounds ? `round ${c.round}/${c.max_rounds}` : `round ${c.round}`;
  const won = c.status === 'done' && c.winner ? `${c.winner} won` : c.status === 'awaiting_judge' ? 'waiting for your scores' : c.status;
  return `${round} · ${won}`;
}

/** "Ended by you · round 1": an ended competition, in the subtitle and the Finished list. */
export function endedLine(c: {round: number; ended?: CompetitionSummary['ended']}): string {
  const r = c.ended?.round ?? c.round;
  return r > 0 ? `Ended by you · round ${r}` : 'Ended by you';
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

/** A competitor's state in a word or two: "building", "submitted 9f50ee1", "scored 8.6". */
export function stateText(x: {state: LiveState; sha?: string | null; score?: number | null; dq?: boolean}): string {
  switch (x.state) {
    case 'building':
      return 'building';
    case 'submitted':
      return x.sha ? `submitted ${x.sha}` : 'submitted';
    case 'harness_ok':
      return 'harness ok';
    case 'harness_failed':
      return 'harness failed';
    case 'scored':
      return x.dq ? 'scored · DQ' : `scored ${fmtScore(x.score)}`;
    case 'judging':
      return 'scoring';
    default:
      return 'waiting';
  }
}

/** Its agent is at it (the log moved in the last 2 min) or idle for a while. */
export const WORKING_SECONDS = 120;
export function pulse(activeAt: number | null | undefined, finished = false, nowS = Date.now() / 1000): string | null {
  if (finished) return 'finished';
  if (!activeAt) return null;
  const idle = nowS - activeAt;
  if (idle < WORKING_SECONDS) return 'working…';
  const min = Math.floor(idle / 60);
  return min < 60 ? `idle ${min} min` : `idle ${Math.floor(min / 60)} h`;
}

/** "P1 (opus)" when the roster knows its model, else "P1". */
function who(label: string, models: Record<string, string>): string {
  return models[label] ? `${label} (${models[label]})` : label;
}

/**
 * ONE EVENT AS A PLAIN SENTENCE (2026-12-06: "I don't totally understand these event
 * updates"): what the runner wrote ("submitted · 834057d (no new commits)") said the way a
 * person would. A kind it does not know keeps its own text.
 */
export function eventSentence(e: CompetitionEvent, models: Record<string, string> = {}): string {
  const label = String(e.who ?? '');
  const text = String(e.text ?? '').trim();
  const me = who(label, models);
  switch (e.kind) {
    case 'start':
      return `${me} started building`;
    case 'submitted': {
      if (/no new commits/i.test(text)) return `${me} handed in nothing new: its branch has no changes`;
      const sha = text.split(/\s+/)[0];
      return sha ? `${me} handed in its work (commit ${sha})` : `${me} handed in its work`;
    }
    case 'harness':
      return /^exit 0\b/.test(text)
        ? `${me}'s entry passed the screenshot test${/re-run/i.test(text) ? ' on a re-run' : ''}`
        : `${me}'s entry failed the screenshot test: disqualified`;
    case 'judging':
      return `${label || 'A judge'} (judge) is scoring the entries`;
    case 'awaiting_judge':
      return `Round ${e.round ?? ''} is ready for you to judge`.replace('  ', ' ');
    case 'verdict':
      return `${label || 'You'} scored round ${e.round ?? ''}`.trim();
    case 'scored': {
      const n = parseFloat(text);
      const score = isFinite(n) ? `${n} / 10` : text;
      return `${me} scored ${score}${/\bDQ$/.test(text) ? ' — disqualified' : ''}`;
    }
    case 'winner': {
      const n = parseFloat(text);
      return isFinite(n) ? `${me} won with ${n} / 10, reaching the target` : `${me} won`;
    }
    case 'finished': {
      const m = text.match(/best (\S+) ([\d.]+)/);
      return m
        ? `The last round is done. Best entry: ${who(m[1], models)} with ${parseFloat(m[2])} / 10`
        : 'The last round is done';
    }
    case 'joined': {
      // A bracket's newcomer plays from the next season, an arena's after the next round boundary.
      const s = text.match(/season (\d+)/);
      if (s) return `${me} joins next season (season ${s[1]})`;
      const a = text.match(/after round (\d+)/);
      if (a) return `${me} joins after round ${a[1]}`;
      const r = text.match(/round (\d+)/);
      return r ? `${me} joined the competition, from round ${r[1]}` : `${me} joined the competition`;
    }
    case 'benched': {
      const r = text.match(/(round|season) (\d+)/);
      return r ? `${me} sits out from ${r[1]} ${r[2]}` : `${me} sits out`;
    }
    case 'unbenched': {
      const r = text.match(/(round|season) (\d+)/);
      return r ? `${me} is back from ${r[1]} ${r[2]}` : `${me} is back`;
    }
    case 'dq':
      return /^disqualified by the owner$/.test(text) ? `You disqualified ${me} for good` : `${me} is disqualified: ${text}`;
    case 'best_ball': {
      const m = text.match(/round (\d+) from (\S+?)'s entry(?: \(([\d.]+)\))?/);
      return m
        ? `Best ball: everyone starts round ${m[1]} from ${who(m[2], models)}'s entry${m[3] ? ` (${parseFloat(m[3])} / 10)` : ''}`
        : `Best ball: everyone starts from ${me}'s entry`;
    }
    case 'bailed': {
      const m = text.match(/after (\d+) min/);
      return `${me} was stopped by you${m ? ` after ${m[1]} min` : ''}; its work so far is handed in`;
    }
    case 'autostart':
      return 'Started automatically after setup';
    case 'config':
      return `${me} changes: ${text}`;
    case 'settings':
      return `Settings changed: ${text}`;
    case 'resumed':
      return `${me} hit an error and was restarted: ${text.replace(/^after an error:\s*/i, '')}`;
    case 'stopped':
      return 'The competition was stopped';
    case 'ended':
      return 'You ended the competition: builds in progress were stopped, everything judged is kept';
    case 'error':
      return label && label !== 'compete' ? `${label} hit a problem: ${text}` : `The competition hit a problem: ${text}`;
    default:
      return [label, text].filter(Boolean).join(': ') || String(e.kind ?? 'event');
  }
}

/** Events grouped by round, newest round first and newest event first in each. */
export function eventsByRound(events: CompetitionEvent[]): {round: number; events: CompetitionEvent[]}[] {
  const groups = new Map<number, CompetitionEvent[]>();
  for (const e of events) {
    const r = typeof e.round === 'number' ? e.round : Number(e.round) || 0;
    if (!groups.has(r)) groups.set(r, []);
    groups.get(r)!.push(e);
  }
  return [...groups.entries()].sort((a, b) => b[0] - a[0]).map(([round, list]) => ({round, events: [...list].reverse()}));
}

/** "P1 8/17 · P2 17/17 · P3 3/17": a judge's way through each entry's evidence. */
export const progressLine = (p: JudgeProgress) => p.entries.map(e => `${e.label} ${e.seen}/${e.total}`).join(' · ');

/** "12 min" or "1 h 5 min" since an ISO time. */
export function elapsed(ts: string | null, nowS = Date.now() / 1000): string | null {
  const s = seconds(ts);
  if (!s) return null;
  const m = Math.max(0, Math.floor((nowS - s) / 60));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** How a finished competition came out, for the top of its board. */
export function resultLine(c: Pick<Competition, 'winner' | 'round' | 'target' | 'leaderboard'>): string {
  const entries = c.leaderboard?.entries ?? [];
  const best = entries.find(e => !e.dq);
  const who = (e: Entry) => (e.model ? `${e.label} (${e.model})` : e.label);
  if (!best) return `Finished after ${c.round} ${c.round === 1 ? 'round' : 'rounds'}; every entry was disqualified`;
  const reached = c.target == null || (best.score ?? 0) >= c.target;
  const w = entries.find(e => e.label === c.winner) ?? best;
  if (reached) {
    const where = [w.branch, w.sha].filter(Boolean).join(' · ');
    return `Winner: ${who(w)}, ${fmtScore(w.score)} / 10${where ? `, branch ${where}` : ''}`;
  }
  return `Finished after ${c.round} ${c.round === 1 ? 'round' : 'rounds'}; best: ${who(best)} ${fmtScore(best.score)} / 10, target ${fmtScore(c.target)} not reached`;
}

/** The outcome in one line, for the leaderboard's heading once it is handled:
 * "Winner: P1 (opus) 9.2" or "Best: P1 (opus) 8.6 · target not reached". */
export function shortResult(c: Pick<Competition, 'target' | 'leaderboard'>): string {
  const best = (c.leaderboard?.entries ?? []).find(e => !e.dq);
  if (!best) return 'Every entry was disqualified';
  const who = best.model ? `${best.label} (${best.model})` : best.label;
  const reached = c.target == null || (best.score ?? 0) >= c.target;
  return reached ? `Winner: ${who} ${fmtScore(best.score)}` : `Best: ${who} ${fmtScore(best.score)} · target not reached`;
}
