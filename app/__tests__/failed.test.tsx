import ReactTestRenderer from 'react-test-renderer';

import {press, settle, startApp, texts} from './helpers';

jest.useFakeTimers();

test('a project with a failed chat wears a red dot until the chat is opened', async () => {
  const r = await startApp();
  const dot = () => r.root.findAll(n => n.props.accessibilityLabel === 'A chat failed' && (n.type as unknown) === 'View').length;
  expect(dot()).toBe(1); // Garden Planner's "Raised bed layout"
  await press(r, 'Level 9 Garden Planner');
  await settle();
  await press(r, 'Chat Raised bed layout');
  await settle();
  expect(texts(r)).toContain('The last turn failed');
  await press(r, 'Back');
  await press(r, 'Back');
  await settle(8);
  expect(dot()).toBe(0);
  await ReactTestRenderer.act(async () => r.unmount());
});
