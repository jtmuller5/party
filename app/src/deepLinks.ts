import {useEffect} from 'react';
import {Linking} from 'react-native';

/**
 * LINKS INTO PARTY from outside it: `party://chat/<id>` opens a chat and
 * `party://project/<id>` a project's page. What a Party chat sends the user in Gus's Messages
 * ends with the first (the `message` skill reads PARTY_CHAT_ID, which the server sets on
 * every turn), so a message leads back to the chat that sent it. `party://new/<project id>?text=`
 * opens a new chat there with the words in its box, not sent: the widget's Continue in Party.
 * `party://note/<loop id>?name=&chat=` is what a notification on the phone was about (PartyWatcher.kt).
 */
export type Target = {kind: 'chat' | 'project' | 'new'; id: string; text?: string} | {kind: 'note'; id: string; name: string; chat?: string};

export function parseLink(url: string | null | undefined): Target | null {
  const note = /^party:\/\/note\/([^/?#]+)(?:\?name=([^&#]*)&chat=([^&#]*))?/i.exec(url ?? '');
  if (note) return {kind: 'note', id: decodeURIComponent(note[1]), name: decodeURIComponent(note[2] ?? ''), chat: decodeURIComponent(note[3] ?? '') || undefined};
  const m = /^party:\/\/(chat|project|new)\/([^/?#]+)(?:\?text=([^&#]*))?/i.exec(url ?? '');
  if (!m) return null;
  const kind = m[1].toLowerCase() as 'chat' | 'project' | 'new';
  const id = decodeURIComponent(m[2]);
  return kind === 'new' && m[3] ? {kind, id, text: decodeURIComponent(m[3])} : {kind, id};
}

/** Calls [open] with the link Party was started from, and with every link after. */
export function useDeepLinks(open: (t: Target) => void) {
  useEffect(() => {
    let live = true;
    Linking.getInitialURL()
      .then(url => {
        const t = parseLink(url);
        if (live && t) open(t);
      })
      .catch(() => {});
    const sub = Linking.addEventListener('url', e => {
      const t = parseLink(e.url);
      if (t) open(t);
    });
    return () => {
      live = false;
      sub.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}
