/**
 * Swipe a chat left for Archive and Delete (2026-12-06). The renderer has no
 * gestures, so the buttons are pressed directly: Archive at once, Delete only on a
 * second tap. And the uncovered buttons fit a 340 px phone at 1.3x text.
 */
import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import {Dimensions, PixelRatio} from 'react-native';

import {api} from '../src/api/client';
import type {Chat} from '../src/api/types';
import {ChatRow} from '../src/components/ChatRow';
import {press, settle, texts, unboundedRowTexts} from './helpers';

const chat = {
  id: 'c1',
  project_id: 'p1',
  title: 'A chat with a long title that goes on and on past the edge of the phone',
  last_text: 'The reply',
  updated_at: Date.now() / 1000,
  busy: false,
  error: '',
  archived: false,
} as unknown as Chat;

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});

async function row() {
  const changed = jest.fn();
  let r!: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<ChatRow chat={chat} showProject onPress={() => {}} onChanged={changed} />);
  });
  await settle();
  return {r, changed};
}

test('swiping uncovers Archive and Delete, and Archive archives', async () => {
  const update = jest.spyOn(api, 'updateChat').mockResolvedValue(chat);
  const {r, changed} = await row();
  expect(texts(r).split('|')).toEqual(expect.arrayContaining(['Archive', 'Delete']));
  await press(r, 'Archive');
  expect(update).toHaveBeenCalledWith('c1', {archived: true});
  expect(changed).toHaveBeenCalled();
});

test('Delete asks once more before deleting', async () => {
  const del = jest.spyOn(api, 'deleteChat').mockResolvedValue(null);
  const {r} = await row();
  await press(r, 'Delete');
  expect(del).not.toHaveBeenCalled();
  expect(texts(r).split('|')).toContain('Sure?');
  await press(r, 'Delete: tap again');
  expect(del).toHaveBeenCalledWith('c1');
});

test('nothing in the row runs off a narrow phone', async () => {
  const {r} = await row();
  expect(unboundedRowTexts(r)).toEqual([]);
});
