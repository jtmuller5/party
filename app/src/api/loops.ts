/**
 * A PROJECT'S LOOPS (docs/loops.md): everything the loop pages ask the server, ported from
 * Loopland's app (api.ts and api/loops.ts) when Loopland moved into Party, 2026-12-06. The
 * paths and answers are Loopland's, unchanged; they now go through Party's client, with
 * its token. Party is one machine, so Loopland's machine and folder calls did not come.
 */
import {call, callText, errorText} from './client';

export {errorText};

/** One loop as the lists and the loop page read it. */
export type Loop = {
  id: string;
  name: string;
  project_id: string | null;
  enabled: boolean;
  running: boolean;
  hours: number;
  next_run: number | null;
  last_run: number | null;
  last_status: string | null;
  session: string;
  session_chat_id: string | null;
  listening: boolean;
  /** The avatar: the loop's own icon and colour, else its project's. */
  icon?: string;
  color?: string;
  refreshing: boolean;
  model: string;
  runs_done: number;
  archived_at: number | null;
  health?: {fail_streak?: number};
  /** RUN N TIMES (POST /loops/{id}/burst): runs left, of how many, and its one-off goal. */
  burst_left?: number;
  burst_total?: number;
  burst_goal?: string;
  max_burst?: number;
};

/** One message of a run or session, as the timeline sends it (not a Party chat's shape). */
export type TimelineMessage = {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  caption?: string | null;
  created_at: number;
  error?: boolean | number;
  /** The loop's own prompt for a run (folded to a line), not something the user typed. */
  gus_prompt: boolean;
  truncated?: boolean;
  tick?: number | null;
  kind?: string;
};

/** A run, or a persistent loop's session: a Party chat, and its messages. */
export type Segment = {
  chat_id: string;
  kind: 'session' | 'run';
  number: number;
  review: boolean;
  started_at: number;
  busy: boolean;
  ended: boolean;
  messages: TimelineMessage[];
};

export type Timeline = {
  persistent: boolean;
  current_chat_id: string | null;
  more: boolean;
  segments: Segment[];
};

/** "4m", "3h", "2d": how long ago, compact. */
export function ago(seconds: number | null | undefined): string {
  if (!seconds) return '';
  const d = Date.now() / 1000 - seconds;
  if (d < 60) return 'now';
  if (d < 3600) return `${Math.floor(d / 60)}m`;
  if (d < 86400) return `${Math.floor(d / 3600)}h`;
  return `${Math.floor(d / 86400)}d`;
}

/** "in 4h": how long until, compact. */
export function until(seconds: number | null | undefined): string {
  if (!seconds) return '';
  const d = seconds - Date.now() / 1000;
  if (d <= 0) return 'now';
  if (d < 3600) return `in ${Math.ceil(d / 60)}m`;
  if (d < 86400) return `in ${Math.round(d / 3600)}h`;
  return `in ${Math.round(d / 86400)}d`;
}

/** The schedule in words. */
export function hoursLabel(h: number): string {
  if (h === -1) return 'On events only';
  if (h <= 0) return 'Constant';
  if (h === 1) return 'Every hour';
  if (h < 24) return `Every ${h} hours`;
  if (h === 24) return 'Once a day';
  if (h % 24 === 0) return `Every ${h / 24} days`;
  return `Every ${h} hours`;
}

/** The schedule as the project page's row says it: "every 24 h", "on events only". */
export function scheduleShort(h: number): string {
  if (h === -1) return 'on events only';
  if (h <= 0) return 'constant';
  return `every ${h} h`;
}

const enc = encodeURIComponent;

/** "On events only": no schedule; the project's inbox starts the loop (loops.EVENTS). */
export const EVENTS_ONLY = -1;

/** The schedule chips Gus offered (IntervalPicker), in hours. 0 is Constant. */
export const INTERVALS = [0, 1, 3, 6, 12, 24, 48, 168, 720];

export const REVIEW_OPTIONS = [0, 5, 10, 20];

export const reviewEveryLabel = (n: number) => (n <= 0 ? 'Off' : `Every ${n}`);

export type LoopRun = {
  chat_id: string;
  title: string;
  run_no: number | null;
  started_at: number;
  busy: boolean;
  error: boolean;
  summary: string;
};

export type LoopHealth = {
  fail_streak?: number;
  empty_streak?: number;
  peak_bytes?: number | null;
  mem_cap_bytes?: number | null;
  near_cap?: boolean;
  backoff_until?: number | null;
  no_mail_rules?: boolean;
};

