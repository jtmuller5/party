/**
 * THE NARROW, LARGE-TEXT CHECK (app-design: nothing overflows at 340 px wide with text at
 * 1.3x). The test renderer does no layout, so this checks what can be checked here: the
 * screens render at 340 px with the font scaled, the grid makes columns a stone block
 * fits in, and no text sits in a row without being told how to end. The real look at
 * that size is a device run (README: `adb shell wm density`).
 */
import ReactTestRenderer from 'react-test-renderer';
import {Dimensions, PixelRatio} from 'react-native';

import {columnsFor} from '../src/units/UnitsGrid';
import {layout, press, settle, startApp, texts, unboundedRowTexts} from './helpers';

beforeAll(() => {
  jest.spyOn(Dimensions, 'get').mockReturnValue({width: 340, height: 760, scale: 2.625, fontScale: 1.3});
  jest.spyOn(PixelRatio, 'getFontScale').mockReturnValue(1.3);
});
beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

test('four icons across on a phone, narrow or not, and the icon fits its column', () => {
  expect(columnsFor(340)).toBe(4);
  expect(columnsFor(412)).toBe(4);
  expect(columnsFor(720)).toBe(7);
  const tile = (340 - 20 - 4 * 3) / 4;
  expect(tile).toBeGreaterThan(60 + 14); // the 60 px icon and the badges on its corners
});

test('the level sits on a plate, and the name has the label to itself', async () => {
  const r = await startApp();
  await layout(r, 340);
  const badges = r.root.findAll(n => n.props.testID === 'level-badge' && (n.type as unknown) === 'View');
  expect(badges.length).toBe(10); // one per demo unit
  expect(texts(badges[0])).toMatch(/^Lv\|\d+$/);
  // The label under a unit is its name alone.
  expect(texts(r)).toContain('|A Project With A Very Long Name Indeed|');
  expect(texts(r)).not.toMatch(/Lv\.\d+ A Project/);
  await ReactTestRenderer.act(async () => r.unmount());
});

async function check(r: Awaited<ReturnType<typeof startApp>>, where: string) {
  await layout(r, 340);
  await settle(2);
  expect({where, unbounded: unboundedRowTexts(r)}).toEqual({where, unbounded: []});
}

test('units, unit card and menus', async () => {
  const r = await startApp();
  await check(r, 'units');
  await press(r, 'Level 1 A Project With A Very Long Name Indeed');
  expect(texts(r)).toContain('A Project With A Very Long Name Indeed');
  await check(r, 'unit card, long name');
  await press(r, 'Level 31 Ledger API', 'onLongPress');
  await check(r, 'unit menu');
  await press(r, 'Close');
  await press(r, 'Filter and sort');
  await check(r, 'filter sheet');
  await press(r, 'Close');
  await press(r, 'Chats');
  await settle();
  await check(r, 'the chats tab');
  await press(r, 'For you');
  expect(texts(r)).toContain('Hugging Face token');
  await press(r, 'Hugging Face token');
  await check(r, 'a drop, opened from For you');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('project page: requests, answered, secrets, sessions; the editor', async () => {
  const r = await startApp();
  await press(r, 'Level 31 Ledger API');
  await settle();
  expect(texts(r)).toContain('Which database for the ledger?');
  expect(texts(r)).toContain('New signing key');
  expect(texts(r)).toContain('Google service account');
  await check(r, 'project page with drop todos, a request and a secret');
  await press(r, 'Google service account');
  await press(r, 'Choose file');
  await check(r, 'a file drop, picked');
  await press(r, 'Close');
  await press(r, 'Back');
  await press(r, 'Level 9 Garden Planner');
  await settle();
  await press(r, 'Show answered requests');
  expect(texts(r)).toContain('Bed size → ');
  await check(r, 'answered requests');
  await press(r, 'Back');
  await press(r, 'Level 14 Party');
  await settle();
  expect(texts(r)).toContain('Release settings');
  await check(r, 'project page with a long request');
  await press(r, 'Defer Release settings');
  await check(r, 'the defer sheet');
  await press(r, 'Next month');
  await settle();
  await press(r, 'Show deferred requests');
  expect(texts(r)).toContain('Bring back');
  await check(r, 'deferred requests');
  await press(r, 'Change icon');
  await settle();
  await check(r, 'icon chooser');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('competitions, a chat, settings, folders', async () => {
  const r = await startApp();
  await press(r, 'Competitions');
  await settle();
  await check(r, 'competitions');
  await press(r, 'Projects');
  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'Chat Port the units screen');
  await settle();
  await check(r, 'chat');
  await press(r, 'Back');
  await press(r, 'Back');
  await press(r, /^Level \d+ Garden Planner$/);
  await settle();
  await press(r, 'Chat Raised bed layout');
  await settle();
  await check(r, 'chat with a question card');
  await press(r, 'Back');
  await press(r, 'Back');
  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'Chat Port the units screen');
  await settle();
  await press(r, /^Model:/);
  await check(r, 'chat model picker');
  await press(r, 'Close');
  await press(r, 'Back');
  await press(r, 'Back');
  await press(r, 'Settings');
  await check(r, 'settings');
  await press(r, 'Chat model');
  await settle();
  expect(texts(r)).toContain('Local Qwen on the workstation');
  await check(r, 'models');
  await press(r, 'Edit Local Qwen on the workstation');
  await check(r, 'edit a model');
  await press(r, 'Close');
  await press(r, 'Back');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('first run', async () => {
  const r = await startApp(false);
  await check(r, 'first run');
  await ReactTestRenderer.act(async () => r.unmount());
});
