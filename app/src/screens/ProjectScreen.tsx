import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {EllipsisVertical, MessageSquarePlus, Plus} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Agent, Card, Chat, Project, Request, Todo} from '../api/types';
import {AnsweredList, DeferredList, RequestCard, SecretCard, SessionRow} from '../requests/Sections';
import {AddTodoSheet, TodoRow, TodoSheet, useTodos} from '../todos/Todos';
import type {Loop} from '../api/loops';
import {LoopsSection, useProjectLoops} from '../loops/LoopsSection';
import type {CompetitionSummary} from '../api/competitions';
import type {Party} from '../api/parties';
import {PartiesSection, useParties} from '../parties/PartiesSection';
import {CompetitionsSection, useProjectCompetitions} from '../competitions/CompetitionsSection';
import {ChatRow} from '../components/ChatRow';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {markSeen} from '../seen';
import {partyData, refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {IconSheet, UnitMenuSheet} from '../units/sheets';
import {ProjectIcon} from '../units/ProjectIcon';
import {isWorking, unitLevel} from '../units/stats';
import ChatScreen from './ChatScreen';

/** Open a chat, or a new one in [project], with [draft] in its box. */
export function openChat(nav: ReturnType<typeof useNav>, project: Project, chat?: Chat, draft?: string) {
  nav.push(`chat-${chat?.id ?? 'new'}`, () => (
    <ChatScreen chatId={chat?.id} projectId={project.id} projectName={project.name} title={chat?.title} initialDraft={draft} />
  ));
}

type Session = {chat: Chat; agent?: undefined} | {agent: Agent; chat?: undefined};

/** A project's sessions in one order: waiting on you, then working, then the newest. */
export function sessionsOf(chats: Chat[], agents: Agent[]): Session[] {
  const rank = (s: Session) =>
    s.agent ? (s.agent.status === 'needs_you' ? 0 : s.agent.status === 'working' ? 1 : 2) : s.chat.busy ? 1 : 2;
  const at = (s: Session) => (s.agent ? s.agent.seen_at : s.chat.updated_at);
  return [...agents.map(agent => ({agent})), ...chats.map(chat => ({chat}))].sort((a, b) => rank(a) - rank(b) || at(b) - at(a));
}

/**
 * A PROJECT ON ONE PAGE (Gus's ProjectPage): who it is (its character; a tap edits it),
 * what its agents ask of you (drops for a secret or a file, open requests answered in
 * place, then the answered ones folded), secrets, then its sessions. Empty sections are
 * left out.
 *
 * SESSIONS ARE ONE LIST. A chat begun in Party and a session begun in a terminal or Remote
 * Control are both Claude Code sessions in this folder, and the user (2026-12-02) could not
 * tell why the page had two lists. Each line's icon says where a tap goes: a chat here,
 * Remote Control, or nowhere. One FAB, New chat; the ⋮ holds the unit's menu. Polls every 5 s while shown.
 */
export default function ProjectScreen({
  projectId,
  onOpenChat,
  selectedChat,
  onBack,
  onOpenLoop,
  onOpenCompetition,
  onOpenParty,
}: {
  projectId: string;
  /** Where a chat opens (the wide layout's page beside this list); by default it is pushed. */
  onOpenChat?: (p: Project, chat?: Chat) => void;
  /** The chat that page shows, marked in the list. */
  selectedChat?: string;
  /** A back arrow that does this (to the grid, in the wide layout). */
  onBack?: () => void;
  /** Where a loop opens (the wide layout's page); by default it is pushed. */
  onOpenLoop?: (l: Loop) => void;
  /** Where a competition opens (the wide layout's page); by default it is pushed. */
  onOpenCompetition?: (c: CompetitionSummary) => void;
  /** Where a party opens (the wide layout's page); by default it is pushed. */
  onOpenParty?: (p: Party) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const openHere = onOpenChat ?? ((x: Project, chat?: Chat) => openChat(nav, x, chat));
  const insets = useSafeAreaInsets();
  const party = usePartyData();
  const [project, setProject] = useState<Project | null>(partyData().projects.find(p => p.id === projectId) ?? null);
  const [chats, setChats] = useState<Chat[] | null>(null);
  const [requests, setRequests] = useState<Request[]>([]);
  const [deferred, setDeferred] = useState<Request[]>([]);
  const [secrets, setSecrets] = useState<Card[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [menu, setMenu] = useState(false);
  const [editing, setEditing] = useState(false);
  // What this project's agent loops left you (2026-12-05).
  const todos = useTodos(projectId);
  const [todo, setTodo] = useState<Todo | null>(null);
  const [allTodos, setAllTodos] = useState(false);
  const [adding, setAdding] = useState(false);
  // Its loops (docs/loops.md): the recurring agent runs that work this project.
  const loops = useProjectLoops(projectId);
  // Its competitions: Kaggle-style boards the `compete` skill writes into the folder.
  const competitions = useProjectCompetitions(projectId);
  // Its parties: a goal worked by a coordinator and its agents, with a forum.
  const parties = useParties(projectId);

  const load = useCallback(async () => {
    try {
      const d = await api.project(projectId);
      setProject(d.project);
      setChats(d.chats);
      setRequests(d.requests ?? []);
      setDeferred(d.deferred ?? []);
      setSecrets((d.secrets ?? []).filter(c => (c.status ?? 'open') === 'open'));
      setAgents((d.agents ?? []).filter(a => a.status !== 'ended'));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [projectId]);

  useEffect(() => {
    markSeen(projectId);
    load();
    const timer = setInterval(load, 5000);
    return () => {
      clearInterval(timer);
      markSeen(projectId);
    };
  }, [projectId, load]);

  // A pin, a default or a new icon chosen elsewhere shows here at once.
  const shared = party.projects.find(p => p.id === projectId);
  const p = shared && project ? {...project, ...shared} : project ?? shared ?? null;
  const isDefault = party.settings.default_project === projectId;

  if (!p) {
    return (
      <View style={{flex: 1, backgroundColor: t.bg}}>
        <Header title="Project" />
        {error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}
      </View>
    );
  }

  const open = requests.filter(r => r.status === 'open');
  const closed = requests.filter(r => r.status !== 'open');
  // After an answer: this page, and the party's badges.
  const changed = () => {
    load();
    refresh();
  };
  const sessions = sessionsOf(chats ?? [], agents);
  const openTodos = [...(todos.todos ?? [])].sort((a, b) => b.created_at - a.created_at);
  const subtitle = [
    open.length ? `${open.length} ${open.length === 1 ? 'request' : 'requests'}` : null,
    openTodos.length ? `${openTodos.length} ${openTodos.length === 1 ? 'todo' : 'todos'}` : null,
    sessions.length ? `${sessions.length} ${sessions.length === 1 ? 'session' : 'sessions'}` : null,
    isWorking(p) ? 'working' : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={p.name}
        onBack={onBack}
        subtitle={subtitle || undefined}
        actions={<IconAction icon={EllipsisVertical} label="More" onPress={() => setMenu(true)} />}
      />
      <ScrollView
        contentContainerStyle={{paddingBottom: 96 + insets.bottom}}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={async () => {
              setRefreshing(true);
              await Promise.all([load(), loops.load(), parties.load(), competitions.load()]);
              setRefreshing(false);
            }}
          />
        }>
        {!!error && <Text style={{color: t.error, paddingHorizontal: 16, paddingTop: 10}}>{error}</Text>}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Change icon"
          onPress={() => setEditing(true)}
          style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingTop: 14, paddingBottom: 4}}>
          <ProjectIcon project={p} size={56} />
          <View style={{flex: 1, marginLeft: 12}}>
            <Text numberOfLines={1} style={{color: t.text, fontSize: 15, fontWeight: '600'}}>
              {`Level ${unitLevel(p)}`}
            </Text>
            <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
              {`${p.machine} · ${p.path}`}
            </Text>
            {p.missing && (
              <Text numberOfLines={2} style={{color: t.warn, fontSize: 13, marginTop: 2}}>
                The folder is missing on the server's machine. Archive the project, or put the folder back.
              </Text>
            )}
          </View>
        </Pressable>
        {/* What is left to do here (2026-12-05: "I want to see the todos when I click on
            a project icon"): first on the page, the newest three until Show all. Shown
            empty too, with a todos server, since it is the project's list to add to. */}
        {(openTodos.length > 0 || todos.enabled) && (
          <View style={{paddingHorizontal: 12, paddingTop: 12}}>
            <View style={{flexDirection: 'row', alignItems: 'center'}}>
              <View style={{flex: 1}}>
                <Heading text={openTodos.length ? `Todos · ${openTodos.length} open` : 'Todos'} />
              </View>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Add a todo"
                hitSlop={10}
                onPress={() => setAdding(true)}
                style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingBottom: 8}}>
                <Plus color={t.accent} size={18} />
                <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', marginLeft: 4}}>Add</Text>
              </Pressable>
            </View>
            {openTodos.length === 0 && (
              <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4, paddingBottom: 4}}>Nothing to do here. Add one, and swipe it right to hand it to an agent.</Text>
            )}
            {(allTodos ? openTodos : openTodos.slice(0, TODOS_SHOWN)).map(x => (
              <TodoRow key={`todo-${x.id}`} todo={x} onOpen={() => setTodo(x)} onDone={() => todos.close(x)} onSend={() => todos.send(x)} />
            ))}
            {openTodos.length > TODOS_SHOWN && (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={allTodos ? 'Show fewer todos' : `Show all ${openTodos.length} todos`}
                onPress={() => setAllTodos(a => !a)}
                style={{paddingHorizontal: 4, paddingVertical: 10}}>
                <Text style={{color: t.accent, fontWeight: '600'}}>{allTodos ? 'Show fewer' : `Show all ${openTodos.length}`}</Text>
              </Pressable>
            )}
          </View>
        )}
        <LoopsSection projectId={p.id} projectName={p.name} state={loops} onOpenLoop={onOpenLoop} />
        <PartiesSection projectId={p.id} state={parties} onOpen={onOpenParty} />
        <CompetitionsSection projectId={p.id} state={competitions} onOpen={onOpenCompetition} />
        {(open.length > 0 || deferred.length > 0 || closed.length > 0) && (
          <View style={{paddingHorizontal: 12, paddingTop: 12}}>
            <Heading text={open.length ? `Requests · ${open.length} open` : 'Requests'} />
            {open.map(r => (
              <RequestCard key={`req-${r.id}`} request={r} onChanged={changed} />
            ))}
            <DeferredList requests={deferred} onChanged={changed} />
            <AnsweredList requests={closed} />
          </View>
        )}
        {secrets.length > 0 && (
          <View style={{paddingHorizontal: 12, paddingTop: 12}}>
            <Heading text="Secrets" />
            {secrets.map(c => (
              <SecretCard key={`secret-${c.id}`} card={c} onChanged={changed} />
            ))}
          </View>
        )}
        <View style={{paddingHorizontal: 12, paddingTop: 12}}>
          <Heading text={sessions.length ? `Sessions · ${sessions.length}` : 'Sessions'} />
          {chats === null ? (
            <View style={{paddingVertical: 24}}>
              <Loading />
            </View>
          ) : sessions.length === 0 ? (
            <Text style={{color: t.muted, paddingHorizontal: 4}}>None yet. New chat starts a Claude Code session here.</Text>
          ) : (
            sessions.map(s =>
              s.chat ? (
                <ChatRow key={`chat-${s.chat.id}`} compact chat={s.chat} selected={s.chat.id === selectedChat} onPress={() => openHere(p, s.chat)} onChanged={load} />
              ) : (
                <SessionRow key={`agent-${s.agent.session_id}`} agent={s.agent} />
              ),
            )
          )}
        </View>
      </ScrollView>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="New chat"
        onPress={() => openHere(p)}
        style={{
          position: 'absolute',
          right: 16,
          bottom: 16 + insets.bottom,
          flexDirection: 'row',
          alignItems: 'center',
          backgroundColor: t.accent,
          borderRadius: 16,
          paddingHorizontal: 18,
          paddingVertical: 14,
          elevation: 4,
        }}>
        <MessageSquarePlus color={t.onAccent} size={20} />
        <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', marginLeft: 8, fontSize: 15}}>New chat</Text>
      </Pressable>
      <UnitMenuSheet
        project={menu ? p : null}
        isDefault={isDefault}
        hideNewChat
        onClose={() => setMenu(false)}
        onNewChat={x => openHere(x)}
        onEdit={() => setEditing(true)}
        onArchived={nav.pop}
      />
      <IconSheet project={editing ? p : null} onClose={() => setEditing(false)} />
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
          openHere(p, (chats ?? []).find(c => c.id === chatId) ?? ({id: chatId, title: ''} as Chat));
        }}
        onChanged={() => {
          changed();
          todos.load();
        }}
      />
      <AddTodoSheet
        open={adding}
        onClose={() => setAdding(false)}
        onAdd={async text => {
          await api.addTodo(p.id, text);
          await todos.load();
          refresh();
        }}
      />
    </View>
  );
}

/** Todos shown before Show all, so a long list does not push the sessions off the page. */
const TODOS_SHOWN = 3;

function Heading({text}: {text: string}) {
  const t = useTheme();
  return (
    <Text numberOfLines={1} style={{color: t.text, fontSize: 14, fontWeight: '700', paddingHorizontal: 4, paddingBottom: 8}}>
      {text}
    </Text>
  );
}
