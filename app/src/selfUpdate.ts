import {createUpdater} from 'updatekit';

import {currentConnection} from './api/client';

/**
 * PARTY UPDATES ITSELF from the server it is connected to, with that server's token
 * (`/releases/android/...`, published by app/ship.sh). On launch and on return to the
 * foreground, at most every ten minutes, it looks for a newer build. One is OFFERED, not
 * fetched: the Update bar downloads and installs it. Closed, the app fetches it, so the bar only
 * has to install it. How is in the updatekit package, shared
 * with other apps. Android only.
 */
export const updater = createUpdater({
  source: () => {
    const conn = currentConnection();
    if (!conn || conn.demo) return null;
    const releases = `${conn.url}/releases/android`;
    return {
      latest: `${releases}/latest`,
      apk: `${releases}/{build}.apk`,
      patch: `${releases}/{from}-{build}.patch`,
      token: conn.token,
    };
  },
  download: 'ask',
  throttleMs: 10 * 60 * 1000,
  background: 'download',
});
