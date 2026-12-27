import React, {memo, useCallback, useMemo, useRef, useState} from 'react';
import {Alert, FlatList, RefreshControl, Text, View} from 'react-native';
import {MessageCircle, Settings2, Users} from 'lucide-react-native';

import {newsOf, partiesApi, Party, PartyAgent, PartyQuestion, PartyThread, PartyUpdate, roomLine} from '../api/parties';
import {errorText} from '../api/client';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {Button, Field, Note} from '../loops/loop/form';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import ProjectScreen from '../screens/ProjectScreen';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {OpenAgent, useOpenAgent} from './AgentPage';
import {AgentRow} from './AgentRow';
import CrewScreen from './CrewScreen';
import {FireSheet} from './FireSheet';
import {PartySettingsSheet} from './PartySettingsSheet';
import {Fab, leadRunsOn, useMinutes, usePolled} from './pieces';
import {Post, UpdatePost} from './Post';
import {QuestionCard} from './Questions';
import {ModelHistorySheet, SpecialPost} from './Special';
import ThreadScreen from './ThreadScreen';

type Open = (th: PartyThread, session?: string) => void;
/** A post is drawn again only when it, its agent or its time (`when`) changed: a long party has hundreds. */
const ThreadItem = memo(function ThreadItem({partyId, thread, agent, by, session, open, onAgent}: {onAgent: OpenAgent; partyId: string; thread: PartyThread; agent?: PartyAgent; by?: PartyAgent; session?: string; when: string; open: Open}) {
  return <Post partyId={partyId} thread={thread} agent={agent} by={by} onOpen={() => open(thread, session)} onComments={() => open(thread)} onAgent={onAgent} />;
});
const UpdateItem = memo(function UpdateItem({update, model, onAgent}: {onAgent: OpenAgent; update: PartyUpdate; model: string; when: string}) {
  return <UpdatePost update={update} model={model} onAgent={onAgent} />;
});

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
  const {data, error, load} = usePolled(get, 5000, `party-${id}`);
  const [sheet, setSheet] = useState<'settings' | 'add' | 'crash' | 'fire' | 'models' | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const minutes = useMinutes();
  const news = useMemo(() => data && newsOf(data), [data]);
  // One function for as long as the page is there, or every post would be drawn again for it.
  const opens = useRef<Open>(() => {});
  const open = useCallback<Open>((th, session) => opens.current(th, session), []);
  const told = useRef(onChanged);
  told.current = onChanged;
  const changed = useCallback(() => {
    load();
    told.current?.();
  }, [load]);
  const openAgent = useOpenAgent(id, changed);
  if (!data || !news) {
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
  const {special, pinned, posts} = news;
  opens.current = (th, session) => (session ? openLoopChat(nav, session, th.title) : openThread(th));
  const lead = leadRunsOn(party);
  const openModels = () => setSheet('models');
  const happened = special.map(u => <SpecialPost key={`u${u.id}`} update={u} party={party} onModels={openModels} />);
  const needsYou = !!error || party.status === 'stalled' || questions.length > 0;
  const openCrew = (first?: string) => nav.push(`crew-${id}`, () => <CrewScreen id={id} first={first} onChanged={changed} />);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={party.title}
        subtitle={roomLine(data)}
        titleLabel={`Open the project ${party.project_name}`}
        onTitle={() => (onOpenProject ? onOpenProject(party.project_id) : nav.push(`project-${party.project_id}`, () => <ProjectScreen projectId={party.project_id} />))}
        actions={
          <>
            <IconAction icon={Users} label="Agents" onPress={() => openCrew()} />
            <IconAction icon={Settings2} label="Party settings" onPress={() => setSheet('settings')} />
          </>
        }
      />
      {/* Only what is near the screen is drawn. */}
      <FlatList
        data={posts}
        extraData={minutes}
        keyExtractor={x => ('thread' in x ? `t${x.thread.id}` : `u${x.id}`)}
        initialNumToRender={8}
        maxToRenderPerBatch={6}
        windowSize={7}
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
        }
        ListHeaderComponent={
          <>
            {/* Up here a face is its running session, and held its agent's page; on a post it is that page. */}
            <AgentRow party={party} agents={agents} onOpen={f => (f.chat ? openLoopChat(nav, f.chat, f.name) : openCrew(f.own || f.id))} onPage={f => openAgent(agents.find(a => a.id === f.id) ?? null)} />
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
              <UpdatePost key={`u${pinned.id}`} update={pinned} pinned busy={party.coordinator_busy} model={leadRunsOn(party)} onAgent={openAgent} />
            ) : (
              <Text style={{color: t.muted, fontSize: 15, lineHeight: 22, padding: 16}}>The coordinator is making a plan. Its first update shows up here.</Text>
            )}
          </>
        }
        renderItem={({item: x}) =>
          'thread' in x ? (
            <ThreadItem partyId={id} thread={x.thread} agent={x.agent} by={x.by} session={x.session} when={ago(x.thread.updated_at)} open={open} onAgent={openAgent} />
          ) : x.kind ? (
            <SpecialPost update={x} party={party} onModels={openModels} />
          ) : (
            <UpdateItem update={x} model={lead} when={ago(x.created_at)} onAgent={openAgent} />
          )
        }
      />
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
