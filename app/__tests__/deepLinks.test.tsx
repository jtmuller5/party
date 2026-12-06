import {Linking} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

import {parseLink} from '../src/deepLinks';
import {mockDb} from '../src/api/mock';
import {settle, startApp, texts} from './helpers';

jest.useFakeTimers();

test('party:// links name a chat or a project', () => {
  expect(parseLink('party://chat/c_12ab?title=x')).toEqual({kind: 'chat', id: 'c_12ab'});
  expect(parseLink('party://project/p_party')).toEqual({kind: 'project', id: 'p_party'});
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
  await ReactTestRenderer.act(async () => r.unmount());
});
