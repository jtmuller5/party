import AsyncStorage from '@react-native-async-storage/async-storage';
import React from 'react';
import {act, create} from 'react-test-renderer';

import {usePref} from '../src/prefs';

function Show<T>({k, initial, out}: {k: string; initial: T; out: {v?: T}}) {
  const [v] = usePref<T>(k, initial);
  out.v = v;
  return null;
}

test('a saved word or switch comes back as it was; an object is merged over the default', async () => {
  await AsyncStorage.setItem('t.word', JSON.stringify('chats'));
  await AsyncStorage.setItem('t.switch', JSON.stringify(false));
  await AsyncStorage.setItem('t.obj', JSON.stringify({a: 2}));
  await AsyncStorage.setItem('t.mangled', JSON.stringify({0: 'p', 1: 'r'}));
  const word: {v?: string} = {};
  const sw: {v?: boolean} = {};
  const obj: {v?: {a: number; b: number}} = {};
  const mangled: {v?: string} = {};
  await act(async () => {
    create(
      <>
        <Show k="t.word" initial="projects" out={word} />
        <Show k="t.switch" initial={true} out={sw} />
        <Show k="t.obj" initial={{a: 1, b: 1}} out={obj} />
        <Show k="t.mangled" initial="projects" out={mangled} />
      </>,
    );
  });
  expect(word.v).toBe('chats');
  expect(sw.v).toBe(false);
  expect(obj.v).toEqual({a: 2, b: 1});
  expect(mangled.v).toBe('projects');
});
