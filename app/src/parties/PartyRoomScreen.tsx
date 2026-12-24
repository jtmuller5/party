import React, {useCallback, useState} from 'react';
import {Alert, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {CircleHelp, MessageCircle, MessageSquarePlus, Settings2, Users} from 'lucide-react-native';

import {errorText} from '../api/client';
import {agentStatus, AuthorRole, partiesApi, Party, PartyAgent, partyLine, PartyThread} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading, Md} from '../components/ui';
import {Button, Field} from '../loops/loop/form';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {AgentsSheet} from './AgentsSheet';
import {PartySettingsSheet} from './PartySettingsSheet';
import type {Look} from './look';
import {MentionBar} from './Mentions';
import {CheckTag, Fab, lookOf, RoleFace, usePolled} from './pieces';
import ThreadScreen from './ThreadScreen';

/**
 * A PARTY'S ROOM: its forum, newest activity first with questions for you on top. The
 * goal (or, when it is done, the result) sits above it, folded to a few lines. Agents and
 * settings are a sheet each.
 */
export default function PartyRoomScreen({
  id,
  title,
  onChanged,
  onDeleted,
}: {
  id: string;
  title?: string;
  onChanged?: () => void;
  /** After a delete, where the page is not on a stack (the wide layout); by default it pops. */
  onDeleted?: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const get = useCallback(() => partiesApi.get(id), [id]);
  const {data, error, load} = usePolled(get, 5000);
  const [sheet, setSheet] = useState<'agents' | 'settings' | 'new' | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const changed = () => {
    load();
    onChanged?.();
  };
  const openThread = (th: PartyThread) =>
    nav.push(`thread-${th.id}`, () => <ThreadScreen partyId={id} threadId={th.id} title={th.title} agents={data?.agents ?? []} onChanged={changed} />);

  if (!data) {
    return (
      <View style={{flex: 1, backgroundColor: t.bg}}>
        <Header title={title || 'Party'} />
        {error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}
      </View>
    );
  }
  const {party, agents, threads} = data;
  // A finished party's old questions wait for nobody.
  const asksYou = (th: PartyThread) => th.open && th.to === 'user' && (party.status === 'running' || party.status === 'stalled');
  const sorted = [...threads].sort((a, b) => Number(asksYou(b)) - Number(asksYou(a)) || b.updated_at - a.updated_at);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={party.title}
        subtitle={partyLine(party)}
        actions={
          <>
            <IconAction icon={MessageCircle} label="Chat with the coordinator" onPress={() => openLoopChat(nav, party.coordinator_chat, 'Coordinator')} />
            <IconAction icon={Users} label="Agents" badge={party.agents_working} onPress={() => setSheet('agents')} />
            <IconAction icon={Settings2} label="Party settings" onPress={() => setSheet('settings')} />
          </>
        }
      />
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
        {!!error && <Text style={{color: t.error, paddingHorizontal: 4, paddingBottom: 8}}>{error}</Text>}
        {party.status === 'stalled' && (
          <Text style={{color: t.warn, backgroundColor: t.warnSoft, borderRadius: 10, padding: 12, marginBottom: 8, fontSize: 14}}>
            {`${party.note || 'It stopped making progress.'} Write in the forum to get it going again.`}
          </Text>
        )}
        <Goal party={party} />
        {!sorted.length && (
          <Text style={{color: t.muted, textAlign: 'center', padding: 24}}>The coordinator is planning. Its first threads show up here.</Text>
        )}
        {sorted.map(th => {
          // Whose work it is: a task's agent, else who wrote it.
          const whose = agents.find(a => a.thread_id === th.id || (th.agent ?? th.author) === a.name);
          return <ThreadRow key={th.id} thread={th} role={whose?.role ?? th.role} look={lookOf(whose)} asksYou={asksYou(th)} onPress={() => openThread(th)} />;
        })}
      </ScrollView>
      <Fab icon={MessageSquarePlus} label="New thread" onPress={() => setSheet('new')} bottom={16 + insets.bottom} />
      <AgentsSheet open={sheet === 'agents'} onClose={() => setSheet(null)} party={party} agents={agents} onChanged={changed} />
      <PartySettingsSheet
        open={sheet === 'settings'}
        onClose={() => setSheet(null)}
        party={party}
        onChanged={changed}
        onDeleted={() => {
          onChanged?.();
          (onDeleted ?? nav.pop)();
        }}
      />
      <NewThreadSheet open={sheet === 'new'} onClose={() => setSheet(null)} partyId={id} agents={agents} onPosted={changed} />
    </View>
  );
}

/** The result once there is one, else the goal: four lines, or all of it after a tap. */
function Goal({party: p}: {party: Party}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const done = !!p.summary;
  const text = done ? p.summary : p.goal;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={open ? 'Show less' : done ? 'Show the whole result' : 'Show the whole goal'}
      onPress={() => setOpen(o => !o)}
      style={{backgroundColor: t.surface, borderRadius: 12, padding: 12, marginBottom: 10}}>
      <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', marginBottom: 4}}>{done ? 'Result' : 'Goal'}</Text>
      {open ? (
        <>
          <Md text={text} />
          {done && <Text style={{color: t.muted, fontSize: 13, marginTop: 6}}>{`Goal: ${p.goal}`}</Text>}
        </>
      ) : (
        <Text numberOfLines={4} style={{color: t.text, fontSize: 15, lineHeight: 21}}>
          {text}
        </Text>
      )}
    </Pressable>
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
