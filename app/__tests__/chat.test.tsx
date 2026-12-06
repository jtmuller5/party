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
  await press(r, 'Chats');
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
  // The last test left the recent chats showing, and the app remembers that.
  if (r.root.findAll(n => n.props.accessibilityLabel === 'Chats' && n.props.accessibilityRole === 'tab').length) await press(r, 'Chats');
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
