/** The shapes in docs/api.md, the contract between the Party server and this app. */
import type {ChatQuestion, QuestionAnswers} from 'chatkit';
import type {LookEdit} from '../units/look';

export type Project = {
  id: string;
  name: string;
  path: string;
  machine: string;
  kind: 'app' | 'site' | 'service' | 'files' | 'other' | string;
  color: string;
  pinned: boolean;
  archived: boolean;
  created_at: number;
  updated_at: number;
  /** max(last chat message, last agent event) in this folder. */
  last_active: number;
  /** Chat count (not archived). */
  chats: number;
  /** A chat turn is running in it. */
  busy: boolean;
  /**
   * Its app icon, found in its folder: a version that changes when the icon does, or
   * null when it has none (the app draws its colour and initials). Older servers omit it.
   */
  icon?: string | null;
  /** Chats whose last turn failed, not opened since: a red dot. Older servers omit it. */
  chats_failed?: number;
  /** The user's choice: '' the best icon found, 'none' the letters, or a path in the project. */
  icon_path?: string;
  /**
   * The work done here: every Claude Code turn earns XP, long turns more, and each level
   * costs more than the last. `xp_level` and `xp_next` are where this level starts and
   * where the next does. Older servers omit all four.
   */
  level?: number;
  xp?: number;
  xp_level?: number;
  xp_next?: number;
  /** Chat turns running plus Claude Code sessions in it with status `working`. Older servers omit it. */
  working?: number;
  look: LookEdit | null;
  /** "manual", or "root:<id>" when a watched folder found it. */
  source?: string;
  /** Its folder is gone from the server's machine. */
  missing?: boolean;
  /** Open requests from agents (`<project>/.party/requests/*.json`): what needs you. */
  requests_open?: number;
  /** Open requests put off to a later day: not in requests_open, and not a reason to need you. */
  requests_deferred?: number;
  /** Drops waiting for a secret or a file from you (see Drop). */
  drops_waiting?: number;
  /** requests_open or drops_waiting > 0, or a session in it is waiting (status needs_you). */
  needs_you?: boolean;
};

/**
 * A question form an agent left in the project (`.party/requests/<id>.json`), answered on
 * the project page.
 */
export type Request = {
  version?: number;
  id: string;
  project_id: string;
  session_id?: string | null;
  title: string;
  intro?: string;
  questions: Question[];
  status: 'open' | 'answered' | 'dismissed';
  answers?: Record<string, unknown> | null;
  note?: string | null;
  created_at: number;
  updated_at?: number;
  answered_at?: number | null;
  /** Put off until then (unix seconds): still open, but hidden. */
  deferred_until?: number | null;
  /** The asking session's name. */
  by?: string | null;
};

/**
 * A DROP: a session needs a secret or a file from you, written on the server's machine at
 * `dest` (mode 600). Text drops take a paste, file drops a picked file. The value never
 * comes back: only the size once delivered. Held in the server's memory; lost on restart.
 */
export type Drop = {
  id: string;
  /** null: the asking folder is no project ("loose"), shown in the drops sheet on Units. */
  project_id: string | null;
  session_id: string;
  label: string;
  kind: 'text' | 'file';
  dest: string;
  note?: string;
  /** The expected format, e.g. "JSON", "starts with sk-". */
  hint?: string;
  overwrite: boolean;
  status: 'waiting' | 'delivered' | 'dismissed' | 'expired';
  created_at: number;
  expires_at?: number;
  delivered_at: number | null;
  size?: number | null;
};

/** A watched folder: its project subfolders join the party by themselves. */
export type Root = {
  id: string;
  path: string;
  depth: number;
  mode: 'git' | 'any';
  exclude: string[] | string;
  created_at: number;
  last_scan: number | null;
  found: number;
  /** The root folder itself is gone. */
  missing?: boolean;
};

/** `registered` is the id of the project that has this folder, if any. */
export type DirEntry = {name: string; path: string; is_project: boolean; is_git: boolean; registered: string | boolean | null};

export type DirListing = {path: string; parent: string | null; dirs: DirEntry[]};

/** A folder Claude Code sessions ran in that is not a project yet. */
export type Suggestion = {path: string; sessions: number; last_seen: number; name?: string; kind?: string; is_git?: boolean};

export type Chat = {
  id: string;
  project_id: string;
  title: string;
  session_id: string | null;
  model: string;
  /** How hard it thinks (`claude --effort`): '' for Claude Code's own default. Older servers omit it. */
  effort?: string;
  /** Opened in the Claude app (a live Remote Control session): Party sends nothing on it
   * until it is brought back. Older servers omit both. */
  claude_open?: boolean;
  /** Its last turn failed and it has not been opened since. */
  error_unseen?: boolean;
  claude_url?: string;
  busy: boolean;
  archived: boolean;
  created_at: number;
  updated_at: number;
  last_text: string;
  error: string;
  /** 'user' for your own chats; a loop's runs and sessions have a `loop_id`. */
  source?: string;
  loop_id?: string | null;
};

