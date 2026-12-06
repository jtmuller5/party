/**
 * The updater against a fake server and a fake native module: a newer build is offered,
 * not fetched; Update downloads it with the token and its sha256, then installs; the
 * same or an older build is left alone; a 404 means nothing is published.
 */
import {saveConnection} from '../src/api/client';
import {checkForUpdate, installUpdate, setNativeForTests, updateState} from '../src/selfUpdate';

const native = {
  versionCode: jest.fn(async () => 1_700_000_000),
  versionName: jest.fn(async () => '0.1.0'),
  download: jest.fn(async () => true),
  install: jest.fn(async () => true),
};
let latest: {status: number; body: unknown};

beforeEach(async () => {
  jest.clearAllMocks();
  setNativeForTests(native);
  await saveConnection({url: 'http://srv:8140', token: 'tok', demo: false});
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    expect(url).toBe('http://srv:8140/releases/android/latest');
    expect(init.headers.Authorization).toBe('Bearer tok');
    return {ok: latest.status === 200, status: latest.status, text: async () => JSON.stringify(latest.body)};
  });
});

test('a newer build is offered, then downloaded with its sha256 and installed', async () => {
  latest = {status: 200, body: {build: 1_800_000_000, version: '0.2.0', size: 100, sha256: 'abc', notes: 'New'}};
  await checkForUpdate(true);
  expect(updateState().status).toBe('available');
  expect(updateState().installed).toBe(1_700_000_000);
  expect(native.download).not.toHaveBeenCalled();
  await installUpdate();
  expect(native.download).toHaveBeenCalledWith('http://srv:8140/releases/android/1800000000.apk', 'tok', 'abc');
  expect(native.install).toHaveBeenCalled();
  expect(updateState().status).toBe('installing');
});

test('the same build is current; a 404 is nothing published; checks are throttled', async () => {
  latest = {status: 200, body: {build: 1_700_000_000, sha256: 'x'}};
  await checkForUpdate(true);
  expect(updateState().status).toBe('current');
  latest = {status: 404, body: {detail: 'none'}};
  await checkForUpdate(true);
  expect(updateState().status).toBe('current');
  expect(updateState().latest).toBeNull();
  const calls = (globalThis.fetch as jest.Mock).mock.calls.length;
  await checkForUpdate();
  expect((globalThis.fetch as jest.Mock).mock.calls.length).toBe(calls);
});

test('a bad download says so and installs nothing', async () => {
  latest = {status: 200, body: {build: 1_800_000_000, sha256: 'abc'}};
  await checkForUpdate(true);
  native.download.mockRejectedValueOnce(new Error('The download did not match its checksum'));
  await installUpdate();
  expect(updateState().status).toBe('error');
  expect(updateState().error).toContain('checksum');
  expect(native.install).not.toHaveBeenCalled();
});
