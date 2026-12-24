import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {
  Bot,
  CircleAlert,
  CircleCheck,
  FolderOpen,
  HelpCircle,
  MessagesSquare,
  Repeat,
  Trash2,
  X,
  Check,
} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import {dismissNotification, LoopNotification, notifications} from '../api/loops';
import type {Chat, Project, Todo} from '../api/types';
import {Sheet, SheetRow} from '../components/Sheet';
import {SwipeActions} from '../components/SwipeActions';
import {toast} from '../components/Toast';
import {usePref} from '../prefs';
import {partyData, usePartyData} from '../store';
import {ProjectIcon} from '../units/ProjectIcon';
import {SheetHeading} from '../units/sheets';
import {useTheme} from '../theme';
import {TodoRow, TodoSheet, useTodos} from '../todos/Todos';
import {agoText} from '../units/stats';
import {withTick} from '../haptics';
import {useNav} from '../nav';
import {partyOfNote} from '../api/parties';
import PartyRoomScreen from '../parties/PartyRoomScreen';
import {QuestionCard, useQuestions} from '../parties/Questions';
import HumanJudgingScreen from '../competitions/HumanJudging';

/**
 * FOR YOU (2026-12-06: "tab 3 is open todos and notifications"): what the parties ask, every project's open
 * todos, then what the loops reported after their runs, newest first. A notification is
 * "new" until this tab has been looked at since it arrived.
 */

/** The loops' notifications, read now and every minute, and how many are new. */
export function useNotifications() {
  const [items, setItems] = useState<LoopNotification[] | null>(null);
  const [error, setError] = useState('');
  const [seenId, setSeenId] = usePref<number>('foryou.seenNotification', 0);
  const load = useCallback(async () => {
    try {
      setItems(await notifications(30));
      setError('');
    } catch (e) {
      setError(errorText(e));
      setItems(x => x ?? []);
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 60000);
    return () => clearInterval(timer);
  }, [load]);
  const newest = (items ?? []).reduce((m, n) => Math.max(m, n.id), 0);
  const unseen = (items ?? []).filter(n => n.id > seenId).length;
  const markSeen = useCallback(() => {
    if (newest > seenId) setSeenId(newest);
  }, [newest, seenId, setSeenId]);
  return {items, error, load, unseen, seenId, markSeen};
}

/** How the tab is laid out: by type (todos, then notifications) or by project. */
export type ForYouView = {group: 'type' | 'project'; sort: 'newest' | 'oldest'};
export const DEFAULT_VIEW: ForYouView = {group: 'type', sort: 'newest'};
/** How many choices differ from the default: the Sort and group button's badge. */
export const viewActive = (v: ForYouView) =>
  Number(v.group !== DEFAULT_VIEW.group) + Number(v.sort !== DEFAULT_VIEW.sort);

/** Everything the tab shows, held by the screen that also draws its badge and its button. */
export function useForYou() {
  const todos = useTodos();
  const notes = useNotifications();
  const asked = useQuestions();
  const [view, setView] = usePref<ForYouView>('foryou.view', DEFAULT_VIEW);
  const [sorting, setSorting] = useState(false);
  return {todos, notes, asked, count: asked.questions.length + (todos.todos?.length ?? 0) + notes.unseen, view, setView, sorting, setSorting};
}

export type ForYouData = ReturnType<typeof useForYou>;