export type Message = {
  id: number;
  chat_id: string;
  role: 'user' | 'assistant';
  text: string;
  created_at: number;
  /** 'party': written by a party to one of its agents, not typed by the user. */
  kind?: string;
  /** A user message still queued or being answered. */
  pending?: boolean;
  /** What was sent with it. Older servers omit it. */
  attachments?: Upload[];
  /** A reply that asked questions (the server's ask_user tool), and the answers once given. */
  questions?: ChatQuestion[];
  answers?: QuestionAnswers;
};

/** A picture or a file sent with a message, kept on the server (`GET /uploads/{id}`). */
export type Upload = {id: string; name: string; mime: string; size: number; kind: 'image' | 'file'};

export type Step = {
  id: number;
  chat_id: string;
  turn: number;
  kind: 'tool' | 'thinking' | 'text' | 'error';
  name: string;
  summary: string;
  created_at: number;
};

export type ChatDetail = {chat: Chat; messages: Message[]; steps: Step[]};

export type QuestionType = 'text' | 'long' | 'choice' | 'multi' | 'yes_no' | 'number';

export type Question = {
  id: string;
  label: string;
  type: QuestionType;
  options?: string[];
  placeholder?: string;
  default?: unknown;
  optional?: boolean;
  help?: string;
  link?: string;
};

export type AskBody = {intro?: string; questions: Question[]};

/** What a secret card carries over GET /agents: the names, never the values. */
export type SecretBody = {
  names?: string[];
  fields?: string[];
  values?: Record<string, unknown>;
  note?: string;
  expires_at?: number;
};

export type Card = {
  id: number;
  session_id: string;
  kind: 'ask' | 'secret';
  title: string;
  body: AskBody | SecretBody | Record<string, unknown>;
  status: 'open' | 'done' | 'dismissed';
  reply: Record<string, unknown> | null;
  created_at: number;
};

export type AgentLink = {url: string; label?: string};

export type Agent = {
  session_id: string;
  machine: string;
  cwd: string;
  project_id: string | null;
  branch: string;
  title: string;
  status: 'working' | 'idle' | 'needs_you' | 'ended';
  status_text: string;
  links: AgentLink[];
  url: string;
  started_at: number;
  seen_at: number;
  ended_at: number | null;
  cards: Card[];
};

/** `chat_model`: '' for Claude Code's default, a Model's id, or a name for `claude --model`. */
export type Settings = {
  default_project: string;
  chat_model: string;
  /** Where the chat's mic is transcribed (the server's `dictation` setting); '' for no mic. Read-only. */
  dictation_url?: string;
};

/**
 * Something a chat can run on. With a `base_url` it is the user's own server (it speaks
 * the Anthropic Messages API); without one, `name` goes to `claude --model`. The key is
 * never sent back: `has_key` says there is one.
 */
export type Model = {
  id: string;
  label: string;
  base_url: string;
  name: string;
  has_key: boolean;
  context: number | null;
  max_output: number | null;
  /** Why it cannot be used now: its server is off, or has another model. */
  unavailable?: string;
  /** Claude Code's own: listed, not editable. */
  builtin: boolean;
};
export type ModelInput = {label: string; name: string; base_url?: string; api_key?: string; context?: number | null; max_output?: number | null};

export type Health = {ok: boolean; version: string; name: string};

export type ProjectDetail = {
  project: Project;
  chats: Chat[];
  agents: Agent[];
  /** Open first, then answered or dismissed in the last 7 days. */
  requests?: Request[];
  /** Open requests put off to a later day (deferred_until), left out of `requests`. */
  deferred?: Request[];
  /** Secret cards for this project (server memory only). */
  secrets?: Card[];
  /** Waiting first (oldest first), then closed in the last day. */
  drops?: Drop[];
};

/** Something an agent loop left you (GET /todos, only with a todos server set): a task to
 * do, or a decision to pick an option for. */
export type Todo = {
  id: string;
  text: string;
  detail: string;
  why: string;
  /** 'drop': a session needs a secret or a file from you, written on the server's machine. */
  kind: 'task' | 'decision' | 'drop';
  /** A drop's ask: what kind, and where the server writes it. Never the value. */
  drop?: {id: string; kind: 'text' | 'file'; dest: string; hint?: string; overwrite?: boolean; expires_at?: number};
  options: string[];
  recommend: string;
  created_at: number;
  /** The Party project whose folder holds it; null when none here does. */
  project_id: string | null;
  project_name: string;
  project_path: string;
  /** Who wrote it: you ('joe', from this app) or one of your agents. */
  added_by: 'joe' | 'agent';
  /** Handed to an agent with a swipe right: the chat doing it, and how it went. */
  agent?: TodoAgent;
};

export type TodoAgent = {
  status: 'working' | 'done' | 'needs_you' | 'failed';
  /** The latest step while it works, then what it did or what it needs. */
  summary: string;
  chat_id: string;
  started_at: number;
  ended_at: number | null;
};

export type TodoList = {enabled: boolean; error: string; todos: Todo[]};
