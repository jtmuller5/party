import {Alert, Linking} from 'react-native';

import {currentConnection, errorText} from '../api/client';
import {Competition, competitionsApi} from '../api/competitions';
import {toast} from '../components/Toast';

/**
 * Per-competitor actions that ask first: the board rows' long-press menu and the competitor
 * page share them (2026-12-06).
 */
export function confirmBail(projectId: string, slug: string, round: number, label: string, done?: (fresh?: Competition) => void) {
  Alert.alert(`Stop ${label}'s build now?`, 'Its work so far is handed in and judged. It is not a disqualification.', [
    {text: 'Cancel', style: 'cancel'},
    {
      text: 'Stop it',
      style: 'destructive',
      onPress: async () => {
        try {
          await competitionsApi.bail(projectId, slug, round, label);
          toast(`Stopping ${label}…`);
          done?.();
        } catch (e) {
          Alert.alert('Party', errorText(e));
        }
      },
    },
  ]);
}

/** Out of a bracket for good, after a yes. */
export function confirmDisqualify(projectId: string, slug: string, label: string, done?: (fresh?: Competition) => void) {
  Alert.alert(
    `Disqualify ${label} for good?`,
    "If it is still in this season, its opponent wins their match. It won't play any later season. Results so far stay. You can't undo this.",
    [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Disqualify',
        style: 'destructive',
        onPress: async () => {
          try {
            const got = await competitionsApi.disqualify(projectId, slug, label);
            toast(`${label} is disqualified`);
            done?.(got.competition);
          } catch (e) {
            Alert.alert('Party', errorText(e));
          }
        },
      },
    ],
  );
}

/** End competition, after a yes: everything stops now, and it is marked finished. */
export function confirmEnd(projectId: string, slug: string, end: () => void) {
  Alert.alert('End now?', 'Builds in progress are stopped and not judged; everything judged so far is kept.', [
    {text: 'Cancel', style: 'cancel'},
    {text: 'End competition', style: 'destructive', onPress: end},
  ]);
}

export function confirmStartFrom(projectId: string, slug: string, label: string, done?: (fresh?: Competition) => void) {
  Alert.alert(
    `Everyone starts next round from ${label}?`,
    `Before the next round, every other competitor's branch is reset to ${label}'s code. Each one's own work is kept as a tag (compete/<slug>/<label>/r<N>-own), so nothing is lost. You can undo it from the board until the round starts.`,
    [
      {text: 'Cancel', style: 'cancel'},
      {
        text: `Start from ${label}`,
        onPress: async () => {
          try {
            const got = await competitionsApi.startFrom(projectId, slug, label);
            toast(`Round ${got.round} starts everyone from ${label}`);
            done?.(got.competition);
          } catch (e) {
            Alert.alert('Party', errorText(e));
          }
        },
      },
    ],
  );
}

export async function setBenched(projectId: string, slug: string, label: string, benched: boolean, done?: (fresh?: Competition) => void) {
  try {
    const got = await competitionsApi.configure(projectId, slug, label, {benched});
    toast(benched ? `${label} sits out from round ${got.from}` : `${label} is back from round ${got.from}`);
    done?.(got.competition);
  } catch (e) {
    Alert.alert('Party', errorText(e));
  }
}

/** Zip a competition's archived traces (or a round's, or one competitor's) and open the
 * link in the browser, which downloads it. The link needs no token and lives 30 minutes. */
export async function downloadTraces(projectId: string, slug: string, round?: number, label?: string) {
  try {
    const got = await competitionsApi.traces(projectId, slug, round, label);
    const conn = currentConnection();
    toast(`${got.name}: ${(got.size / 1048576).toFixed(1)} MB`);
    if (conn && !conn.demo) await Linking.openURL(`${conn.url}${got.url}`);
  } catch (e) {
    Alert.alert('Party', errorText(e));
  }
}
