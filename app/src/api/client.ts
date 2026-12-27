import AsyncStorage from '@react-native-async-storage/async-storage';
import {useEffect, useState} from 'react';

import type {QuestionAnswers} from 'chatkit';

import {mockDeliverFile, mockFetch} from './mock';
import {watchConnection} from '../notifications';
import {widgetConnection} from '../widget';
import type {
  Agent,
  Card,
  Chat,
  ChatDetail,
  Model,
  ModelInput,
  Upload,
  DirListing,
  Drop,
  Health,
  Message,
  Project,
  ProjectDetail,
  Request,
  Root,
  Settings,
  Suggestion,
  Todo,
  TodoAgent,
  TodoList,
} from './types';

/**
 * Every call Party makes, to one Party server (docs/api.md): JSON over HTTP with a
 * bearer token. The address and token live on this device. DEMO MODE answers from an
 * in-memory party instead (./mock.ts), for screenshots, tests and trying the app
 * without a server.
 */
export type Connection = {url: string; token: string; demo: boolean};

const KEY = 'party.connection';
let conn: Connection | null = null;
const listeners = new Set<(c: Connection | null) => void>();

export async function loadConnection(): Promise<Connection | null> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    conn = raw ? (JSON.parse(raw) as Connection) : null;
  } catch {
    conn = null;
  }
  widgetConnection(conn);
  watchConnection(conn);
  listeners.forEach(l => l(conn));
  return conn;
}

export async function saveConnection(c: Connection | null) {
  conn = c;
  answers.clear();
  if (c) await AsyncStorage.setItem(KEY, JSON.stringify(c));
  else await AsyncStorage.removeItem(KEY);
  widgetConnection(c);
  watchConnection(c);
  listeners.forEach(l => l(c));
}

export const currentConnection = () => conn;

/** The connection, redrawn when Settings changes it. */
export function useConnection(): Connection | null {
  const [c, setC] = useState(conn);
  useEffect(() => {
    listeners.add(setC);
    return () => void listeners.delete(setC);
  }, []);
  return c;
}