/** One loop as `GET /loops/{id}` answers it: everything its settings show. */
export type LoopDetail = Loop & {
  /** What the loop itself holds; blank means the project's look shows. */
  icon_own?: string;
  color_own?: string;
  machine_id: string | null;
  workdir: string;
  workdir_override: string;
  prompt: string;
  default_prompt: string;
  inbox: boolean;
  email_after: boolean;
  /** A phone notification after every run and review run (the watcher, src/notifications.ts). */
  email_style?: string;
  notify_after?: boolean;
  /** "On events only": whether something new in the inbox starts it (2026-11-21). */
  wake_on_inbox?: boolean;
  /** Style and content guidelines for the prompt that writes that notification. */
  notify_style?: string;
  /** Other people mailed the same notification when a run ends. */
  notify_emails?: string[];
  review_every: number;
  review_options?: number[];
  review_prompt: string;
  default_review_prompt: string;
  review_pending: boolean;
  review_after_next: boolean;
  runs_until_review: number | null;
  review_running: boolean;
  refresh_prompt: string;
  default_refresh_prompt: string;
  refresh_ctx_pct: number;
  refresh_every: number;
  session_no: number;
  session_ticks: number;
  last_handoff?: string;
  running_chat_id?: string | null;
  has_global: boolean;
  shared_prompts: string[];
  health?: LoopHealth;
  runs?: LoopRun[];
};

export type ModelInfo = {id: string; label: string; /** Why it cannot be used now. */ unavailable?: string; /** Tokens it holds, where that is known. */ context?: number | null; short?: string; enabled?: boolean; local?: boolean; codex?: boolean; antigravity?: boolean};
/** What starts an "On events only" loop (2026-11-21): mail rules and a webhook. */
export type MailAccount = {id: string; name: string; address: string; enabled: boolean; last_status?: string; credential: boolean};
export type MailRule = {id: string; account_id: string | null; kind: 'sender' | 'subject' | 'text'; pattern: string; project_id: string | null; project_name?: string; enabled: boolean};
/** One thing waiting in a project's inbox: a note, an email a rule filed, a webhook's POST. */
export type InboxItem = {id: string; account_id: string; loop_id?: string | null; sender: string; sender_name: string; subject: string; snippet: string; received_at: number; state: string};
/** A loop's own folder (.party/loops/<name>/), read-only (2026-11-21). */
export type FolderListing = {root: string; path: string; dirs: string[]; files: {name: string; size: number; mtime: number}[]};
export type FolderText = {path: string; size: number; text: string; truncated: boolean; binary: boolean};
/** Setup scripts: the loop's loaders, load/ in its folder, run before every run (2026-11-21). */
export type Loaders = {dir: string | null; scripts: {name: string; size: number; mtime: number}[]; skipped: string[]};
export type LoaderResult = {name: string; code: number | null; seconds: number; size: number; output: string};
/** An item action: a folder in the loop's actions/ that the user starts on one item (2026-11-22). */
export type ItemAction = {name: string; label: string; database: string; description: string; folder: string};
export type ActionRun = {id: string; action: string; label: string; database: string; title: string; chat_id: string; busy: boolean; created_at: number};
/** A check script in the loop's checks/: its scheduled, model-free trigger (2026-11-24). */
export type CheckRun = {id: string; loop_id: string; name: string; started_at: number; finished_at: number | null; exit_code: number | null; verdict: string; reason: string; output: string; item_id: string | null; manual: number};
export type Check = {name: string; file: string; schedule: string; fire: string; pattern: string; timeout_s: number; problem: string; next_run: number | null; last_run: CheckRun | null; running: boolean};
export type Hook = {url: string | null; wakes: boolean};
/** A folder picked on a machine: what a loop is placed in (2026-11-21). */

export type LibPrompt = {
  id: string;
  name: string;
  body: string;
  when: string;
  attached?: boolean;
  via_sets?: string[];
  own_when?: string | null;
  loop_when?: string | null;
};
export type PromptSet = {id: string; name: string; note?: string; attached?: boolean};

export type DbField = {name: string; type: string; required: boolean; description?: string; options?: string[]};
export type LoopDb = {
  name: string;
  format: string;
  description: string;
  key: string[];
  fields: DbField[];
  count: number;
  file?: string;
};
export type LoopFile = {name: string; size: number};

