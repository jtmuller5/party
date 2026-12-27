/**
 * Opening the app with a server already saved: the projects are asked for only once the
 * saved server is read back, so no "No server set up" shows before the grid.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import React from 'react';
import ReactTestRenderer from 'react-test-renderer';

import App from '../App';
import {currentConnection} from '../src/api/client';
import {partyData} from '../src/store';
import {press, settle, texts} from './helpers';

beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

test('a cold start goes from loading to the app with no error in between', async () => {
  await AsyncStorage.setItem('party.connection', JSON.stringify({url: '', token: '', demo: true}));
  expect(currentConnection()).toBeNull();
  let r!: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<App />);
  });
  expect(partyData().error).toBeNull();
  expect(texts(r)).not.toContain('No server set up');
  await settle();
  expect(partyData().loaded).toBe(true);
  await press(r, 'Projects');
  expect(texts(r)).toContain('Ledger API');
  await ReactTestRenderer.act(async () => r.unmount());
});
