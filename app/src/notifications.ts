import {useCallback, useEffect, useState} from 'react';
import {AppState, NativeModules, PermissionsAndroid, Platform} from 'react-native';

import type {Connection} from './api/client';

/**
 * NOTIFICATIONS ON THE PHONE (2026-12-27). The watcher is native (android/.../notify/): it
 * holds one connection to the server and shows what comes, with the app closed too. Here: which
 * server, the permission, and starting it. Elsewhere there is no module and this does nothing.
 */
type State = {allowed: boolean; /** Android leaves it its connection while the phone sleeps. */ awake: boolean};
type Native = {
  connect: (url: string | null, token: string | null) => void;
  start: () => Promise<boolean>;
  state: () => Promise<State>;
  openSettings: () => void;
  askAwake: () => void;
};
const native = (): Native | undefined => NativeModules.PartyWatcher;

/** The server the app is on; the demo has none. */
export function watchConnection(c: Connection | null) {
  if (c && !c.demo) native()?.connect(c.url, c.token);
  else native()?.connect(null, null);
}

/** [ask] for the permission first (Android 13 and later), or start only if it is there. */
export async function startWatcher(ask: boolean): Promise<void> {
  const watcher = native();
  if (!watcher) return;
  try {
    if (ask && Number(Platform.Version) >= 33) await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
    await watcher.start();
  } catch {
    // Without it the notifications are still under the bell.
  }
}

/** Ask once on launch; each time the app comes forward see that it runs, in case Android ended it. */
export function useWatcher(c: Connection | null) {
  // Another server stops the watcher, so it is started again for that one.
  const on = c && !c.demo ? `${c.url} ${c.token}` : null;
  useEffect(() => {
    if (!on) return;
    startWatcher(true);
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') startWatcher(false);
    });
    return () => sub.remove();
  }, [on]);
}

/** For Settings; null where there is no watcher. Read again when you come back from Android's pages. */
export function useNotifyState(): (State & {openSettings: () => void; askAwake: () => void}) | null {
  const [state, setState] = useState<State | null>(null);
  const read = useCallback(() => {
    native()
      ?.state()
      .then(setState)
      .catch(() => {});
  }, []);
  useEffect(() => {
    read();
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') read();
    });
    return () => sub.remove();
  }, [read]);
  return state && {...state, openSettings: () => native()?.openSettings(), askAwake: () => native()?.askAwake()};
}
