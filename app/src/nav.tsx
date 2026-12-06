import React, {createContext, useCallback, useContext, useEffect, useState} from 'react';
import {BackHandler, View} from 'react-native';

/**
 * Party's navigation (Loopland's): a stack of pages over the tabs. Hand-rolled rather than a
 * navigation library because the app also builds for macOS, and the usual libraries'
 * native parts do not all follow it there. The Android back button pops a page.
 */
type Page = {key: string; render: () => React.ReactElement};

type Nav = {
  push: (key: string, render: () => React.ReactElement) => void;
  pop: () => void;
  depth: number;
};

const NavContext = createContext<Nav>({push: () => {}, pop: () => {}, depth: 0});

export const useNav = () => useContext(NavContext);

export function Navigator({root}: {root: React.ReactElement}) {
  const [stack, setStack] = useState<Page[]>([]);
  const push = useCallback(
    (key: string, render: () => React.ReactElement) =>
      setStack(s => [...s, {key: `${key}-${Date.now()}`, render}]),
    [],
  );
  const pop = useCallback(() => setStack(s => s.slice(0, -1)), []);

  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      if (stack.length === 0) return false;
      pop();
      return true;
    });
    return () => sub.remove();
  }, [stack.length, pop]);

  return (
    <NavContext.Provider value={{push, pop, depth: stack.length}}>
      {/* The tabs stay mounted under a page, so a list keeps its place. */}
      <View style={{flex: 1, display: stack.length ? 'none' : 'flex'}}>{root}</View>
      {stack.map((p, i) => (
        <View key={p.key} style={{flex: 1, display: i === stack.length - 1 ? 'flex' : 'none'}}>
          {p.render()}
        </View>
      ))}
    </NavContext.Provider>
  );
}
