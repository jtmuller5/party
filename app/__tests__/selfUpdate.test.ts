/**
 * Where Party looks for its own updates: the connected server, with its token, and nowhere in
 * the demo. What happens next is tested in updatekit.
 */
import {NativeModules} from 'react-native';

import {saveConnection} from '../src/api/client';
import {updater} from '../src/selfUpdate';

const native = {
  installed: jest.fn(async () => ({build: 1_700_000_000, version: '0.1.0'})),
  latest: jest.fn(async () => JSON.stringify({build: 1_800_000_000, version: '0.2.0', size: 100, sha256: 'abc', notes: 'New'})),
  download: jest.fn(async () => true),
  install: jest.fn(async () => true),
  scheduleBackground: jest.fn(async () => true),
  stopBackground: jest.fn(async () => true),
};

beforeEach(() => {
  jest.clearAllMocks();
  updater.resetForTests();
  NativeModules.Updatekit = native;
});

test('a newer build on the server is offered, and downloaded only on a tap', async () => {
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  await updater.check();
  expect(native.latest).toHaveBeenCalledWith('http://srv:8140/releases/android/latest', 'tok');
  expect(updater.state()).toMatchObject({status: 'available', offered: 1_800_000_000});
  expect(native.download).not.toHaveBeenCalled();
  await updater.install();
  expect(native.download).toHaveBeenCalledWith(
    'http://srv:8140/releases/android/{build}.apk',
    'http://srv:8140/releases/android/{from}-{build}.patch',
    'tok',
    expect.stringContaining('"sha256":"abc"'),
  );
  expect(native.install).toHaveBeenCalledWith(1_800_000_000);
  await updater.check();
  expect(native.latest).toHaveBeenCalledTimes(1);
});

test('the demo never looks', async () => {
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: true});
  await updater.check(true);
  expect(native.latest).not.toHaveBeenCalled();
  expect(native.stopBackground).toHaveBeenCalled(); // and forgets the last server's token
});
