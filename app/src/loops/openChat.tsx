import React from 'react';

import type {useNav} from '../nav';
import ChatScreen from '../screens/ChatScreen';

/**
 * Open a loop's chat (a run, a session, the builder, an item action) in Party's own chat
 * screen: since Loopland moved into Party (docs/loops.md) a run is an ordinary Party chat,
 * read with GET /chats/{id}, steps and all. A chat with an id never needs its project.
 */
export function openLoopChat(nav: ReturnType<typeof useNav>, chatId: string, title: string) {
  nav.push(`chat-${chatId}`, () => <ChatScreen chatId={chatId} projectId="" title={title} />);
}
