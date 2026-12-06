import {useEffect, useState} from 'react';
import {AppState, DeviceEventEmitter, NativeModules, Platform} from 'react-native';

import {ApiError, api, currentConnection, errorText} from './api/client';

/**
 * PARTY UPDATES ITSELF, like Gus and Loopland. On launch and on return to the foreground
 * (at most every ten minutes) it asks the server for the newest Android build
 * (`GET /releases/android/latest`, published by app/ship.sh). The build number is the
 * APK's versionCode, the Unix time it was built. A newer one is OFFERED, not fetched: the
 * Update bar downloads it with progress, the native side checks its sha256, and the
 * package installer takes it from there. Android only.
 */
export type Release = {build: number; version?: string; size?: number; sha256: string; notes?: string; published_at?: number};

export type UpdateState = {
  status: 'idle' | 'checking' | 'current' | 'available' | 'downloading' | 'installing' | 'error';
  latest: Release | null;
  /** 0..1 while downloading, null when the size is unknown. */
  progress: number | null;
  error: string | null;
  /** The installed build (versionCode), once known. */
  installed: number | null;
  version: string;
  /** The build the person said Later to. */
  dismissed: number | null;
};

type Native = {
  versionCode(): Promise<number>;
  versionName(): Promise<string>;
  download(url: string, token: string, sha256: string): Promise<boolean>;
  install(): Promise<boolean>;
};

let native: Native | undefined = Platform.OS === 'android' ? NativeModules.SelfUpdate : undefined;

/** For tests: stand in for the native module. */
export function setNativeForTests(n: Native | undefined) {
  native = n;
  state = {...INITIAL};
  lastCheck = 0;
}

const INITIAL: UpdateState = {
  status: 'idle',
  latest: null,
  progress: null,
  error: null,
  installed: null,
  version: '',
  dismissed: null,
};
let state: UpdateState = {...INITIAL};
let lastCheck = 0;
const THROTTLE_MS = 10 * 60 * 1000;
const subs = new Set<(s: UpdateState) => void>();

function set(patch: Partial<UpdateState>) {
  state = {...state, ...patch};
  subs.forEach(s => s(state));
}

export const updateState = () => state;

/** The installed build and version, for Settings; asked of Android once. */
async function loadInstalled() {
  if (!native || state.installed != null) return;
  try {
    set({installed: await native.versionCode(), version: await native.versionName().catch(() => '')});
  } catch {}
}

/** Ask the server for its newest build. [force] skips the ten-minute throttle. */
export async function checkForUpdate(force = false): Promise<UpdateState> {
  if (!native) return state;
  await loadInstalled();
  const conn = currentConnection();
  if (!conn || conn.demo) return state;
  if (state.status === 'checking' || state.status === 'downloading' || state.status === 'installing') return state;
  if (!force && Date.now() - lastCheck < THROTTLE_MS) return state;
  lastCheck = Date.now();
  set({status: 'checking', error: null});
  try {
    const latest = await api.latestRelease();
    if (!latest || !(latest.build > (state.installed ?? 0))) {
      set({status: 'current', latest});
    } else {
      set({status: 'available', latest});
    }
  } catch (e) {
    // 404: nothing published. Off the network: quietly try again next time.
    if (e instanceof ApiError && e.status === 404) set({status: 'current', latest: null});
    else set({status: force ? 'error' : 'idle', error: errorText(e)});
  }
  return state;
}

/** Download the offered build, check it, and hand it to the package installer. */
export async function installUpdate(): Promise<void> {
  const conn = currentConnection();
  const latest = state.latest;
  if (!native || !conn || !latest) return;
  set({status: 'downloading', progress: latest.size ? 0 : null, error: null});
  const sub = DeviceEventEmitter.addListener('SelfUpdateProgress', (e: {done: number; total: number}) => {
    const total = e.total > 0 ? e.total : latest.size ?? 0;
    set({progress: total > 0 ? Math.min(1, e.done / total) : null});
  });
  try {
    await native.download(`${conn.url}/releases/android/${latest.build}.apk`, conn.token, latest.sha256 ?? '');
    set({status: 'installing', progress: 1});
    await native.install();
  } catch (e) {
    set({status: 'error', error: errorText(e)});
  } finally {
    sub.remove();
  }
}

export function dismissUpdate() {
  set({dismissed: state.latest?.build ?? null});
}

/** The update state; checks on launch and on resume, throttled. */
export function useUpdate(): UpdateState {
  const [s, setS] = useState(state);
  useEffect(() => {
    subs.add(setS);
    checkForUpdate();
    const app = AppState.addEventListener('change', a => {
      if (a === 'active') checkForUpdate();
    });
    return () => {
      subs.delete(setS);
      app.remove();
    };
  }, []);
  return s;
}
