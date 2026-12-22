import {useEffect, useState} from 'react';
import {AppState} from 'react-native';

import {api, currentConnection, errorText} from './api/client';
import type {Model, Project, Settings} from './api/types';
import {widgetProjects} from './widget';

/**
 * What every screen reads: the projects and the server's settings, fetched together and
 * shared, so the units, the chat list and a project page agree. Polled every few
 * seconds while anything shows it and the app is in front. (A project's requests,
 * sessions and secrets are its page's own poll.)
 */
export type PartyData = {
  projects: Project[];
  settings: Settings;
  /** What a chat can run on: Claude Code's own, then the user's. */
  models: Model[];
  /** The LLM gateway the server uses: its list is every app's model list (chatkit). */
  gateway: string;
  /** Waiting drops in no project ("loose"): the Units screen's drops sheet. */
  loaded: boolean;
  error: string | null;
};

const EMPTY: PartyData = {
  projects: [],
  settings: {default_project: '', chat_model: ''},
  models: [],
  gateway: '',
  loaded: false,
  error: null,
};

let data: PartyData = EMPTY;
const subs = new Set<(d: PartyData) => void>();
let timer: ReturnType<typeof setInterval> | null = null;
let inFlight: Promise<void> | null = null;
const POLL_MS = 6000;

function set(next: Partial<PartyData>) {
  data = {...data, ...next};
  subs.forEach(s => s(data));
}

export const partyData = () => data;

/** Fetch everything now. Keeps what shows when a poll fails. */
export function refresh(): Promise<void> {
  if (inFlight) return inFlight;
  // The app's root reads this data before the saved server is loaded: nothing to ask yet,
  // and not an error. The first screen asks again once there is one.
  if (!currentConnection()) return Promise.resolve();
  inFlight = (async () => {
    try {
      const [projects, settings, models] = await Promise.all([
        api.projects(),
        api.settings(),
        // A server from before drops has no /drops: none, not an error.
        // A server from before models has no /models: none, not an error.
        api.modelList().catch(() => ({models: data.models, gateway: data.gateway})),
      ]);
      set({projects, settings, models: models.models, gateway: models.gateway, loaded: true, error: null});
      widgetProjects(projects);
    } catch (e) {
      set({error: errorText(e), loaded: data.loaded});
    } finally {
      inFlight = null;
    }
  })();
  return inFlight;
}

/** Forget everything (a new server). */
export function resetData() {
  data = EMPTY;
  subs.forEach(s => s(data));
}

/** Change one project here at once; the next poll brings the server's copy. */
export function patchLocalProject(id: string, patch: Partial<Project>) {
  set({projects: data.projects.map(p => (p.id === id ? {...p, ...patch} : p))});
}

export function patchLocalSettings(patch: Partial<Settings>) {
  set({settings: {...data.settings, ...patch}});
}

function startPolling() {
  if (timer) return;
  timer = setInterval(() => {
    if (AppState.currentState === 'active' || AppState.currentState == null) refresh();
  }, POLL_MS);
}

function stopPolling() {
  if (timer) clearInterval(timer);
  timer = null;
}

export function usePartyData(): PartyData {
  const [d, setD] = useState(data);
  useEffect(() => {
    subs.add(setD);
    setD(data);
    if (!data.loaded) refresh();
    startPolling();
    const app = AppState.addEventListener('change', s => {
      if (s === 'active') refresh();
    });
    return () => {
      subs.delete(setD);
      app.remove();
      if (!subs.size) stopPolling();
    };
  }, []);
  return d;
}
