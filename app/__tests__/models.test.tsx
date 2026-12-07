import ReactTestRenderer from 'react-test-renderer';

import {mockDb} from '../src/api/mock';
import {press, settle, startApp, texts, type} from './helpers';

jest.useFakeTimers();

test('add a model, make it the default, remove it', async () => {
  const r = await startApp();
  await press(r, 'Settings');
  expect(texts(r)).toContain('Claude Code default. Every model on your plans and servers.');
  await press(r, 'Chat model');
  await settle();
  expect(texts(r)).toContain('Chats use Claude Code default');

  await press(r, 'Add a model');
  await type(r, 'Name', 'GLM');
  await type(r, 'Server address', 'http://box:9000');
  await type(r, 'Model', 'glm-5');
  await type(r, 'API key', 'sk-1');
  await type(r, 'Context window (tokens)', '200,000');
  await press(r, 'Test');
  expect(texts(r)).toContain('Works: glm-5 answered');
  await press(r, 'Save');
  await settle();
  const added = mockDb().models.find(m => m.label === 'GLM')!;
  expect(added).toMatchObject({base_url: 'http://box:9000', name: 'glm-5', has_key: true, context: 200000, max_output: null});

  await press(r, 'Use GLM');
  await settle();
  expect(mockDb().settings.chat_model).toBe(added.id);
  expect(texts(r)).toContain('Chats use GLM');

  // Editing without typing a key keeps the key.
  await press(r, 'Edit GLM');
  await type(r, 'Name', 'GLM 5');
  await press(r, 'Save');
  await settle();
  expect(mockDb().models.find(m => m.id === added.id)).toMatchObject({label: 'GLM 5', has_key: true});

  await press(r, 'Edit GLM 5');
  await press(r, 'Remove this model');
  await press(r, 'Tap again to remove it');
  await settle();
  expect(mockDb().models.some(m => m.id === added.id)).toBe(false);
  expect(mockDb().settings.chat_model).toBe('');
  expect(texts(r)).toContain('Chats use Claude Code default');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a chat picks its own model, and a new chat starts on the one picked', async () => {
  const r = await startApp();
  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'Chat Port the units screen');
  await settle();
  const chat = mockDb().chats.find(c => c.title === 'Port the units screen')!;
  expect(texts(r)).toContain('Claude Code default');
  await press(r, /^Model:/);
  expect(texts(r)).toContain('Default (Claude Code default)');
  await press(r, 'Local Qwen on the workstation');
  await settle();
  expect(chat.model).toBe('m_qwen');
  expect(texts(r)).toContain('|Local Qwen on the workstation|');
  await press(r, /^Model:/);
  await press(r, 'Default (Claude Code default)');
  await settle();
  expect(chat.model).toBe('');
  await press(r, 'Back');
  await press(r, 'Projects');

  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'New chat');
  await press(r, /^Model:/);
  await press(r, 'Opus');
  await type(r, 'Message', 'Hello there');
  await press(r, 'Send');
  await settle();
  expect(mockDb().chats.find(c => c.title === 'Hello there')!.model).toBe('opus');
  await ReactTestRenderer.act(async () => r.unmount());
});


test('with a gateway, the picker is its list: Claude, Codex and Gemini on the plans, then the servers', async () => {
  const rows = [
    {id: 'claude:opus', label: 'Opus (latest)', short: 'Opus', provider: 'claude'},
    {id: 'codex:sol', label: 'GPT Sol · Codex', short: 'Sol', provider: 'codex'},
    {id: 'gemini:pro', label: 'Gemini Pro · Antigravity', short: 'Gemini Pro', provider: 'antigravity'},
    {id: 'local', label: 'Local (GLM)', provider: 'local'},
  ];
  const real = (global as any).fetch;
  (global as any).fetch = jest.fn(async () => ({ok: true, json: async () => ({models: rows})}));
  mockDb().gateway = 'http://gw.test';
  const r = await startApp();
  mockDb().gateway = 'http://gw.test';
  await press(r, /^Level \d+ Party$/);
  await settle();
  await press(r, 'Chat Port the units screen');
  await settle();
  await press(r, /^Model: /);
  const s = texts(r);
  for (const want of ['CLAUDE · ANTHROPIC PLAN', 'CODEX · CHATGPT PLAN', 'GEMINI · GOOGLE PLAN', 'GPT Sol · Codex', 'Gemini Pro · Antigravity', 'ADDED HERE']) {
    expect(s).toContain(want);
  }
  await press(r, 'GPT Sol · Codex');
  await settle();
  expect(mockDb().chats.find(c => c.title === 'Port the units screen')!.model).toBe('codex:sol');
  (global as any).fetch = real;
  await ReactTestRenderer.act(async () => r.unmount());
});