/** What a new loop is made with (POST /projects/{id}/loops). */
export type NewLoopBody = {
  name: string;
  hours: number;
  /** Left out: the server's default. */
  model?: string;
  review_every: number;
  session: 'fresh' | 'persistent';
};

export const loopsApi = {
  get: (id: string) => call<LoopDetail>('GET', `/loops/${id}`),
  set: (id: string, body: Record<string, unknown>) => call<LoopDetail>('PATCH', `/loops/${id}`, body),
  run: (id: string) => call<LoopDetail>('POST', `/loops/${id}/run`),
  remove: (id: string) => call('DELETE', `/loops/${id}`),
  /** Created PAUSED by the server, always. */
  create: (projectId: string, body: NewLoopBody) => call<LoopDetail>('POST', `/projects/${enc(projectId)}/loops`, body),
  projectLoops: (projectId: string) => call<LoopDetail[]>('GET', `/projects/${enc(projectId)}/loops`),
  /** Run it [runs] times back to back, then back as it was; 0 stops. `goal` is for these runs only. */
  burst: (id: string, runs: number | null, goal?: string) =>
    call<LoopDetail>('POST', `/loops/${id}/burst`, {runs, ...(goal !== undefined ? {goal} : {})}),
  timeline: (id: string, before?: number) =>
    call<Timeline>('GET', `/loops/${id}/timeline?limit=10${before ? `&before=${before}` : ''}`),
  builder: (id: string, prompt?: string) =>
    call<{id: string; created?: boolean}>('POST', `/loops/${id}/builder`, prompt ? {prompt} : {}),
  resetSession: (id: string) => call<LoopDetail>('POST', `/loops/${id}/session/reset`),
  refreshSession: (id: string) => call<LoopDetail>('POST', `/loops/${id}/session/refresh`),

  mailAccounts: () => call<MailAccount[]>('GET', '/inbox/accounts'),
  mailRules: () => call<MailRule[]>('GET', '/inbox/rules'),
  addMailRule: (r: {kind: MailRule['kind']; pattern: string; project_id: string; account_id?: string | null}) =>
    call<MailRule[]>('POST', '/inbox/rules', r),
  deleteMailRule: (id: string) => call('DELETE', `/inbox/rules/${id}`),
  inboxItems: (projectId: string) =>
    call<InboxItem[]>('GET', `/inbox?state=open&project_id=${encodeURIComponent(projectId)}`),
  addNote: (n: {project_id: string; subject: string; body: string; loop_id?: string}) => call<InboxItem>('POST', '/inbox/note', n),
  closeInboxItem: (id: string) => call('PATCH', `/inbox/${id}`, {state: 'done'}),
  folder: (id: string, path = '') =>
    call<FolderListing>('GET', `/loops/${id}/folder?path=${encodeURIComponent(path)}`),
  folderFile: (id: string, path: string) =>
    call<FolderText>('GET', `/loops/${id}/folder/file?path=${encodeURIComponent(path)}`),
  loaders: (id: string) => call<Loaders>('GET', `/loops/${id}/loaders`),
  runLoaders: (id: string) => call<{results: LoaderResult[]; max: number}>('POST', `/loops/${id}/loaders/run`),
  actions: (id: string, database?: string) =>
    call<ItemAction[]>('GET', `/loops/${id}/actions${database ? `?database=${encodeURIComponent(database)}` : ''}`),
  runAction: (id: string, action: string, database: string, match: Record<string, unknown>, note?: string) =>
    call<{id: string; chat_id: string}>('POST', `/loops/${id}/actions/${action}/run`, {database, match, note}),
  actionRuns: (id: string, database: string, match: Record<string, unknown>) =>
    call<ActionRun[]>(
      'GET',
      `/loops/${id}/action-runs?database=${encodeURIComponent(database)}&match=${encodeURIComponent(JSON.stringify(match))}`,
    ),
  checks: (id: string) => call<Check[]>('GET', `/loops/${id}/checks`),
  runCheck: (id: string, name: string) => call('POST', `/loops/${id}/checks/${name}/run`),
  checkRuns: (id: string, name: string) => call<CheckRun[]>('GET', `/loops/${id}/checks/${name}/runs`),
  hook: (id: string) => call<Hook>('GET', `/loops/${id}/hook`),
  makeHook: (id: string) => call<Hook>('POST', `/loops/${id}/hook`),
  removeHook: (id: string) => call<Hook>('DELETE', `/loops/${id}/hook`),

  prompts: () => call<LibPrompt[]>('GET', '/prompts'),
  loopPrompts: (id: string) => call<LibPrompt[]>('GET', `/loops/${id}/prompts`),
  setLoopPrompts: (id: string, ids: string[]) => call<LibPrompt[]>('PUT', `/loops/${id}/prompts`, {prompt_ids: ids}),
  setPromptWhen: (id: string, promptId: string, when: string | null) =>
    call<LibPrompt[]>('PATCH', `/loops/${id}/prompts/${promptId}`, {when}),
  sets: () => call<PromptSet[]>('GET', '/prompt_sets'),
  loopSets: (id: string) => call<PromptSet[]>('GET', `/loops/${id}/prompt_sets`),
  setLoopSets: (id: string, ids: string[]) => call('PUT', `/loops/${id}/prompt_sets`, {set_ids: ids}),

  files: (id: string) => call<LoopFile[]>('GET', `/loops/${id}/files`),
  removeFile: (id: string, name: string) => call<LoopFile[]>('DELETE', `/loops/${id}/files/${enc(name)}`),
  /** A loop file as text (to share): a link cannot carry the token. */
  fileText: (id: string, name: string) => callText(`/loops/${id}/files/${enc(name)}`),

  dbs: (id: string) => call<LoopDb[]>('GET', `/loops/${id}/databases`),
  saveDb: (id: string, db: Omit<LoopDb, 'count' | 'file'>, create: boolean) =>
    create
      ? call<LoopDb>('POST', `/loops/${id}/databases`, db)
      : call<LoopDb>('PUT', `/loops/${id}/databases/${enc(db.name)}`, db),
  dropDb: (id: string, name: string) => call('DELETE', `/loops/${id}/databases/${enc(name)}`),
  dbItems: (id: string, name: string, q = '') =>
    call<{total: number; items: Record<string, unknown>[]}>(
      'GET',
      `/loops/${id}/databases/${enc(name)}/items?limit=200&q=${enc(q)}`,
    ),
  /** A database as text, for the share sheet. */
  exportDb: (id: string, name: string, as: string) => callText(`/loops/${id}/databases/${enc(name)}/export?as=${as}`),
};

