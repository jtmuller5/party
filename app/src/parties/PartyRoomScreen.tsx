import React, {useCallback, useState} from 'react';
import {Alert, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {MessageCircle, Settings2, Users} from 'lucide-react-native';

import {newsOf, partiesApi, Party, PartyQuestion, PartyThread, roomLine} from '../api/parties';
import {errorText} from '../api/client';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {Button, Field, Note} from '../loops/loop/form';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import ProjectScreen from '../screens/ProjectScreen';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {AgentRow} from './AgentRow';
import CrewScreen from './CrewScreen';
import {FireSheet} from './FireSheet';
import {PartySettingsSheet} from './PartySettingsSheet';
import {Fab, leadRunsOn, usePolled} from './pieces';
import {Post, UpdatePost} from './Post';
import {QuestionCard} from './Questions';
import {ModelHistorySheet, SpecialPost} from './Special';
import ThreadScreen from './ThreadScreen';

/**
 * A PARTY'S PAGE, as a feed: the faces of who is in it, those at work first and glowing;
 * what needs you; then posts: the coordinator's last update pinned, one for every thread, and
 * its earlier updates among them. A thread's post opens
 * the session of the agent that has it, and the bubble under it what was said there.
 */
export default function PartyRoomScreen({
  id,
  title,
  onChanged,
  onDeleted,
  onOpenProject,
}: {
  id: string;
  title?: string;
  onChanged?: () => void;
  /** After a delete, where the page is not on a stack (the wide layout); by default it pops. */
  onDeleted?: () => void;
  /** Opens its project; by default as a page over this one. */
  onOpenProject?: (projectId: string) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const get = useCallback(() => partiesApi.get(id), [id]);
  const {data, error, load} = usePolled(get, 5000);
  const [sheet, setSheet] = useState<'settings' | 'add' | 'crash' | 'fire' | 'models' | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const changed = () => {
    load();
    onChanged?.();
  };
  if (!data) {
    return (
      <View style={{flex: 1, backgroundColor: t.bg}}>
        <Header title={title || 'Party'} />
        {error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}
      </View>
    );
  }
  const {party, agents, threads} = data;
  const openThread = (th: PartyThread) =>
    nav.push(`thread-${th.id}`, () => <ThreadScreen partyId={id} threadId={th.id} title={th.title} agents={agents} lead={leadRunsOn(party)} onChanged={changed} />);
  const {questions = []} = data;
  const openQuestion = (q: PartyQuestion) => {
    const th = threads.find(x => x.id === q.id);
    if (th) openThread(th);
  };
  const {special, pinned, posts} = newsOf(data);
  const openModels = () => setSheet('models');
  const happened = special.map(u => <SpecialPost key={`u${u.id}`} update={u} party={party} onModels={openModels} />);
  const needsYou = !!error || party.status === 'stalled' || questions.length > 0;
  const openCrew = () => nav.push(`crew-${id}`, () => <CrewScreen id={id} onChanged={changed} />);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={party.title}
        subtitle={roomLine(data)}
        titleLabel={`Open the project ${party.project_name}`}
        onTitle={() => (onOpenProject ? onOpenProject(party.project_id) : nav.push(`project-${party.project_id}`, () => <ProjectScreen projectId={party.project_id} />))}
        actions={
          <>
            <IconAction icon={Users} label="Agents" onPress={openCrew} />
            <IconAction icon={Settings2} label="Party settings" onPress={() => setSheet('settings')} />
          </>
        }
      />
      <ScrollView
        contentContainerStyle={{paddingBottom: 96 + insets.bottom}}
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
        <AgentRow party={party} agents={agents} onOpen={f => (f.chat ? openLoopChat(nav, f.chat, f.name) : openCrew())} />
        {/* Everything waits for the critics, a question too. */}
        {party.crashing && happened}
        {needsYou && <View style={{paddingHorizontal: 16, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: t.line}}>
          {!!error && <Text style={{color: t.error, paddingBottom: 8}}>{error}</Text>}
          {party.status === 'stalled' && (
            <Text style={{color: t.warn, backgroundColor: t.warnSoft, borderRadius: 12, padding: 12, marginBottom: 12, fontSize: 14}}>
              {`${party.note || 'It stopped making progress.'} Write to the coordinator to get it going again.`}
            </Text>
          )}
          {questions.map(q => (
            <QuestionCard key={q.id} question={q} onOpen={() => openQuestion(q)} onAnswered={changed} />
          ))}
        </View>}
        {!party.crashing && happened}
        {pinned ? (
          <UpdatePost key={`u${pinned.id}`} update={pinned} pinned busy={party.coordinator_busy} model={leadRunsOn(party)} />
        ) : (
          <Text style={{color: t.muted, fontSize: 15, lineHeight: 22, padding: 16}}>The coordinator is making a plan. Its first update shows up here.</Text>
        )}
        {posts.map(x => {
          if (!('thread' in x) && x.kind) return <SpecialPost key={`u${x.id}`} update={x} party={party} onModels={openModels} />;
          if (!('thread' in x)) return <UpdatePost key={`u${x.id}`} update={x} model={leadRunsOn(party)} />;
          const {thread, agent, by, session} = x;
          return <Post key={thread.id} partyId={id} thread={thread} agent={agent} by={by} onOpen={() => (session ? openLoopChat(nav, session, thread.title) : openThread(thread))} onComments={() => openThread(thread)} />;
        })}
      </ScrollView>
      <Fab icon={MessageCircle} label="Message coordinator" onPress={() => openLoopChat(nav, party.coordinator_chat, 'Coordinator')} bottom={16 + insets.bottom} />
      <AddSheet open={sheet === 'add'} onClose={() => setSheet(null)} party={party} onAdded={changed} />
      <CrashSheet open={sheet === 'crash'} onClose={() => setSheet(null)} party={party} onCrashed={changed} />
      <FireSheet open={sheet === 'fire'} onClose={() => setSheet(null)} party={party} onFired={changed} />
      <ModelHistorySheet open={sheet === 'models'} onClose={() => setSheet(null)} party={party} />
      <PartySettingsSheet
        onCrash={() => setSheet('crash')}
        onFire={() => setSheet('fire')}
        onModels={openModels}
        onAdd={() => setSheet('add')}
        open={sheet === 'settings'}
        onClose={() => setSheet(null)}
        party={party}
        onChanged={changed}
        onDeleted={() => {
          onChanged?.();
          (onDeleted ?? nav.pop)();
        }}
      />
    </View>
  );
}

/** CRASH THE PARTY: what it does, a word on what bothers you if you like, and the button. */
function CrashSheet({open, onClose, party, onCrashed}: {open: boolean; onClose: () => void; party: Party; onCrashed: () => void}) {
  const t = useTheme();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const crash = async () => {
    setBusy(true);
    try {
      await partiesApi.crash(party.id, text.trim());
      setText('');
      onClose();
      onCrashed();
    } catch (e) {
      Alert.alert('Could not crash it', errorText(e));
    }
    setBusy(false);
  };
  return (
    <Sheet open={open} onClose={onClose} title="Crash the party?">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <Text style={{color: t.text, fontSize: 15, lineHeight: 21, marginBottom: 12}}>
          Everybody stops right where they are. Three critics who had no part in it go over the work and leave notes. Then the agents start again with a clean head and those notes. Files, branches and posts stay.
        </Text>
        <Field accessibilityLabel="What bothers you" value={text} onChangeText={setText} multiline autoCapitalize="sentences" placeholder="What bothers you about it? (optional)" />
        <View style={{height: 12}} />
        <Button danger label="Crash it" onPress={crash} busy={busy} />
      </View>
    </Sheet>
  );
}

/** MORE FOR THE SAME PARTY: it joins the goal, so every agent works with it from then on. */
function AddSheet({open, onClose, party, onAdded}: {open: boolean; onClose: () => void; party: Party; onAdded: () => void}) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const add = async () => {
    setBusy(true);
    try {
      await partiesApi.extend(party.id, text.trim());
      setText('');
      onClose();
      onAdded();
    } catch (e) {
      Alert.alert('Could not add it', errorText(e));
    }
    setBusy(false);
  };
  const over = party.status === 'done' || party.status === 'stopped';
  return (
    <Sheet open={open} onClose={onClose} title="Add a question or theme">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <Field accessibilityLabel="Question or theme" value={text} onChangeText={setText} multiline autoCapitalize="sentences" placeholder="Also look at what it would cost to run." />
        <Note text={over ? 'The party starts again with this added to its goal.' : 'It is added to the goal, and the coordinator plans it in.'} />
        <View style={{height: 12}} />
        <Button label="Add" onPress={add} busy={busy} disabled={!text.trim()} />
      </View>
    </Sheet>
  );
}
