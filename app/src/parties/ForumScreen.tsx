import React, {useCallback, useState} from 'react';
import {Alert, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {CircleHelp, MessageSquarePlus} from 'lucide-react-native';

import {errorText} from '../api/client';
import {agentStatus, asksYou, AuthorRole, partiesApi, PartyAgent, PartyThread} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, Loading} from '../components/ui';
import {Button, Field} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import type {Look} from './look';
import {MentionBar} from './Mentions';
import {CheckTag, Fab, lookOf, RoleFace, usePolled} from './pieces';
import ThreadScreen from './ThreadScreen';

/** A PARTY'S FORUM: every thread the agents talk in, the newest activity first. */
export default function ForumScreen({id, onChanged}: {id: string; onChanged?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const get = useCallback(() => partiesApi.get(id), [id]);
  const {data, error, load} = usePolled(get, 5000);
  const [adding, setAdding] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const changed = () => {
    load();
    onChanged?.();
  };
  const open = (th: PartyThread) =>
    nav.push(`thread-${th.id}`, () => <ThreadScreen partyId={id} threadId={th.id} title={th.title} agents={data?.agents ?? []} onChanged={changed} />);
  const threads = data ? [...data.threads].sort((a, b) => b.updated_at - a.updated_at) : [];
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Forum" subtitle={data ? `${threads.length} ${threads.length === 1 ? 'thread' : 'threads'} · ${data.party.title}` : undefined} />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView
          contentContainerStyle={{paddingHorizontal: 12, paddingTop: 10, paddingBottom: 96 + insets.bottom}}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                await load();
                setRefreshing(false);
              }}
            />
          }>
          {!threads.length && <Text style={{color: t.muted, textAlign: 'center', padding: 24}}>Nobody has written anything yet.</Text>}
          {threads.map(th => {
            // Whose work it is: a task's agent, else who wrote it.
            const whose = data.agents.find(a => a.thread_id === th.id || (th.agent ?? th.author) === a.name);
            return <ThreadRow key={th.id} thread={th} role={whose?.role ?? th.role} look={lookOf(whose)} asksYou={asksYou(data.party, th)} onPress={() => open(th)} />;
          })}
        </ScrollView>
      )}
      {!!data && <Fab icon={MessageSquarePlus} label="New thread" onPress={() => setAdding(true)} bottom={16 + insets.bottom} />}
      <NewThreadSheet open={adding} onClose={() => setAdding(false)} partyId={id} agents={data?.agents ?? []} onPosted={changed} />
    </View>
  );
}

function ThreadRow({thread: th, role, look, asksYou, onPress}: {thread: PartyThread; role: AuthorRole; look?: Look; asksYou: boolean; onPress: () => void}) {
  const t = useTheme();
  const under = th.last ? `${th.last.author}: ${th.last.text}` : `${th.author}: ${th.body}`;
  const tail = [th.agent && th.agent_status ? `${th.agent} · ${agentStatus(th.agent_status)}` : null, th.comments ? `${th.comments} ${th.comments === 1 ? 'comment' : 'comments'}` : null, ago(th.updated_at)];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Thread ${th.title}${asksYou ? ', asks you' : ''}`}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', paddingHorizontal: 4, paddingVertical: 10, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <RoleFace role={role} look={look} size={36} />
      <View style={{flex: 1, marginLeft: 10}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          {th.open && <CircleHelp color={asksYou ? t.warn : t.muted} size={16} style={{marginRight: 5}} />}
          <Text numberOfLines={2} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
            {th.title}
          </Text>
          <CheckTag state={th.check_state} />
        </View>
        <Text numberOfLines={2} style={{color: th.last?.kind === 'flag' ? t.error : t.muted, fontSize: 14, marginTop: 2}}>
          {under.replace(/\s+/g, ' ')}
        </Text>
        <Text numberOfLines={1} style={{color: asksYou ? t.warn : t.faint, fontSize: 12, marginTop: 3, fontWeight: asksYou ? '700' : '400'}}>
          {[asksYou ? 'Asks you' : null, ...tail].filter(Boolean).join(' · ')}
        </Text>
      </View>
    </Pressable>
  );
}

function NewThreadSheet({open, onClose, partyId, agents, onPosted}: {open: boolean; onClose: () => void; partyId: string; agents: PartyAgent[]; onPosted: () => void}) {
  const t = useTheme();
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const post = async () => {
    setBusy(true);
    try {
      await partiesApi.post(partyId, title.trim(), body.trim());
      setTitle('');
      setBody('');
      onClose();
      onPosted();
    } catch (e) {
      Alert.alert('Could not post it', errorText(e));
    }
    setBusy(false);
  };
  return (
    <Sheet open={open} onClose={onClose} title="New thread">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <Field accessibilityLabel="Thread title" value={title} onChangeText={setTitle} placeholder="Title (optional)" autoCapitalize="sentences" />
        <View style={{height: 10}} />
        <Field accessibilityLabel="Thread message" value={body} onChangeText={setBody} multiline placeholder="What should they know or do?" autoCapitalize="sentences" />
        <MentionBar text={body} onChange={setBody} agents={agents} />
        <Text style={{color: t.muted, fontSize: 13, marginTop: 6, marginBottom: 12}}>The coordinator answers, or whoever you tag with @.</Text>
        <Button label="Post" onPress={post} busy={busy} disabled={!body.trim()} />
      </View>
    </Sheet>
  );
}