export function ForYou({
  data,
  active,
  onOpenChat,
  onOpenProject,
  onOpenLoop,
}: {
  data: ForYouData;
  /** Shown now: what it lists counts as seen. */
  active: boolean;
  onOpenChat: (p: Project, chat: Chat) => void;
  onOpenProject: (p: Project) => void;
  onOpenLoop: (id: string, name: string) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const {todos, notes, asked} = data;
  // "competition:<project>:<slug>:<round>": a round waiting for your scores (competition_human.py).
  const judging = (n: LoopNotification) => {
    const m = /^competition:([^:]+):([^:]+):(\d+)$/.exec(n.loop_id);
    return m ? {projectId: m[1], slug: m[2], round: Number(m[3])} : null;
  };
  const openNote = (n: LoopNotification) => {
    const j = judging(n);
    if (j) return nav.push(`human-${j.slug}-${j.round}`, () => <HumanJudgingScreen {...j} title={n.loop_name} />);
    const party = partyOfNote(n.loop_id);
    if (party) return nav.push(`party-${party}`, () => <PartyRoomScreen id={party} title={n.loop_name} />);
    if (n.chat_id) openChatById(n.chat_id);
  };
  const {projects} = usePartyData();
  const face = (id?: string | null, name = '') => {
    const p = projects.find(x => x.id === id);
    return p ? <ProjectIcon project={p} size={AVATAR} /> : <Blank name={name} />;
  };
  const [todo, setTodo] = useState<Todo | null>(null);
  // A long press: everything else a todo or a notification can do.
  const [todoMenu, setTodoMenu] = useState<Todo | null>(null);
  const [noteMenu, setNoteMenu] = useState<LoopNotification | null>(null);
  const [sure, setSure] = useState(false);
  const closeMenus = () => {
    setTodoMenu(null);
    setNoteMenu(null);
    setSure(false);
  };
  const projectOf = async (id: string | null) =>
    !id ? null : partyData().projects.find(x => x.id === id) ?? (await api.project(id)).project;
  const [refreshing, setRefreshing] = useState(false);
  // What was new when the tab opened stays marked while you look at it.
  const [newSince, setNewSince] = useState(notes.seenId);
  const {markSeen, seenId} = notes;
  useEffect(() => {
    if (!active) setNewSince(seenId);
  }, [active, seenId]);
  useEffect(() => {
    if (active) markSeen();
  }, [active, markSeen]);

  const openChatById = async (chatId: string) => {
    try {
      const {chat} = await api.chat(chatId);
      const p =
        partyData().projects.find(x => x.id === chat.project_id) ??
        (await api.project(chat.project_id)).project;
      onOpenChat(p, chat);
    } catch (e) {
      toast(`Could not open it: ${errorText(e)}`);
    }
  };

  const {view} = data;
  const order = (a: number, b: number) => (view.sort === 'newest' ? b - a : a - b);
  const list = [...(todos.todos ?? [])].sort((a, b) => order(a.created_at, b.created_at));
  const items = [...(notes.items ?? [])].sort((a, b) => order(a.created_at, b.created_at));

  const removeTodo = async (x: Todo) => {
    try {
      await api.deleteTodo(x.id);
    } catch (e) {
      toast(`Not deleted: ${errorText(e)}`);
    }
    todos.load();
  };
  const dismiss = async (n: LoopNotification) => {
    try {
      await dismissNotification(n.id);
    } catch (e) {
      toast(`Not dismissed: ${errorText(e)}`);
    }
    notes.load();
  };

  // Swipe left: Delete (asks once) or Dismiss. Swipe a todo right: hand it to an agent.
  const todoRow = (x: Todo) => (
    <SwipeActions
      key={x.id}
      actions={[{label: 'Delete', icon: Trash2, danger: true, onPress: () => removeTodo(x)}]}>
      <View style={{paddingHorizontal: 12}}>
        <TodoRow
          todo={x}
          showProject
          onOpen={() => setTodo(x)}
          onDone={() => todos.close(x)}
          onSend={() => todos.send(x)}
          onLongPress={withTick(() => setTodoMenu(x))}
          avatar={face(x.project_id, x.project_name)}
        />
      </View>
    </SwipeActions>
  );
  const noteRow = (n: LoopNotification) => (
    <SwipeActions key={n.id} actions={[{label: 'Dismiss', icon: X, onPress: () => dismiss(n)}]}>
      <NotificationRow
        note={n}
        fresh={n.id > newSince}
        onPress={n.chat_id || judging(n) || partyOfNote(n.loop_id) ? () => openNote(n) : undefined}
        onLongPress={withTick(() => setNoteMenu(n))}
        avatar={face(n.project_id, n.loop_name)}
      />
    </SwipeActions>
  );

  // By project: each project's todos, then its notifications, the projects in the order
  // of their newest (or oldest) item.
  type Group = {
    key: string;
    name: string;
    projectId: string | null;
    todos: Todo[];
    notes: LoopNotification[];
    at: number;
  };
  const groups: Group[] = [];
  if (view.group === 'project') {
    const byKey = new Map<string, Group>();
    const add = (key: string, name: string, projectId: string | null, at: number) => {
      let g = byKey.get(key);
      if (!g) {
        g = {key, name, projectId, todos: [], notes: [], at};
        byKey.set(key, g);
        groups.push(g);
      }
      return g;
    };
    const nameOf = (id?: string | null) => projects.find(p => p.id === id)?.name;
    for (const x of list)
      add(
        x.project_id ?? `name:${x.project_name}`,
        nameOf(x.project_id) ?? (x.project_name || 'No project'),
        x.project_id,
        x.created_at,
      ).todos.push(x);
    for (const n of items)
      add(
        n.project_id ?? `loop:${n.loop_id}`,
        nameOf(n.project_id) ?? n.loop_name,
        n.project_id ?? null,
        n.created_at,
      ).notes.push(n);
    // A group's place is its first item's in the chosen order: lists are already sorted.
    for (const g of groups)
      g.at = [...g.todos.map(x => x.created_at), ...g.notes.map(n => n.created_at)].sort(order)[0];
    groups.sort((a, b) => order(a.at, b.at));
  }

  return (
    <ScrollView
      contentContainerStyle={{paddingBottom: 24}}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={async () => {
            setRefreshing(true);
            await Promise.all([todos.load(), notes.load(), asked.load()]);
            setRefreshing(false);
          }}
        />
      }>
      {asked.questions.length > 0 && (
        <>
          <Heading text={`Questions · ${asked.questions.length}`} />
          <View style={{paddingHorizontal: 12}}>
            {asked.questions.map(q => (
              <QuestionCard
                key={q.id}
                question={q}
                from
                onOpen={() => nav.push(`party-${q.party_id}`, () => <PartyRoomScreen id={q.party_id} title={q.party_title} />)}
                onAnswered={asked.load}
              />
            ))}
          </View>
        </>
      )}
      {view.group === 'project' ? (
        todos.todos === null && notes.items === null ? null : groups.length === 0 ? (
          <Text style={{color: t.muted, padding: 16}}>
            Nothing waiting on you, and no loop has reported yet.
          </Text>
        ) : (
          groups.map(g => (
            <View key={g.key}>
              <Heading
                text={[
                  g.name,
                  g.todos.length ? `${g.todos.length} ${g.todos.length === 1 ? 'todo' : 'todos'}` : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              />
              {g.todos.map(todoRow)}
              {g.notes.map(noteRow)}
            </View>
          ))
        )
      ) : (
        <>
          <Heading text={list.length ? `Todos · ${list.length}` : 'Todos'} />
          {todos.todos === null ? null : list.length === 0 ? (
            <Text style={{color: t.muted, paddingHorizontal: 16, paddingBottom: 8}}>
              {todos.error || 'Nothing waiting on you.'}
            </Text>
          ) : (
            list.map(todoRow)
          )}
          <Heading text="Notifications" />
          {notes.items === null ? null : items.length === 0 ? (
            <Text style={{color: t.muted, paddingHorizontal: 16}}>
              {notes.error || 'No loop has reported yet.'}
            </Text>
          ) : (
            items.map(noteRow)
          )}
        </>
      )}
      <ForYouViewSheet
        open={data.sorting}
        onClose={() => data.setSorting(false)}
        view={view}
        onChange={data.setView}
      />
      <Sheet open={!!todoMenu} onClose={closeMenus} title={todoMenu?.text}>
        {todoMenu?.kind === 'decision' ? (
          <SheetRow icon={HelpCircle} label="Answer" onPress={() => (setTodo(todoMenu), closeMenus())} />
        ) : (
          <SheetRow
            icon={Check}
            label="Mark done"
            onPress={() => (todoMenu && todos.close(todoMenu), closeMenus())}
          />
        )}
        {todoMenu?.kind !== 'decision' && todoMenu?.agent?.status !== 'working' && (
          <SheetRow
            icon={Bot}
            label="Hand to an agent"
            detail="A chat in its project does it"
            onPress={() => (todoMenu && todos.send(todoMenu), closeMenus())}
          />
        )}
        {!!todoMenu?.agent?.chat_id && (
          <SheetRow
            icon={MessagesSquare}
            label="Open the agent's chat"
            onPress={() => (openChatById(todoMenu.agent!.chat_id), closeMenus())}
          />
        )}
        {!!todoMenu?.project_id && (
          <SheetRow
            icon={FolderOpen}
            label={`Open ${todoMenu.project_name || 'its project'}`}
            onPress={async () => {
              const id = todoMenu.project_id;
              closeMenus();
              try {
                const p = await projectOf(id);
                if (p) onOpenProject(p);
              } catch (e) {
                toast(`Could not open it: ${errorText(e)}`);
              }
            }}
          />
        )}
        <SheetRow
          icon={Trash2}
          danger
          label={sure ? 'Tap again to delete it' : 'Delete'}
          detail={sure ? undefined : 'Gone without being done'}
          onPress={async () => {
            if (!sure) return setSure(true);
            const x = todoMenu;
            closeMenus();
            if (x) removeTodo(x);
          }}
        />
      </Sheet>
      <Sheet open={!!noteMenu} onClose={closeMenus} title={noteMenu?.title || noteMenu?.loop_name}>
        {!!noteMenu?.chat_id && (
          <SheetRow
            icon={MessagesSquare}
            label="Open the run"
            onPress={() => (openChatById(noteMenu.chat_id as string), closeMenus())}
          />
        )}
        {noteMenu && judging(noteMenu) ? (
          <SheetRow icon={Repeat} label="Judge the round" onPress={() => (openNote(noteMenu), closeMenus())} />
        ) : (
          <SheetRow
            icon={Repeat}
            label={`Open ${noteMenu?.loop_name || 'the loop'}`}
            onPress={() => (noteMenu && onOpenLoop(noteMenu.loop_id, noteMenu.loop_name), closeMenus())}
          />
        )}
        <SheetRow
          icon={X}
          label="Dismiss"
          onPress={async () => {
            const x = noteMenu;
            closeMenus();
            if (x) dismiss(x);
          }}
        />
      </Sheet>
      <TodoSheet
        todo={todo}
        onClose={() => setTodo(null)}
        onDone={(x, answer) => {
          setTodo(null);
          todos.close(x, answer);
        }}
        onSend={x => {
          setTodo(null);
          todos.send(x);
        }}
        onOpenChat={chatId => {
          setTodo(null);
          openChatById(chatId);
        }}
        onChanged={todos.load}
      />
    </ScrollView>
  );
}

function Heading({text}: {text: string}) {
  const t = useTheme();
  return (
    <Text
      numberOfLines={1}
      style={{
        color: t.muted,
        fontSize: 13,
        fontWeight: '700',
        paddingHorizontal: 16,
        paddingTop: 16,
        paddingBottom: 6,
      }}>
      {text}
    </Text>
  );
}

const AVATAR = 40;

/** No project to show: the first letter of what it is, on a plain square. */
function Blank({name}: {name: string}) {
  const t = useTheme();
  return (
    <View
      style={{
        width: AVATAR,
        height: AVATAR,
        borderRadius: 10,
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: t.surfaceHigh,
      }}>
      <Text numberOfLines={1} style={{color: t.muted, fontWeight: '700', fontSize: 16}}>
        {(name.trim()[0] || '?').toUpperCase()}
      </Text>
    </View>
  );
}

function NotificationRow({
  note,
  fresh,
  onPress,
  onLongPress,
  avatar,
}: {
  note: LoopNotification;
  fresh: boolean;
  onPress?: () => void;
  onLongPress: () => void;
  avatar: React.ReactNode;
}) {
  const t = useTheme();
  const Icon = note.ok ? CircleCheck : CircleAlert;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${note.loop_name}: ${note.title}`}
      onPress={onPress}
      onLongPress={onLongPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        paddingHorizontal: 16,
        paddingVertical: 10,
        backgroundColor: pressed ? t.surfaceHigh : fresh ? t.accentSoft : 'transparent',
      })}>
      <View>
        {avatar}
        {/* How the run went, on the icon's corner. */}
        <View
          style={{
            position: 'absolute',
            right: -4,
            bottom: -4,
            borderRadius: 10,
            backgroundColor: t.bg,
            padding: 1,
          }}>
          <Icon color={note.ok ? t.accent : t.error} size={16} />
        </View>
      </View>
      <View style={{flex: 1, marginLeft: 12}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
            {note.title || note.loop_name}
          </Text>
          <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginLeft: 6}}>
            {agoText(note.created_at)}
          </Text>
        </View>
        <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
          {note.loop_name}
        </Text>
        {!!note.body && (
          <Text numberOfLines={2} style={{color: t.text, fontSize: 13, marginTop: 2}}>
            {note.body}
          </Text>
        )}
      </View>
    </Pressable>
  );
}

/** Sort and group, in one sheet (app-design: options behind one button, with a Reset). */
function ForYouViewSheet({
  open,
  onClose,
  view,
  onChange,
}: {
  open: boolean;
  onClose: () => void;
  view: ForYouView;
  onChange: (v: ForYouView) => void;
}) {
  const t = useTheme();
  const changed = viewActive(view) > 0;
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Sort and group"
      action={
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Reset"
          disabled={!changed}
          onPress={() => onChange(DEFAULT_VIEW)}
          hitSlop={8}
          style={{paddingHorizontal: 8, paddingVertical: 4, opacity: changed ? 1 : 0.35}}>
          <Text style={{color: t.accent, fontWeight: '600', fontSize: 15}}>Reset</Text>
        </Pressable>
      }>
      <SheetHeading text="Group" />
      <SheetRow
        label="Todos, then notifications"
        selected={view.group === 'type'}
        onPress={() => onChange({...view, group: 'type'})}
      />
      <SheetRow
        label="By project"
        selected={view.group === 'project'}
        onPress={() => onChange({...view, group: 'project'})}
      />
      <SheetHeading text="Sort" />
      <SheetRow
        label="Newest first"
        selected={view.sort === 'newest'}
        onPress={() => onChange({...view, sort: 'newest'})}
      />
      <SheetRow
        label="Oldest first"
        selected={view.sort === 'oldest'}
        onPress={() => onChange({...view, sort: 'oldest'})}
      />
    </Sheet>
  );
}
