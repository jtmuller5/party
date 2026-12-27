import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import {Dimensions, PixelRatio} from 'react-native';

import {agentStatus, atWork, partiesApi, PartyAgent} from '../src/api/parties';
import {layout, press, settle, startApp, texts, unboundedRowTexts} from './helpers';

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});
beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.restoreAllMocks();
  jest.clearAllTimers();
  jest.useRealTimers();
});

test('a stuck agent is labelled and is not shown as working', () => {
  const agent = {status: 'stuck'} as PartyAgent;
  expect(agentStatus(agent.status)).toBe('Stuck');
  expect(atWork(agent)).toBe(false);
});

test('a long failure reason fits the agent sheet at 340 px and 1.3x text', async () => {
  const get = partiesApi.get;
  jest.spyOn(partiesApi, 'get').mockImplementation(async id => {
    const detail = await get(id);
    return {...detail, agents: detail.agents.map(a => a.id === 'm2' ? {
      ...a, status: 'stuck' as const,
      failure_reason: 'The model context is too full. Start a fresh session and reduce the context before trying the same command again with a much longer explanation.',
    } : a)};
  });
  const r = await startApp();
  try {
    await press(r, 'Parties');
    await press(r, /^Party Make/);
    await press(r, 'Agents');
    await press(r, 'List and bring in');
    await settle();
    await press(r, 'Engineer 1, Stuck');
    expect(texts(r)).toContain('The model context is too full');
    await layout(r, 340);
    expect(unboundedRowTexts(r)).toEqual([]);
  } finally {
    await ReactTestRenderer.act(async () => r.unmount());
  }
});
