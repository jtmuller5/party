import React from 'react';
import {NativeModules, PermissionsAndroid, Platform} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

import {useWatcher, watchConnection} from '../src/notifications';
import SettingsScreen from '../src/screens/SettingsScreen';
import {press, texts} from './helpers';

jest.useFakeTimers();

const native = (allowed: boolean, awake: boolean) => ({
  connect: jest.fn(),
  start: jest.fn(async () => true),
  state: jest.fn(async () => ({allowed, awake})),
  openSettings: jest.fn(),
  askAwake: jest.fn(),
});

afterEach(() => {
  delete NativeModules.PartyWatcher;
});

function Watch({url, demo}: {url: string; demo: boolean}) {
  useWatcher({url, token: 't', demo});
  return null;
}

test('it watches the server the app is on, asks once, and starts again for another server', async () => {
  const w = (NativeModules.PartyWatcher = native(true, true));
  const os = jest.replaceProperty(Platform, 'OS', 'android');
  Object.defineProperty(Platform, 'Version', {configurable: true, get: () => 34});
  const ask = jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue('granted');
  watchConnection({url: 'http://x', token: 't', demo: false});
  expect(w.connect).toHaveBeenLastCalledWith('http://x', 't');
  watchConnection({url: '', token: '', demo: true});
  expect(w.connect).toHaveBeenLastCalledWith(null, null);
  let r!: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<Watch url="http://x" demo />);
  });
  expect(w.start).not.toHaveBeenCalled();
  await ReactTestRenderer.act(async () => r.update(<Watch url="http://x" demo={false} />));
  expect(ask).toHaveBeenCalledTimes(1);
  expect(w.start).toHaveBeenCalledTimes(1);
  await ReactTestRenderer.act(async () => r.update(<Watch url="http://y" demo={false} />));
  expect(w.start).toHaveBeenCalledTimes(2);
  await ReactTestRenderer.act(async () => r.unmount());
  os.restore();
});

test('Settings says when Android blocks them, and leads to its pages', async () => {
  const w = (NativeModules.PartyWatcher = native(false, false));
  let r!: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<SettingsScreen />);
  });
  expect(texts(r)).toContain('Android blocks them now');
  await press(r, 'Turn on notifications');
  expect(w.openSettings).toHaveBeenCalled();
  await press(r, 'Let it run while the phone sleeps');
  expect(w.askAwake).toHaveBeenCalled();
  await ReactTestRenderer.act(async () => r.unmount());
});
