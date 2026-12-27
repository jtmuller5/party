/**
 * A slow line: a page read every few seconds still loads when each answer takes longer than
 * that, is there at once when opened again, and is not downloaded again while unchanged.
 */
import React from 'react';
import {Text} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

import {call, saveConnection} from '../src/api/client';
import {forgetShown, usePolled} from '../src/parties/pieces';

const {act} = ReactTestRenderer;
beforeEach(async () => {
  jest.useFakeTimers();
  forgetShown();
  await saveConnection({url: 'http://party.test', token: 't', demo: false});
});
afterEach(async () => {
  jest.clearAllTimers();
  jest.useRealTimers();
  await saveConnection(null);
});

const pass = (ms: number) =>
  act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });
const shows = (r: ReactTestRenderer.ReactTestRenderer) => r.root.findByType(Text).props.children;

function Page({get, name}: {get: () => Promise<string>; name?: string}) {
  const {data} = usePolled(get, 5000, name);
  return <Text>{data ?? 'loading'}</Text>;
}

test('answers slower than the polling still show, one read at a time', async () => {
  let n = 0;
  let under = 0;
  let most = 0;
  const get = () => {
    const mine = ++n;
    most = Math.max(most, ++under);
    return new Promise<string>(ok => setTimeout(() => (under--, ok(`answer ${mine}`)), 12000));
  };
  let r!: ReactTestRenderer.ReactTestRenderer;
  await act(async () => {
    r = ReactTestRenderer.create(<Page get={get} />);
  });
  await pass(11000);
  expect(shows(r)).toBe('loading');
  await pass(2000);
  expect(shows(r)).toBe('answer 1');
  await pass(16000);
  expect(shows(r)).toBe('answer 2');
  expect(most).toBe(1);
  await act(async () => r.unmount());
});

test('a page opened again starts from what it showed', async () => {
  let r!: ReactTestRenderer.ReactTestRenderer;
  await act(async () => {
    r = ReactTestRenderer.create(<Page name="p" get={async () => 'the party'} />);
  });
  await act(async () => r.unmount());
  await act(async () => {
    r = ReactTestRenderer.create(<Page name="p" get={() => new Promise(() => {})} />);
  });
  expect(shows(r)).toBe('the party');
  await act(async () => r.unmount());
});

test('an unchanged answer is asked for by its tag, and comes from here', async () => {
  const was = globalThis.fetch;
  const sent: (string | undefined)[] = [];
  globalThis.fetch = jest.fn(async (_url: string, init: {headers: Record<string, string>}) => {
    const tag = init.headers['If-None-Match'];
    sent.push(tag);
    return tag
      ? {status: 304, ok: false, text: async () => '', headers: {get: () => null}}
      : {status: 200, ok: true, text: async () => '{"a":1}', headers: {get: () => 'W/"x"'}};
  }) as unknown as typeof fetch;
  try {
    const first = await call('GET', '/parties/p1');
    const second = await call('GET', '/parties/p1');
    expect(second).toEqual({a: 1});
    expect(second).not.toBe(first); // a copy: a page may change its own
    expect(sent).toEqual([undefined, 'W/"x"']);
  } finally {
    globalThis.fetch = was;
  }
});
