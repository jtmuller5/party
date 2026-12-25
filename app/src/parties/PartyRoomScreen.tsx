import React, {useCallback, useState} from 'react';
import {Alert, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {Check, ChevronDown, ChevronUp, Settings2, SquarePen, Users} from 'lucide-react-native';

import {feedOf, partiesApi, Party, PartyDetail, PartyQuestion, PartyThread, PartyUpdate, roomLine} from '../api/parties';
import {errorText} from '../api/client';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading, Md} from '../components/ui';
import {Button, Field, Note} from '../loops/loop/form';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import ProjectScreen from '../screens/ProjectScreen';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {AgentRow} from './AgentRow';
import CrewScreen from './CrewScreen';
import {NewPostSheet} from './NewPostSheet';
import {PartySettingsSheet} from './PartySettingsSheet';
import {Fab, RoleFace, usePolled} from './pieces';
import {Post} from './Post';
import {QuestionCard} from './Questions';
import ThreadScreen from './ThreadScreen';

/**
 * A PARTY'S PAGE, as a feed: the faces of who is in it, those at work first and glowing;
 * what needs you; the coordinator's last update; then a post for every thread. A post opens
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
  const [sheet, setSheet] = useState<'settings' | 'add' | 'crash' | 'post' | null>(null);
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
    nav.push(`thread-${th.id}`, () => <ThreadScreen partyId={id} threadId={th.id} title={th.title} agents={agents} onChanged={changed} />);
  const {questions = []} = data;
  const openQuestion = (q: PartyQuestion) => {
    const th = threads.find(x => x.id === q.id);
    if (th) openThread(th);
  };
  const feed = feedOf(data);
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
        <View style={{paddingHorizontal: 16, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: t.line}}>
          {!!error && <Text style={{color: t.error, paddingBottom: 8}}>{error}</Text>}
          {party.status === 'stalled' && (
            <Text style={{color: t.warn, backgroundColor: t.warnSoft, borderRadius: 12, padding: 12, marginBottom: 12, fontSize: 14}}>
              {`${party.note || 'It stopped making progress.'} Write to the coordinator to get it going again.`}
            </Text>
          )}
          {questions.map(q => (
            <QuestionCard key={q.id} question={q} onOpen={() => openQuestion(q)} onAnswered={changed} />
          ))}
          <Standing data={data} />
        </View>
        {feed.map(({thread, agent, by, session}) => (
          <Post key={thread.id} partyId={id} thread={thread} agent={agent} by={by} onOpen={() => (session ? openLoopChat(nav, session, thread.title) : openThread(thread))} onComments={() => openThread(thread)} />
        ))}
      </ScrollView>
      <Fab icon={SquarePen} label="New post" onPress={() => setSheet('post')} bottom={16 + insets.bottom} />
      <NewPostSheet open={sheet === 'post'} onClose={() => setSheet(null)} partyId={id} agents={agents} onPosted={changed} />
      <AddSheet open={sheet === 'add'} onClose={() => setSheet(null)} party={party} onAdded={changed} />
      <CrashSheet open={sheet === 'crash'} onClose={() => setSheet(null)} party={party} onCrashed={changed} />
      <PartySettingsSheet
        onCrash={() => setSheet('crash')}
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

/** Where the party stands: the result once there is one, else the coordinator's last update. */
function Standing({data: {party, updates = []}}: {data: PartyDetail}) {
  const t = useTheme();
  const [earlier, setEarlier] = useState(false);
  const over = !!party.summary && party.status === 'done';
  const [last, ...before] = over ? [{id: -1, headline: 'Finished', body: party.summary, finished: true, created_at: party.ended_at ?? party.updated_at}, ...updates] : updates;
  if (!last) {
    return <Text style={{color: t.muted, fontSize: 15, lineHeight: 22, paddingVertical: 8}}>The coordinator is making a plan. Its first update shows up here.</Text>;
  }
  return (
    <View style={{backgroundColor: t.surface, borderRadius: 14, padding: 14}}>
      <View style={{flexDirection: 'row', alignItems: 'center', marginBottom: 8}}>
        <RoleFace role="coordinator" size={26} />
        <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 13, marginLeft: 8}}>
          {`Coordinator · ${ago(last.created_at)}${party.coordinator_busy ? ' · working on the next step' : ''}`}
        </Text>
      </View>
      <Text style={{color: t.text, fontSize: 19, lineHeight: 26, fontWeight: '700'}}>{last.headline}</Text>
      <Body key={last.id} update={last} />
      {before.length > 0 && (
        <Pressable accessibilityRole="button" accessibilityLabel="Earlier updates" accessibilityState={{expanded: earlier}} hitSlop={8} onPress={() => setEarlier(o => !o)} style={{flexDirection: 'row', alignItems: 'center', marginTop: 12}}>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.accent, fontWeight: '600'}}>{`Earlier updates · ${before.length}`}</Text>
          {earlier ? <ChevronUp color={t.accent} size={18} /> : <ChevronDown color={t.accent} size={18} />}
        </Pressable>
      )}
      {earlier && before.map(u => <Earlier key={u.id} update={u} />)}
    </View>
  );
}

/** The text under a headline, cut where it is long. One that only repeats the headline is left out. */
function Body({update: u}: {update: PartyUpdate}) {
  const t = useTheme();
  const [whole, setWhole] = useState(false);
  const text = u.body.trim();
  if (!text || text.replace(/[*`#]/g, '').trim() === u.headline) return null;
  const long = text.length > 420 || text.split('\n').length > 9;
  return (
    <View style={{marginTop: 4}}>
      <View style={long && !whole ? {maxHeight: 170, overflow: 'hidden'} : undefined}>
        <Md text={text} />
      </View>
      {long && (
        <Pressable accessibilityRole="button" accessibilityLabel={whole ? 'Show less' : 'Read all'} hitSlop={8} onPress={() => setWhole(o => !o)} style={{paddingTop: 8}}>
          <Text style={{color: t.accent, fontWeight: '600'}}>{whole ? 'Show less' : 'Read all'}</Text>
        </Pressable>
      )}
    </View>
  );
}

function Earlier({update: u}: {update: PartyUpdate}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  return (
    <View style={{marginTop: 12}}>
      <Pressable accessibilityRole="button" accessibilityLabel={`Update ${u.headline}`} accessibilityState={{expanded: open}} onPress={() => setOpen(o => !o)} style={{flexDirection: 'row'}}>
        {u.finished ? <Check color={t.ok} size={16} style={{marginTop: 2}} /> : <View style={{width: 6, height: 6, borderRadius: 3, margin: 5, marginTop: 7, backgroundColor: t.faint}} />}
        <Text style={{flex: 1, color: t.text, fontSize: 14, lineHeight: 20, marginLeft: 8}}>{u.headline}</Text>
        <Text numberOfLines={1} style={{maxWidth: '30%', color: t.faint, fontSize: 12, marginLeft: 8, marginTop: 2}}>{ago(u.created_at)}</Text>
      </Pressable>
      {open && (
        <View style={{marginLeft: 24}}>
          <Body update={u} />
        </View>
      )}
    </View>
  );
}
