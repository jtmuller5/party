import {Alert} from 'react-native';

import {errorText} from '../api/client';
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
