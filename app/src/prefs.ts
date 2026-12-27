import AsyncStorage from '@react-native-async-storage/async-storage';
import {useEffect, useState} from 'react';

/**
 * A choice kept on this device (a list's filters and sort), read once and written on
 * every change. Starts at [initial] until the stored value has been read.
 */
export function usePref<T>(key: string, initial: T): [T, (v: T) => void, boolean] {
  const [value, setValue] = useState<T>(initial);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    AsyncStorage.getItem(key)
      .then(raw => {
        if (raw == null) return;
        const got = JSON.parse(raw);
        // An object is merged over [initial] (a filter that gained a field); anything else
        // (a word, a switch) is taken as it is: spreading the string 'projects' gave
        // {0: 'p', 1: 'r', ...} and left the wide layout on a spinner (2026-12-04).
        const isObject = (v: unknown) => !!v && typeof v === 'object' && !Array.isArray(v);
        if (isObject(initial)) {
          if (isObject(got)) setValue({...(initial as object), ...got} as T);
        } else if (typeof got === typeof initial) {
          // Not a word or switch of the wrong kind: one saved mangled stays unread.
          setValue(got as T);
        }
      })
      .catch(() => {})
      .finally(() => setReady(true));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const set = (v: T) => {
    setValue(v);
    AsyncStorage.setItem(key, JSON.stringify(v)).catch(() => {});
  };
  return [value, set, ready];
}

const session = new Map<string, unknown>();
/** Forget every [useSession] value, as a fresh start of the app does. For the tests. */
export const resetSession = () => session.clear();

/**
 * A choice kept while the app runs and forgotten when it closes: folding the phone swaps the
 * whole layout, and the place you were in must not go with it.
 */
export function useSession<T>(key: string, initial: T): [T, (v: T) => void] {
  const [value, setValue] = useState<T>(() => (session.has(key) ? (session.get(key) as T) : initial));
  const set = (v: T) => {
    session.set(key, v);
    setValue(v);
  };
  return [value, set];
}
