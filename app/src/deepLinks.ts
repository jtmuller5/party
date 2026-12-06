import {useEffect} from 'react';
import {Linking} from 'react-native';

/**
 * LINKS INTO PARTY from outside it: `party://chat/<id>` opens a chat and
 * `party://project/<id>` a project's page. What a Party chat sends the user in Gus's Messages
 * ends with the first (the `message` skill reads PARTY_CHAT_ID, which the server sets on
 * every turn), so a message leads back to the chat that sent it.
 */
export type Target = {kind: 'chat' | 'project'; id: string};

export function parseLink(url: string | null | undefined): Target | null {
  const m = /^party:\/\/(chat|project)\/([^/?#]+)/i.exec(url ?? '');
  return m ? {kind: m[1].toLowerCase() as Target['kind'], id: decodeURIComponent(m[2])} : null;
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