export const DB_TYPES: Record<string, string> = {
  text: 'Text',
  number: 'Number',
  integer: 'Whole number',
  boolean: 'Yes or no',
  date: 'Date',
  datetime: 'Date and time',
  url: 'Web address',
  list: 'List of text',
  choice: 'One of a set',
};

export const DB_FORMATS: Record<string, string> = {
  csv: 'CSV',
  json: 'JSON',
  jsonl: 'JSON Lines',
  sqlite: 'SQLite',
};

export const DB_FORMAT_HELP: Record<string, string> = {
  csv: 'A spreadsheet file. Opens in Numbers or Excel.',
  json: 'One JSON array. Easy for scripts to read.',
  jsonl: 'One JSON object per line. Best for long, growing lists.',
  sqlite: 'A small SQL database file (table items).',
};

/** What a model costs, in a line under the picker (Gus's ModelPicker). */
export function modelNote(m: string, label: string): string {
  if (!m) return 'Runs use the model chats use (Settings, Models), every time the loop fires.';
  return `Runs use ${label}, every time the loop fires. The list is Party's own (Settings, Models).`;
}

export function modelLabel(models: ModelInfo[], id: string): string {
  return models.find(m => m.id === id)?.label ?? id;
}

/** The first non-empty line, without Markdown heading marks. */
export function firstLine(s: string): string {
  const line = (s || '')
    .split('\n')
    .map(l => l.replace(/^#+\s*/, '').trim())
    .find(l => l.length > 0);
  return line || 'The default';
}

export function sizeLabel(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${Math.round(b / 1024)} KB`;
  return `${(b / 1024 / 1024).toFixed(1)} MB`;
}

/** The text of a whole value in a database item. */
export function showValue(v: unknown): string {
  if (Array.isArray(v)) return v.join(', ');
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  return v == null ? '' : String(v);
}

/** What a loop told you after a run (loop_notify.py): the For you tab lists them. */
export type LoopNotification = {
  id: number;
  loop_id: string;
  loop_name: string;
  /** Its loop's project, for the icon beside it. */
  project_id?: string | null;
  chat_id: string | null;
  kind: string;
  ok: number;
  title: string;
  body: string;
  created_at: number;
};

export const notifications = (limit = 30) => call<LoopNotification[]>('GET', `/notifications?limit=${limit}`);

export const dismissNotification = (id: number) => call<{deleted: number}>('DELETE', `/notifications/${id}`);
