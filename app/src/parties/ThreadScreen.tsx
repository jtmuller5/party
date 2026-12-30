import React, {useCallback, useMemo, useState} from 'react';
import {KeyboardAvoidingView, Platform, View} from 'react-native';
import {ChatItem, ChatView, Completion} from 'chatkit';
import {Drama, Quote} from 'lucide-react-native';

import {errorText, useConnection} from '../api/client';
import {AuthorRole, imageUri, partiesApi, PartyAgent, PartyComment, PartyThread} from '../api/parties';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {FaceButton, useOpenAgent} from './AgentPage';
import {mentionAt, mentioned} from './Mentions';
import {lookOf, RoleFace, roleColor, runsOn, usePolled} from './pieces';

const KIND: Record<PartyComment['kind'], string> = {comment: '', result: 'Result', check: 'Check', flag: 'Flag'};
/** What the thread's agent is at, while it is at something. */
const AT: Partial<Record<PartyAgent['status'], string>> = {starting: 'is starting', working: 'is working', checking: 'is being checked'};

/**
 * ONE THREAD, as a chat with those in it (chatkit): what opened it, its comments in order
 * (one layer deep), each under its author's name and face, and a box to add yours. An @
 * offers who can be tagged.
 */
export default function ThreadScreen({partyId, threadId, title, agents, lead, onChanged}: {/** What the coordinator runs on. */ lead?: string; partyId: string; threadId: number; title: string; /** Who can be tagged, and how they look. */ agents: PartyAgent[]; onChanged?: () => void}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const conn = useConnection();
  const get = useCallback(() => partiesApi.thread(partyId, threadId), [partyId, threadId]);
  const {data, error, load, put} = usePolled(get, 5000, `thread-${partyId}-${threadId}`);
  // An agent's words as they are, in place of its voice.
  const [own, setOwn] = useState(false);
  const voiced = !!data && [data.thread, ...data.comments].some(p => p.voiced);
  const openAgent = useOpenAgent(partyId, onChanged);
  const send = async ({text}: {text: string}) => {
    try {
      put(await partiesApi.comment(partyId, threadId, text));
    } catch (e) {
      throw new Error(errorText(e)); // the chat keeps it, marked "Not sent"
    }
    onChanged?.();
  };
  const items = useMemo(() => {
    if (!data) return [];
    const say = (p: PartyThread | PartyComment, tag = '', alert = false): ChatItem => {
      const mine = p.role === 'user';
      const by = agents.find(a => a.name === p.author);
      const look = lookOf(by);
      const model = p.role === 'coordinator' ? lead : runsOn(by);
      return {
        kind: 'message',
        message: {
          id: String(p.id),
          role: mine ? 'user' : 'assistant',
          text: (!own && p.voiced) || p.body || ('title' in p ? p.title : ''),
          caption: ago(p.created_at),
          at: p.created_at,
          images: conn && !conn.demo ? p.images?.map(i => ({uri: imageUri(conn.url, partyId, i.id), headers: {Authorization: `Bearer ${conn.token}`}})) : undefined,
          author: mine
            ? undefined
            : {name: p.author, color: roleColor(t, p.role as AuthorRole), 
                avatar: (
                  <FaceButton name={p.author} onPress={by || p.role === 'coordinator' ? () => openAgent(by ?? null) : undefined}>
                    <RoleFace role={p.role} look={look} size={26} model={model} />
                  </FaceButton>
                ),
                avatarKey: `${p.role} ${by?.id ?? ''} ${by?.roster_id ?? ''} ${by?.chat_id ?? ''} ${model} ${JSON.stringify(look ?? '')}`, tag, alert},
        },
      };
    };
    return [say(data.thread), ...data.comments.map(c => say(c, KIND[c.kind], c.kind === 'flag'))];
  }, [data, own, agents, lead, t, conn, partyId, openAgent]);
  const completions = useCallback(
    (draft: string): Completion[] =>
      mentioned(draft, agents).map(p => ({
        label: `@${p.name}`,
        insert: `@${p.name} `,
        at: draft.length - (mentionAt(draft)?.length ?? 0) - 1,
        avatar: <RoleFace role={p.role} look={lookOf(p)} size={24} />,
      })),
    [agents],
  );
  const th = data?.thread;
  // Who the server puts a comment to: the thread's agent, else the coordinator.
  const who = th?.agent || (th && ['engineer', 'researcher', 'verifier'].includes(th.role) ? th.author : 'Coordinator');
  const at = th?.agent && th.agent_status ? AT[th.agent_status] : undefined;
  const subtitle = th
    ? [th.kind[0].toUpperCase() + th.kind.slice(1), th.open ? (th.to === 'user' ? 'waits for you' : 'not answered yet') : null, `${data.comments.length} ${data.comments.length === 1 ? 'comment' : 'comments'}`]
        .filter(Boolean)
        .join(' · ')
    : undefined;
  return (
    <KeyboardAvoidingView style={{flex: 1, backgroundColor: t.bg}} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <Header title={th?.title || title} subtitle={subtitle} actions={voiced ? <IconAction icon={own ? Drama : Quote} label={own ? 'In their voices' : 'In their own words'} onPress={() => setOwn(o => !o)} /> : undefined} />
      {!th ? (
        <View style={{flex: 1, paddingBottom: insets.bottom}}>{error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}</View>
      ) : (
        <ChatView
          chatKey={`party-thread-${partyId}-${threadId}`}
          items={items}
          busy={!!at}
          working={at ? `${th.agent} ${at}` : undefined}
          onSend={send}
          canAttach={false}
          completions={completions}
          placeholder={`${th.open && th.to === 'user' ? 'Answer' : 'Write to'} ${who}`}
          notice={error}
        />
      )}
    </KeyboardAvoidingView>
  );
}
