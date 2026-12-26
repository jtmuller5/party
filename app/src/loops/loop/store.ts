import {useMemo, useSyncExternalStore} from 'react';
import {Alert} from 'react-native';

import {errorText, LoopDetail, loopsApi, ModelInfo} from '../../api/loops';
import {useChoices} from '../../screens/ModelsScreen';
import {usePartyData} from '../../store';

/**
 * ONE LOOP'S SETTINGS, shared by the menu and each setting's page (Gus's
 * LoopSettingsController), so a change made on one page shows on the menu the moment
 * you come back. The pages are pushed onto the nav stack, which does not re-render them
 * with the menu, so they subscribe to this store instead of taking props.
 */
export type LoopState = {loop: LoopDetail | null; saving: boolean; error: string | null};

export type LoopStore = {
  id: string;
  get: () => LoopState;
  subscribe: (f: () => void) => () => void;
  load: () => Promise<void>;
  /** PATCH the loop; the server's reason in an alert if it fails. */
  save: (body: Record<string, unknown>) => Promise<boolean>;
  /** Run [f] and keep what it answers (a session reset, a run). */
  apply: (f: () => Promise<LoopDetail>) => Promise<boolean>;
};

export function createLoopStore(id: string, initial?: LoopDetail | null): LoopStore {
  let state: LoopState = {loop: initial ?? null, saving: false, error: null};
  const subs = new Set<() => void>();
  const set = (patch: Partial<LoopState>) => {
    state = {...state, ...patch};
    subs.forEach(f => f());
  };
  const apply = async (f: () => Promise<LoopDetail>) => {
    set({saving: true});
    try {
      set({loop: await f(), saving: false, error: null});
      return true;
    } catch (e) {
      set({saving: false});
      Alert.alert('Could not save', errorText(e));
      return false;
    }
  };
  return {
    id,
    get: () => state,
    subscribe: f => {
      subs.add(f);
      return () => subs.delete(f);
    },
    load: async () => {
      try {
        set({loop: await loopsApi.get(id), error: null});
      } catch (e) {
        set({error: errorText(e)});
      }
    },
    save: body => apply(() => loopsApi.set(id, body)),
    apply,
  };
}

export function useLoopState(store: LoopStore): LoopState {
  return useSyncExternalStore(store.subscribe, store.get, store.get);
}

/**
 * The models a loop can run on: Party's own list (Settings, Models), the one a chat's
 * model chip offers, since a run is a Party chat. Loopland read its own GET /models.
 */
export function useModels(): ModelInfo[] | null {
  const {choices} = useChoices();
  const {models} = usePartyData();
  return useMemo(() => {
    const size = new Map(models.map(m => [m.id.replace(/^gw:/, ''), m.context]));
    return choices.map(c => ({id: c.id, label: c.label, short: c.short, unavailable: c.unavailable, context: size.get(c.id.replace(/^gw:/, ''))}));
  }, [choices, models]);
}

/** The models to offer: those not hidden that can be used now, plus [current], which says so when it is off. */
export function modelOptions(models: ModelInfo[] | null, current: string) {
  const list = (models ?? []).filter(m => (m.enabled !== false && !m.unavailable) || m.id === current);
  if (current && !list.some(m => m.id === current)) list.unshift({id: current, label: current});
  // First, as a chat's model chip offers it: whatever chats run on.
  return [{value: '', label: 'Default (as chats)'}, ...list.filter(m => m.id).map(m => ({value: m.id, label: m.unavailable ? `${m.label} · off now` : m.label}))];
}
