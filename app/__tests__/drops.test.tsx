/**
 * Drops against the demo server: a text drop pasted and sent (the field and the
 * clipboard cleared, only the size recorded), a file drop picked and uploaded, a dismiss,
 * and the loose drops sheet on the Units screen.
 */
import ReactTestRenderer from 'react-test-renderer';
import Clipboard from '@react-native-clipboard/clipboard';

import {mockDb} from '../src/api/mock';
import {hintWarning} from '../src/requests/DropCard';
import {press, settle, startApp, texts, type} from './helpers';

beforeEach(() => jest.useFakeTimers());
afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
});

const drop = (id: string) => mockDb().drops.find(x => x.id === id)!;

async function openLedger() {
  const r = await startApp();
  await press(r, 'Level 31 Ledger API');
  await settle();
  return r;
}

test('hint warnings', () => {
  expect(hintWarning('JSON', '{"a": 1}')).toBeNull();
  expect(hintWarning('JSON', '{a')).toBe('This is not valid JSON');
  expect(hintWarning('starts with sk_live_', 'sk_test_x')).toBe('This does not start with sk_live_');
  expect(hintWarning('starts with `hf_`', 'hf_abc')).toBeNull();
  expect(hintWarning(undefined, 'x')).toBeNull();
});

test('the project page shows its drops first; a text drop is pasted and sent', async () => {
  const r = await openLedger();
  let s = texts(r);
  expect(s).toContain('Drops · 2 waiting');
  expect(s).toContain('Stripe secret key');
  expect(s).toContain('Google service account');
  expect(s).toContain('~/projects/ledger-api/.secrets/stripe_key');
  expect(s.indexOf('Drops · 2 waiting')).toBeLessThan(s.indexOf('Requests'));
  const field = () => r.root.findAll(n => n.props.accessibilityLabel === 'Value for Stripe secret key' && n.props.onChangeText)[0];
  expect(field().props.secureTextEntry).toBe(true);
  expect(field().props.autoCorrect).toBe(false);
  expect(field().props.importantForAutofill).toBe('no');

  Clipboard.setString('sk_live_demo123');
  await press(r, 'Paste');
  expect(field().props.value).toBe('sk_live_demo123');
  await press(r, 'Show');
  expect(field().props.secureTextEntry).toBe(false);
  expect(field().props.keyboardType).toBe('visible-password');
  await press(r, 'Send Stripe secret key');
  await settle();
  expect(drop('d_stripe')).toMatchObject({status: 'delivered', size: 15});
  expect(await Clipboard.getString()).toBe('');
  s = texts(r);
  expect(s).not.toContain('Stripe secret key');
  expect(s).toContain('Drops · 1 waiting');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a file drop is picked and uploaded; Send waits for a file', async () => {
  const r = await openLedger();
  const send = () => r.root.findAll(n => n.props.accessibilityLabel === 'Send Google service account' && n.props.onPress)[0];
  expect(send().props.disabled).toBe(true);
  await press(r, 'Choose file');
  expect(texts(r)).toContain('AuthKey.p8 · 257 B');
  await press(r, 'Send Google service account');
  await settle(10);
  expect(drop('d_gcp')).toMatchObject({status: 'delivered', size: 257});
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a too-big file is refused before upload; a drop can be dismissed', async () => {
  (global as any).__pickResult = {uri: 'content://x', name: 'huge.zip', size: 30 * 1024 * 1024, type: null, error: null};
  const r = await openLedger();
  await press(r, 'Choose file');
  expect(texts(r)).toContain('Too big: the limit is 25.0 MB');
  (global as any).__pickResult = undefined;
  await press(r, 'Dismiss Stripe secret key');
  await settle();
  expect(drop('d_stripe').status).toBe('dismissed');
  await ReactTestRenderer.act(async () => r.unmount());
});

test('loose drops: a badge on Units opens a sheet where they are answered', async () => {
  const r = await startApp();
  await settle();
  expect(texts(r)).toMatch(/3 drops/);
  await press(r, '1 drop waiting');
  expect(texts(r)).toContain('Hugging Face token');
  await type(r, 'Value for Hugging Face token', 'hf_abc');
  await press(r, 'Send Hugging Face token');
  await settle();
  expect(drop('d_loose')).toMatchObject({status: 'delivered', size: 6});
  await ReactTestRenderer.act(async () => r.unmount());
});
