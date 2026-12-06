import AsyncStorage from '@react-native-async-storage/async-storage';
import {useEffect, useState} from 'react';

/**
 * When each project's page was last opened on this device, for the unit's mail bubble:
 * something happened in it (a reply, an agent heard from) since you last looked. A
 * project never opened here counts as seen when it is first shown, so a fresh install
 * is not a screen of bubbles.
 */
const KEY = 'party.seen';
let seen: Record<string, number> = {};
let started = false;
let ready = false;
const subs = new Set<(s: Record<string, number>) => void>();

async function load() {
  if (started) return;
  started = true;
  try {
    const raw = await AsyncStorage.getItem(KEY);
    if (raw) seen = {...JSON.parse(raw), ...seen};
  } catch {}
  ready = true;
  subs.forEach(s => s(seen));
}

function save() {
  AsyncStorage.setItem(KEY, JSON.stringify(seen)).catch(() => {});
  subs.forEach(s => s({...seen}));
}

export function markSeen(projectId: string, at = Date.now() / 1000) {
  seen = {...seen, [projectId]: at};
  save();
}

/** Projects not yet in the map count as seen now. */
export function adoptProjects(ids: string[], at = Date.now() / 1000) {
  if (!ready) return;
  const missing = ids.filter(id => seen[id] == null);
  if (!missing.length) return;
  seen = {...seen};
  for (const id of missing) seen[id] = at;
  save();
}

export function useSeen(): Record<string, number> {
  const [s, setS] = useState(seen);
  useEffect(() => {
    subs.add(setS);
    load();
    return () => void subs.delete(setS);
  }, []);
  return s;
}