/** "http://host:8140", with a scheme and without a trailing slash. */
export function normaliseUrl(url: string): string {
  let u = url.trim().replace(/\/+$/, '');
  if (u && !/^https?:\/\//i.test(u)) u = `http://${u}`;
  return u;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/** One line a person can read: the server's own words when it refused. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) {
    if (/Network request failed|aborted/i.test(e.message)) return 'Cannot reach the server';
    return e.message;
  }
  return String(e);
}

/** The last answer to each GET, by address: sent back as "still this?", an unchanged page is
 * an empty 304 instead of its whole 300 KB again (server/party_server/slim.py). */
const answers = new Map<string, {tag: string; text: string}>();
const ANSWERS_KEPT = 24;

const TIMEOUT_MS = 15000;
/** A model writes the answer to these, and the server may first wait for its gateway to restart. */
const WRITTEN = /\/draft$/;
const WRITTEN_TIMEOUT_MS = 180000;

/** One JSON request to the server, with the token: what every call here (and api/loops.ts) goes through. */
export async function call<T>(method: string, path: string, body?: unknown, over?: Connection): Promise<T> {
  const c = over ?? conn;
  if (!c) throw new ApiError('No server set up', 0);
  // A copy, as from a server: a page compares what it gets with what it had.
  if (c.demo) return mockFetch(method, path, body).then(x => (x === undefined ? x : JSON.parse(JSON.stringify(x)))) as Promise<T>;
  const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), WRITTEN.test(path) ? WRITTEN_TIMEOUT_MS : TIMEOUT_MS) : null;
  try {
    const url = `${c.url}${path}`;
    const had = method === 'GET' ? answers.get(url) : undefined;
    const r = await fetch(url, {
      method,
      headers: {
        Authorization: `Bearer ${c.token}`,
        ...(had ? {'If-None-Match': had.tag} : {}),
        ...(body !== undefined ? {'Content-Type': 'application/json'} : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: ctrl?.signal,
    });
    if (had && r.status === 304) return JSON.parse(had.text) as T;
    const text = await r.text();
    const tag = method === 'GET' && r.ok ? r.headers?.get?.('etag') : null;
    if (tag) {
      answers.delete(url); // to the end of the line: the oldest goes first
      answers.set(url, {tag, text});
      if (answers.size > ANSWERS_KEPT) answers.delete(answers.keys().next().value!);
    }
    if (!r.ok) {
      let why = `Failed (${r.status})`;
      try {
        const d = JSON.parse(text).detail;
        if (d) why = typeof d === 'string' ? d : JSON.stringify(d);
      } catch {}
      if (r.status === 401 || r.status === 403) why = 'The server refused the token';
      throw new ApiError(why, r.status);
    }
    return (text ? JSON.parse(text) : null) as T;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

const enc = encodeURIComponent;

/** A GET whose answer is text, not JSON (a loop database's export), with the token. */
export async function callText(path: string): Promise<string> {
  const c = conn;
  if (!c) throw new ApiError('No server set up', 0);
  if (c.demo) throw new ApiError('Not in the demo', 404);
  const r = await fetch(`${c.url}${path}`, {headers: {Authorization: `Bearer ${c.token}`}});
  const text = await r.text();
  if (!r.ok) throw new ApiError(r.status === 401 || r.status === 403 ? 'The server refused the token' : `Failed (${r.status})`, r.status);
  return text;
}

/** A file picked on this device, as the upload sends it. */
export type PickedFile = {uri: string; name: string; type?: string | null; size?: number | null};

/**
 * Upload [file] to a file drop as multipart `file`, reporting progress (0..1). XHR, not
 * fetch: only XHR reports upload progress in React Native.
 */
function uploadFile(dropId: string, file: PickedFile, onProgress?: (f: number) => void): Promise<Drop> {
  const c = conn;
  if (!c) return Promise.reject(new ApiError('No server set up', 0));
  if (c.demo) return mockDeliverFile(dropId, file, onProgress) as Promise<Drop>;
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${c.url}/drops/${enc(dropId)}/deliver`);
    xhr.setRequestHeader('Authorization', `Bearer ${c.token}`);
    xhr.upload.onprogress = e => {
      if (e.lengthComputable && e.total) onProgress?.(e.loaded / e.total);
    };
    xhr.onload = () => {
      let detail = '';
      try {
        const body = JSON.parse(xhr.responseText);
        if (xhr.status >= 200 && xhr.status < 300) return resolve(body as Drop);
        detail = typeof body.detail === 'string' ? body.detail : '';
      } catch {}
      const why = xhr.status === 401 ? 'The server refused the token' : detail || `Failed (${xhr.status})`;
      reject(new ApiError(why, xhr.status));
    };
    xhr.onerror = () => reject(new ApiError('Cannot reach the server', 0));
    const form = new FormData();
    form.append('file', {uri: file.uri, name: file.name, type: file.type || 'application/octet-stream'} as unknown as Blob);
    xhr.send(form);
  });
}

/** Send one picture or file to the server, to name in a message afterwards. */
function upload(file: {uri: string; name: string; mime?: string}): Promise<Upload> {
  const c = conn;
  if (!c) return Promise.reject(new ApiError('No server set up', 0));
  if (c.demo) return mockFetch('POST', '/uploads', file) as Promise<Upload>;
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${c.url}/uploads`);
    xhr.setRequestHeader('Authorization', `Bearer ${c.token}`);
    xhr.onload = () => {
      let detail = '';
      try {
        const body = JSON.parse(xhr.responseText);
        if (xhr.status >= 200 && xhr.status < 300) return resolve(body as Upload);
        detail = typeof body.detail === 'string' ? body.detail : '';
      } catch {}
      const why = xhr.status === 401 ? 'The server refused the token' : xhr.status === 404 ? 'This server is too old to take pictures and files' : detail || `Failed (${xhr.status})`;
      reject(new ApiError(`${file.name}: ${why}`, xhr.status));
    };
    xhr.onerror = () => reject(new ApiError(`${file.name}: cannot reach the server`, 0));
    const form = new FormData();
    form.append('file', {uri: file.uri, name: file.name, type: file.mime || 'application/octet-stream'} as unknown as Blob);
    xhr.send(form);
  });
}

/** Where an upload is read back from, with the token it needs: a message's picture. */
export function uploadSource(id: string): {uri: string; headers?: Record<string, string>} | null {
  if (!conn || conn.demo) return null;
  return {uri: `${conn.url}/uploads/${enc(id)}`, headers: {Authorization: `Bearer ${conn.token}`}};
}

/** A list, whether the server sends it bare or wrapped as `{key: [...]}`. */
const list = <T,>(key: string) => (r: unknown): T[] =>
  Array.isArray(r) ? (r as T[]) : ((r as Record<string, T[]> | null)?.[key] ?? []);

export const api = {
  health: (over?: Connection) => call<Health>('GET', '/health', undefined, over),

  projects: (archived = false) => call<Project[]>('GET', `/projects${archived ? '?archived=1' : ''}`),
  project: (id: string) => call<ProjectDetail>('GET', `/projects/${enc(id)}`),
  /** `create`: make the folder (a new project); `git` then starts a repository in it. */
  createProject: (p: {name?: string; path: string; kind?: string; color?: string; machine?: string; create?: boolean; git?: boolean}) =>
    call<Project>('POST', '/projects', p),
  updateProject: (id: string, patch: Partial<Pick<Project, 'name' | 'kind' | 'color' | 'pinned' | 'archived' | 'look' | 'icon_path'>>) =>
    call<Project>('PATCH', `/projects/${enc(id)}`, patch),

  icons: (id: string) =>
    call<{icons: {path: string}[]; icon_path: string; shown: string | null}>('GET', `/projects/${enc(id)}/icons`),

  roots: () => call<unknown>('GET', '/roots').then(list<Root>('roots')),
  addRoot: (r: {path: string; depth?: number; mode?: 'git' | 'any'; exclude?: string[]}) => call<Root>('POST', '/roots', r),
  deleteRoot: (id: string) => call<null>('DELETE', `/roots/${enc(id)}`),
  scanRoot: (id: string) => call<Root>('POST', `/roots/${enc(id)}/scan`),
  dirs: (path?: string) => call<DirListing>('GET', `/fs/dirs${path ? `?path=${enc(path)}` : ''}`),
  suggestions: () => call<unknown>('GET', '/projects/suggestions').then(list<Suggestion>('suggestions')),
  dismissSuggestion: (path: string) => call<unknown>('POST', '/projects/suggestions/dismiss', {path}),


  settings: () => call<Settings>('GET', '/settings'),
  updateSettings: (patch: Partial<Settings>) => call<Settings>('PATCH', '/settings', patch),

  models: () => call<unknown>('GET', '/models').then(list<Model>('models')),
  /** Party's own models and the gateway's address (the app reads the gateway's list itself). */
  modelList: () =>
    call<unknown>('GET', '/models').then(r => ({
      models: list<Model>('models')(r),
      gateway: ((r as {gateway?: string} | null)?.gateway ?? '') as string,
    })),
  addModel: (m: ModelInput) => call<Model>('POST', '/models', m),
  updateModel: (id: string, patch: Partial<ModelInput>) => call<Model>('PATCH', `/models/${enc(id)}`, patch),
  deleteModel: (id: string) => call<null>('DELETE', `/models/${enc(id)}`),
  testModel: (m: {base_url?: string; name?: string; api_key?: string; id?: string}) =>
    call<{ok: boolean; detail: string}>('POST', '/models/test', m),

  chats: (projectId?: string) =>
    call<Chat[]>('GET', `/chats?archived=0${projectId ? `&project_id=${enc(projectId)}` : ''}`),
  createChat: (projectId: string, text?: string, model?: string, more: {effort?: string; attachments?: string[]} = {}) =>
    call<Chat>('POST', '/chats', {
      project_id: projectId,
      ...(text ? {text} : {}),
      ...(model ? {model} : {}),
      ...(more.effort ? {effort: more.effort} : {}),
      ...(more.attachments?.length ? {attachments: more.attachments} : {}),
    }),
  upload,
  chat: (id: string, after?: number) =>
    call<ChatDetail>('GET', `/chats/${enc(id)}${after ? `?after=${after}` : ''}`),
  send: (id: string, text: string, attachments: string[] = [], answer?: {answer_to: number; answers: QuestionAnswers}) =>
    call<Message>('POST', `/chats/${enc(id)}/messages`, {text, ...(attachments.length ? {attachments} : {}), ...answer}),
  stop: (id: string) => call<Chat>('POST', `/chats/${enc(id)}/stop`),
  /** A new chat with the conversation up to a message; a rewind archives this one (branch.py). */
  rewind: (id: string, messageId: number) => call<{chat: Chat; draft: string | null}>('POST', `/chats/${enc(id)}/rewind`, {message_id: messageId}),
  fork: (id: string, messageId: number) => call<{chat: Chat; draft: string | null}>('POST', `/chats/${enc(id)}/fork`, {message_id: messageId}),
  /** Resume the chat as a live Remote Control session, for the Claude app. */
  openInClaude: (id: string) => call<{chat: Chat; url: string; already: boolean}>('POST', `/chats/${enc(id)}/open-in-claude`),
  /** End that session and take in what was said there. */
  closeClaude: (id: string) => call<{chat: Chat; imported: number}>('POST', `/chats/${enc(id)}/close-claude`),
  updateChat: (id: string, patch: {title?: string; archived?: boolean; model?: string; effort?: string}) =>
    call<Chat>('PATCH', `/chats/${enc(id)}`, patch),
  deleteChat: (id: string) => call<null>('DELETE', `/chats/${enc(id)}`),

  agents: (projectId?: string) =>
    call<{agents: Agent[]}>('GET', `/agents${projectId ? `?project_id=${enc(projectId)}` : ''}`).then(r => r.agents),
  forgetAgent: (sessionId: string) => call<null>('DELETE', `/agents/${enc(sessionId)}`),

  answerRequest: (projectId: string, id: string, answers: Record<string, unknown>, note?: string) =>
    call<Request>('POST', `/projects/${enc(projectId)}/requests/${enc(id)}/answer`, {answers, ...(note ? {note} : {})}),
  dismissRequest: (projectId: string, id: string) =>
    call<Request>('POST', `/projects/${enc(projectId)}/requests/${enc(id)}/dismiss`),
  /** Hide it until the start of [until], a day as YYYY-MM-DD. */
  deferRequest: (projectId: string, id: string, until: string) =>
    call<Request>('POST', `/projects/${enc(projectId)}/requests/${enc(id)}/defer`, {until}),
  undeferRequest: (projectId: string, id: string) =>
    call<Request>('POST', `/projects/${enc(projectId)}/requests/${enc(id)}/undefer`),
  /** What your agent loops left you, all or one project's (docs/api.md, Todos). */
  todos: (projectId?: string) => call<TodoList>('GET', `/todos${projectId ? `?project_id=${enc(projectId)}` : ''}`),
  setTodo: (id: string, body: {done?: boolean; answer?: string}) => call<Todo>('PATCH', `/todos/${enc(id)}`, body),
  addTodo: (projectId: string, text: string) => call<Todo>('POST', '/todos', {project_id: projectId, text}),
  deleteTodo: (id: string) => call<{deleted: string}>('DELETE', `/todos/${enc(id)}`),
  /** Hand it to an agent: a chat in its project does it (again, after needs you or failed). */
  todoAgent: (id: string) => call<TodoAgent>('POST', `/todos/${enc(id)}/agent`),
  /** Waiting drops; `loose` keeps only those in no project (the Units screen's sheet). */
  drops: (opts: {status?: string; loose?: boolean} = {}) =>
    call<Drop[]>('GET', `/drops?status=${enc(opts.status ?? 'waiting')}${opts.loose ? '&loose=1' : ''}`),
  deliverText: (id: string, value: string) => call<Drop>('POST', `/drops/${enc(id)}/deliver`, {value}),
  deliverFile: uploadFile,
  dismissDrop: (id: string) => call<Drop>('POST', `/drops/${enc(id)}/dismiss`),
  dismiss: (cardId: number) => call<Card>('POST', `/cards/${cardId}/dismiss`),
  done: (cardId: number) => call<Card>('POST', `/cards/${cardId}/done`),
  secret: (cardId: number) => call<{values: Record<string, string>}>('GET', `/cards/${cardId}/secret`),
};
