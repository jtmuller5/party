import React, {useCallback, useState} from 'react';
import {Alert, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {Check, ChevronDown, ChevronRight, ChevronUp, Clock, LucideIcon, MessageCircle, MessagesSquare, Settings2, TriangleAlert, Users, X} from 'lucide-react-native';

import {agentStatus, partiesApi, Party, PartyAgent, PartyDetail, PartyQuestion, PartyThread, PartyUpdate, roomLine, tasksOf} from '../api/parties';
import {errorText} from '../api/client';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading, Md} from '../components/ui';
import {Button, Field, Note} from '../loops/loop/form';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import ProjectScreen from '../screens/ProjectScreen';
import {useSafeAreaInsets} from '../safeArea';
import {Theme, useTheme} from '../theme';
import {ago} from '../units/stats';
import CrewScreen from './CrewScreen';
import ForumScreen from './ForumScreen';
import {PartySettingsSheet} from './PartySettingsSheet';
import {Fab, lookOf, RoleFace, usePolled} from './pieces';
import {QuestionCard} from './Questions';
import ThreadScreen from './ThreadScreen';

const DONE_SHOWN = 4;

/**
 * A PARTY'S PAGE, for a glance: what needs you, where it stands in the coordinator's words,
 * who is working on what, and what is done. What the agents say to each other is in the
 * forum, and the coordinator is one tap away.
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
  const [sheet, setSheet] = useState<'settings' | 'add' | 'crash' | null>(null);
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
  const {now, next, done} = tasksOf(data);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={party.title}
        subtitle={roomLine(data)}
        titleLabel={`Open the project ${party.project_name}`}
        onTitle={() => (onOpenProject ? onOpenProject(party.project_id) : nav.push(`project-${party.project_id}`, () => <ProjectScreen projectId={party.project_id} />))}
        actions={
          <>
            <IconAction icon={MessagesSquare} label="Forum" onPress={() => nav.push(`forum-${id}`, () => <ForumScreen id={id} onChanged={changed} />)} />
            <IconAction icon={Users} label="Agents" onPress={() => nav.push(`crew-${id}`, () => <CrewScreen id={id} onChanged={changed} />)} />
            <IconAction icon={Settings2} label="Party settings" onPress={() => setSheet('settings')} />
          </>
        }
      />
      <ScrollView
        contentContainerStyle={{paddingHorizontal: 16, paddingTop: 14, paddingBottom: 96 + insets.bottom}}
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
        <View style={{marginTop: 12}}>
          <Button kind="outline" label="Add a question or theme" onPress={() => setSheet('add')} />
        </View>
        {now.length > 0 && <Title text="Working now" />}
        {now.map(({thread, agent}) => (
          <Working key={thread.id} thread={thread} agent={agent} onPress={() => openThread(thread)} />
        ))}
        {next.length > 0 && <Title text="Up next" />}
        {next.map(({thread, agent}) => (
          <TaskLine key={thread.id} icon={Clock} color={t.muted} text={thread.title} note={agent?.name} onPress={() => openThread(thread)} />
        ))}
        {done.length > 0 && <Done tasks={done} onOpen={openThread} />}
        <Goal party={party} />
      </ScrollView>
      <Fab icon={MessageCircle} label="Coordinator" onPress={() => openLoopChat(nav, party.coordinator_chat, 'Coordinator')} bottom={16 + insets.bottom} />
      <AddSheet open={sheet === 'add'} onClose={() => setSheet(null)} party={party} onAdded={changed} />
      <CrashSheet open={sheet === 'crash'} onClose={() => setSheet(null)} party={party} onCrashed={changed} />
      <PartySettingsSheet
        onCrash={() => setSheet('crash')}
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
          Everybody stops right where they are. Three critics who had no part in it go over the work and leave notes. Then the agents start again with a clean head and those notes. Files, branches and the forum stay.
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

function Title({text}: {text: string}) {
  const t = useTheme();
  return <Text style={{color: t.muted, fontSize: 14, fontWeight: '700', marginTop: 22, marginBottom: 6}}>{text}</Text>;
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

/** One agent at work: the task, who has it, and what it last said it was doing. */
function Working({thread: th, agent: a, onPress}: {thread: PartyThread; agent?: PartyAgent; onPress: () => void}) {
  const t = useTheme();
  const status = a?.status ?? 'working';
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Task ${th.title}, ${agentStatus(status)}`}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', paddingVertical: 8, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <RoleFace role={a?.role ?? 'engineer'} look={lookOf(a)} size={38} />
      <View style={{flex: 1, marginLeft: 12}}>
        <Text numberOfLines={2} style={{color: t.text, fontSize: 16, fontWeight: '600'}}>
          {th.title}
        </Text>
        <Text numberOfLines={1} style={{color: a?.check_state === 'flag' ? t.warn : t.accent, fontSize: 13, marginTop: 2}}>
          {[a?.name, a?.check_state === 'flag' && status === 'working' ? 'fixing what its checker found' : agentStatus(status).toLowerCase()].filter(Boolean).join(' · ')}
        </Text>
        {!!a?.doing && (
          <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, lineHeight: 18, marginTop: 2}}>
            {a.doing}
          </Text>
        )}
      </View>
    </Pressable>
  );
}

function outcome(t: Theme, a?: PartyAgent): {icon: LucideIcon; color: string; note?: string} {
  if (a?.status === 'failed') return {icon: X, color: t.error, note: 'Failed'};
  if (a?.status === 'stopped') return {icon: X, color: t.muted, note: 'Stopped'};
  if (a?.check_state === 'flag') return {icon: TriangleAlert, color: t.warn, note: 'In doubt'};
  return {icon: Check, color: t.ok};
}

function Done({tasks, onOpen}: {tasks: {thread: PartyThread; agent?: PartyAgent}[]; onOpen: (th: PartyThread) => void}) {
  const t = useTheme();
  const [all, setAll] = useState(false);
  const shown = all || tasks.length <= DONE_SHOWN + 1 ? tasks : tasks.slice(0, DONE_SHOWN);
  return (
    <>
      <Title text={`Done · ${tasks.length}`} />
      {shown.map(({thread, agent}) => (
        <TaskLine key={thread.id} {...outcome(t, agent)} text={thread.title} onPress={() => onOpen(thread)} />
      ))}
      {tasks.length > DONE_SHOWN + 1 && (
        <Pressable accessibilityRole="button" accessibilityLabel={all ? 'Show fewer' : 'Show all done'} hitSlop={6} onPress={() => setAll(o => !o)} style={{paddingVertical: 8, paddingLeft: 30}}>
          <Text style={{color: t.accent, fontWeight: '600'}}>{all ? 'Show fewer' : `Show all ${tasks.length}`}</Text>
        </Pressable>
      )}
    </>
  );
}

function TaskLine({icon: Icon, color, text, note, onPress}: {icon: LucideIcon; color: string; text: string; note?: string; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Task ${text}${note ? `, ${note}` : ''}`} onPress={onPress} style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingVertical: 8, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <Icon color={color} size={18} strokeWidth={2.5} />
      <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, marginLeft: 12}}>
        {text}
      </Text>
      {!!note && (
        <Text numberOfLines={1} style={{flexShrink: 0, maxWidth: '40%', color, fontSize: 13, marginLeft: 8}}>
          {note}
        </Text>
      )}
    </Pressable>
  );
}

/** What you asked for, on one line until you want all of it. */
function Goal({party: p}: {party: Party}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={open ? 'Hide the goal' : 'Show the goal'} accessibilityState={{expanded: open}} onPress={() => setOpen(o => !o)} style={{marginTop: 22}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Text style={{flex: 1, color: t.muted, fontSize: 14, fontWeight: '700'}}>What you asked for</Text>
        <Chevron color={t.muted} size={18} />
      </View>
      <Text numberOfLines={open ? undefined : 1} style={{color: t.text, fontSize: 15, lineHeight: 21, marginTop: 6}}>
        {p.goal}
      </Text>
    </Pressable>
  );
}
