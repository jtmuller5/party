import ReactTestRenderer from 'react-test-renderer';

import {mockDb} from '../src/api/mock';
import {press, settle, startApp, texts, type} from './helpers';

jest.useFakeTimers();

test('a new chat: pictures and files go with the message, and it thinks as hard as asked', async () => {
  const picks = globalThis as unknown as {__pickResult?: object};
  const r = await startApp();
  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'New chat');

  await press(r, 'Attach');
  expect(texts(r)).toContain('Choose from gallery');
  picks.__pickResult = {uri: 'content://shot', name: 'Screenshot.png', type: 'image/png', size: 2048};
  await press(r, 'Choose from gallery');
  await settle();
  await press(r, 'Attach');
  picks.__pickResult = {uri: 'content://notes', name: 'notes.pdf', type: 'application/pdf', size: 99};
  await press(r, 'Choose files');
  await settle();
  delete picks.__pickResult;
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Remove Screenshot.png').length).toBeGreaterThan(0);
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Remove notes.pdf').length).toBeGreaterThan(0);

  await press(r, /^Model: /);
  expect(texts(r)).toContain('THINKING');
  await press(r, 'Thinking: High');
  await press(r, 'Close');
  expect(r.root.findAll(n => /^Model: .* · High$/.test(n.props.accessibilityLabel ?? '')).length).toBeGreaterThan(0);

  await type(r, 'Message', 'What is wrong here?');
  await press(r, 'Send');
  await settle();
  const chat = mockDb().chats.find(c => c.title === 'What is wrong here?')!;
  expect(chat.effort).toBe('high');
  const sent = mockDb().messages.find(m => m.chat_id === chat.id && m.role === 'user')!;
  expect(sent.attachments?.map(a => [a.name, a.kind])).toEqual([['Screenshot.png', 'image'], ['notes.pdf', 'file']]);

  // The level changes on a chat that exists, too.
  await press(r, /^Model: /);
  await press(r, 'Thinking: Default');
  await settle();
  expect(chat.effort).toBe('');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a chat opens in the Claude app, and comes back', async () => {
  const {Linking} = require('react-native');
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true);
  const r = await startApp();
  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'Chat Port the units screen');
  await settle();
  const chat = mockDb().chats.find(c => c.title === 'Port the units screen')!;
  await press(r, 'Open in the Claude app');
  await settle();
  expect(chat.claude_open).toBe(true);
  expect(open).toHaveBeenCalledWith(chat.claude_url);
  expect(texts(r)).toContain('open in the Claude app');
  expect(texts(r)).toContain('Bring it back to keep going here.');
  await press(r, 'Go to the Claude app');
  expect(open).toHaveBeenCalledTimes(2);
  await press(r, 'Bring back');
  await settle();
  expect(chat.claude_open).toBe(false);
  expect(texts(r)).not.toContain('Bring it back to keep going here.');
  open.mockRestore();
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a reply that asks is a card: the answers go as the next message and stay on the card', async () => {
  const r = await startApp();
  await press(r, /^Level \d+ Garden Planner$/);
  await settle();
  await press(r, 'Chat Raised bed layout');
  await settle();
  for (const t of ['Which way does the yard face?', 'What will you grow?', 'Full sun most of the day']) expect(texts(r)).toContain(t);
  await press(r, 'South');
  await press(r, 'Greens');
  await press(r, 'Herbs');
  await press(r, 'Send answers');
  await settle();
  const asked = mockDb().messages.find(m => m.chat_id === 'c_beds' && m.questions)!;
  expect(asked.answers).toEqual({'Which way does the yard face?': 'South', 'What will you grow?': 'Greens, Herbs'});
  const sent = mockDb().messages.filter(m => m.chat_id === 'c_beds' && m.role === 'user').at(-1)!;
  expect(sent.text).toBe('Which way does the yard face?\n→ South\n\nWhat will you grow?\n→ Greens, Herbs');
  // Answered: no button, and the choices cannot change.
  expect(r.root.findAll(n => n.props.accessibilityLabel === 'Send answers').length).toBe(0);
  const south = r.root.findAll(n => n.props.accessibilityLabel === 'South' && n.props.accessibilityState)[0];
  expect(south.props.accessibilityState).toEqual({selected: true, disabled: true});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('rewind carries on in a new chat with your message back in the box', async () => {
  const r = await startApp();
  await press(r, /^Level \d+ Party$/);
  await settle();
  // The demo's chat is mid-turn; neither runs then.
  const old = mockDb().chats.find(c => c.title === 'Port the units screen')!;
  old.busy = false;
  await press(r, 'Chat Port the units screen');
  await settle();
  const firstMine = mockDb().messages.filter(m => m.chat_id === old.id && m.role === 'user').sort((a, b) => a.id - b.id)[0];
  const held = r.root.findAll(n => typeof n.props.onLongPress === 'function' && n.props.accessibilityHint === 'Hold for actions');
  expect(held.length).toBeGreaterThan(0);
  const {act} = ReactTestRenderer;
  // Hold your first message: Rewind to here, then confirm.
  const bubble = held.find(n => n.findAll(x => x.props.children === firstMine.text).length > 0) ?? held[0];
  // Jest's views measure nothing: say where the held message is.
  for (const n of r.root.findAll(x => !!x.instance && typeof (x.instance as {measureInWindow?: unknown}).measureInWindow === 'function')) {
    (n.instance as {measureInWindow: (cb: (...at: number[]) => void) => void}).measureInWindow = cb => cb(10, 300, 200, 60);
  }
  await act(async () => bubble.props.onLongPress());
  await settle();
  await press(r, 'Rewind to here');
  await settle();
  await press(r, 'Rewind');
  await settle();
  expect(old.archived).toBe(true);
  const now = mockDb().chats.filter(c => c.title === 'Port the units screen' && !c.archived);
  expect(now.length).toBe(1);
  expect(r.root.findByProps({accessibilityLabel: 'Message'}).props.value).toBe(firstMine.text);
  await ReactTestRenderer.act(async () => r.unmount());
});
