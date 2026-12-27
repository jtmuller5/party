import {Linking} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

import {parseLink} from '../src/deepLinks';
import {mockDb} from '../src/api/mock';
import {partiesApi} from '../src/api/parties';
import {settle, startApp, texts} from './helpers';

jest.useFakeTimers();

test('party:// links name a chat or a project', () => {
  expect(parseLink('party://chat/c_12ab?title=x')).toEqual({kind: 'chat', id: 'c_12ab'});
  expect(parseLink('party://project/p_party')).toEqual({kind: 'project', id: 'p_party'});
  expect(parseLink('party://new/p_party?text=Fix%20this%3F%20%26%20that')).toEqual({kind: 'new', id: 'p_party', text: 'Fix this? & that'});
  expect(parseLink('party://new/p_party?text=')).toEqual({kind: 'new', id: 'p_party'});
  expect(parseLink('party://note/party%3Ap_a%3Apt_1?name=Odd%20Lens%20%26%20co&chat=')).toEqual({kind: 'note', id: 'party:p_a:pt_1', name: 'Odd Lens & co', chat: undefined});
  expect(parseLink('party://note/l_9?name=Nightly&chat=c_1')).toEqual({kind: 'note', id: 'l_9', name: 'Nightly', chat: 'c_1'});
  expect(parseLink('https://example.com')).toBeNull();
  expect(parseLink(null)).toBeNull();
});

test('a link opens the chat it names, and one Party was started from does too', async () => {
  let handler: ((e: {url: string}) => void) | undefined;
  jest.spyOn(Linking, 'addEventListener').mockImplementation(((_: string, h: (e: {url: string}) => void) => {
    handler = h;
    return {remove: () => {}};
  }) as never);
  const chat = mockDb().chats[0];
  jest.spyOn(Linking, 'getInitialURL').mockResolvedValue(`party://chat/${chat.id}`);
  const r = await startApp();
  await settle();
  const c = mockDb().chats.find(x => x.id === chat.id)!;
  expect(texts(r)).toContain(c.title);
  await ReactTestRenderer.act(async () => handler!({url: 'party://project/p_party'}));
  await settle();
  expect(texts(r)).toContain('Release settings');
  const before = mockDb().chats.length;
  await ReactTestRenderer.act(async () => handler!({url: 'party://new/p_party?text=Make%20it%20teal'}));
  await settle();
  expect(r.root.findAll(n => n.props.value === 'Make it teal' || n.props.defaultValue === 'Make it teal').length).toBeGreaterThan(0);
  expect(mockDb().chats.length).toBe(before); // in the box, not sent
  await ReactTestRenderer.act(async () => r.unmount());
});

test('a notification about a party opens that party, and one with a chat its chat', async () => {
  let handler: ((e: {url: string}) => void) | undefined;
  jest.spyOn(Linking, 'addEventListener').mockImplementation(((_: string, h: (e: {url: string}) => void) => {
    handler = h;
    return {remove: () => {}};
  }) as never);
  jest.spyOn(Linking, 'getInitialURL').mockResolvedValue(null);
  const get = jest.spyOn(partiesApi, 'get');
  const r = await startApp();
  await ReactTestRenderer.act(async () => handler!({url: 'party://note/party%3Ap_party%3Apt_9?name=Odd%20Lens&chat='}));
  await settle();
  expect(get).toHaveBeenCalledWith('pt_9');
  const chat = mockDb().chats[0];
  await ReactTestRenderer.act(async () => handler!({url: `party://note/l_9?name=Nightly&chat=${chat.id}`}));
  await settle();
  expect(texts(r)).toContain(chat.title);
  await ReactTestRenderer.act(async () => r.unmount());
});
