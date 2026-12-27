import React, {useMemo, useState} from 'react';
import {Pressable, Text, useWindowDimensions, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {Bell, FolderPlus, LayoutGrid, LucideIcon, MessagesSquare, PartyPopper, Plus, Settings as Gear, SlidersHorizontal, Trophy} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Chat, Project} from '../api/types';
import {NewProjectSheet} from '../components/NewProjectSheet';
import {Sheet, SheetRow} from '../components/Sheet';
import {SplitPane} from '../components/SplitPane';
import {toast} from '../components/Toast';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useDeepLinks} from '../deepLinks';
import {Chats, chatsLine, useChats} from '../chats/Chats';
import {useForYou} from '../foryou/ForYou';
import ForYouScreen from '../foryou/ForYouScreen';
import {Navigator, useNav} from '../nav';
import {usePref} from '../prefs';
import {useSeen} from '../seen';
import {partyData, refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {FilterSheet, IconSheet, UnitMenuSheet} from '../units/sheets';
import {applyFilter, cleanFilter, DEFAULT_FILTER, filterActive, needsYou, UnitFilter} from '../units/stats';
import {UnitsGrid} from '../units/UnitsGrid';
import {PaneContext} from '../wide';
import LoopScreen from '../loops/LoopScreen';
import CompetitionScreen from '../competitions/CompetitionScreen';
import {judgingOfNote, partyOfNote, waitsForYou} from '../api/parties';
import HumanJudgingScreen from '../competitions/HumanJudging';
import {useParties} from '../parties/PartiesSection';
import PartiesScreen from '../parties/PartiesScreen';
import PartyRoomScreen from '../parties/PartyRoomScreen';
import ChatScreen from './ChatScreen';
import {ModelScreen, ModelView} from '../competitions/Models';
import type {ModelStats} from '../api/competitions';
import {ActiveCompetitions, activeLine, useActiveCompetitions} from '../competitions/ActiveCompetitions';
import ProjectScreen from './ProjectScreen';
import SettingsScreen from './SettingsScreen';

type Dest = 'projects' | 'parties' | 'competitions' | 'chats' | 'settings';
/** The chat the page pane shows: one that exists, or a new one in a project. */
type Sel =
  | {kind: 'chat'; id: string; projectId: string; projectName: string; title: string; draft?: string}
  /** [at] tells one link's new chat from the next in the same project. */
  | {kind: 'new'; projectId: string; projectName: string; draft?: string; at?: number}
  | {kind: 'loop'; id: string; name: string}
  | {kind: 'competition'; id: string; projectId: string; name: string}
  | {kind: 'party'; id: string; name: string}
  | {kind: 'model'; id: string; model: ModelStats; all: ModelStats[]; view: ModelView}
  | null;

const RAIL = 76;
/** The list's width: the rail and the list fill the left half, so the line between list and page sits on
 * the middle of the screen, the Fold's hinge (2026-12-18: "move the middle divider to the center of the
 * fold"). Kept between 240 and 420 for very narrow and very wide windows. */
export const listWidthFor = (window: number) => Math.round(Math.max(240, Math.min(420, window / 2 - RAIL)));

/**
 * THE WIDE LAYOUT (the Fold open, a tablet). 2026-12-04: a list of projects beside a
 * grid of the same projects said everything twice. So: a rail of destinations on the left
 * (a + for a new chat, Projects, Competitions, Chats, Settings), and under Projects
 *
 *   - nothing chosen: the projects as a grid, the whole width;
 *   - a project chosen: its page as the list (what waits on you, its sessions and chats,
 *     a back arrow to the grid), and the chat on the right: the one tapped, else its
 *     newest, else a new one.
 *
 * Competitions lists those still going in every project instead, and Chats every project's
 * chats (2026-12-13; its bell opens For you, whose place it took). The handle between the list and the page, or the button in the page's
 * header, folds the list away and back. With the phone itself folded: the one-page layout.
 */
export default function WideShell() {
  const nav = useNav();
  const t = useTheme();
  const d = usePartyData();
  const insets = useSafeAreaInsets();
  const win = useWindowDimensions();
  const [stored, setDest] = usePref<Dest>('wide.dest', 'projects');
  // A place since removed (Projects & folders, For you) opens the grid.
  const dest: Dest = (['projects', 'parties', 'competitions', 'chats', 'settings'] as Dest[]).includes(stored) ? stored : 'projects';
  const [listOpen, setListOpen] = usePref<boolean>('wide.listOpen', true);
  const chats = useChats(dest === 'chats');
  const forYou = useForYou();
  // Chats' bell: For you in the list instead of the chats.
  const [notes, setNotes] = useState(false);
  const competitions = useActiveCompetitions();
  const parties = useParties();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [sel, setSel] = useState<Sel>(null);
  const [newChat, setNewChat] = useState(false);

  const project = (id: string) => partyData().projects.find(p => p.id === id);
  const openChat = (p: Project, chat?: Chat) =>
    setSel(chat ? {kind: 'chat', id: chat.id, projectId: p.id, projectName: p.name, title: chat.title} : {kind: 'new', projectId: p.id, projectName: p.name});

  /** A project from the grid: its page as the list, and its newest chat beside it. */
  const openProject = async (p: Project) => {
    setDest('projects');
    setProjectId(p.id);
    setListOpen(true);
    setSel(null);
    try {
      const chats = (await api.chats(p.id)).filter(c => !c.archived);
      const newest = [...chats].sort((a, b) => b.updated_at - a.updated_at)[0];
      openChat(p, newest);
    } catch {
      openChat(p);
    }
  };

  const go = (to: Dest) => {
    setDest(to);
    setNotes(false);
    if (to === 'projects') {
      // The rail's Projects always leads back to the grid.
      setProjectId(null);
      setSel(null);
    }
  };

  useDeepLinks(async target => {
    try {
      if (target.kind === 'note') {
        const judge = judgingOfNote(target.id);
        const party = partyOfNote(target.id);
        if (judge) return nav.push(`human-${judge.slug}-${judge.round}`, () => <HumanJudgingScreen {...judge} title={target.name} />);
        if (party) {
          setDest('parties');
          return setSel({kind: 'party', id: party, name: target.name});
        }
        if (!target.chat) return setSel({kind: 'loop', id: target.id, name: target.name});
      }
      if (target.kind === 'project' || target.kind === 'new') {
        const p = project(target.id) ?? (await api.project(target.id)).project;
        if (target.kind === 'new') {
          setDest('projects');
          setProjectId(p.id);
          setListOpen(true);
          setSel({kind: 'new', projectId: p.id, projectName: p.name, draft: target.text, at: Date.now()});
        } else await openProject(p);
        return;
      }
      const {chat} = await api.chat(target.kind === 'note' ? target.chat! : target.id);
      const p = project(chat.project_id) ?? (await api.project(chat.project_id)).project;
      setDest('projects');
      setProjectId(p.id);
      setListOpen(true);
      openChat(p, chat);
    } catch (e) {
      toast(`Could not open it: ${errorText(e)}`);
    }
  });

  const startChat = () => {
    const p = project((dest === 'projects' && projectId) || d.settings.default_project);
    if (p) {
      if (dest !== 'projects') setDest('projects');
      setProjectId(p.id);
      openChat(p);
    } else setNewChat(true);
  };

  const grid = dest === 'projects' && !projectId;
  const list = (dest === 'projects' && !!projectId) || dest === 'parties' || dest === 'competitions' || dest === 'chats';
  const selKey = sel ? `${sel.kind}-${sel.kind === 'new' ? `${sel.projectId}-${sel.at ?? ''}` : sel.id}` : `none-${dest}`;
  const page =
    dest === 'settings' ? (
      <SettingsScreen />
    ) : sel?.kind === 'chat' ? (
      <ChatScreen
        chatId={sel.id}
        projectId={sel.projectId}
        projectName={sel.projectName}
        title={sel.title}
        initialDraft={sel.draft}
        // A rewind carries on in a new chat: it is the one selected now.
        onChatChanged={(c, draft) => setSel({...sel, id: c.id, title: c.title, draft})}
      />
    ) : sel?.kind === 'loop' ? (
      <LoopScreen id={sel.id} name={sel.name} />
    ) : sel?.kind === 'model' ? (
      <ModelScreen model={sel.model} all={sel.all} view={sel.view} />
    ) : sel?.kind === 'competition' ? (
      <CompetitionScreen projectId={sel.projectId} slug={sel.id} title={sel.name} />
    ) : sel?.kind === 'party' ? (
      <PartyRoomScreen id={sel.id} title={sel.name} onDeleted={() => setSel(null)} onOpenProject={pid => { const p = project(pid); if (p) openProject(p); }} />
    ) : sel?.kind === 'new' ? (
      <ChatScreen projectId={sel.projectId} projectName={sel.projectName} initialDraft={sel.draft} />
    ) : dest === 'parties' || dest === 'competitions' || dest === 'chats' ? (
      <View style={{flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24}}>
        <Text style={{color: t.muted, textAlign: 'center'}}>
          {dest === 'parties' ? 'Pick a party to see its feed.' : dest === 'competitions' ? 'Pick a competition to see its leaderboard.' : notes ? 'Pick a notification to open its run.' : 'Pick a chat to open it here.'}
        </Text>
      </View>
    ) : (
      <Loading />
    );

  const listPane = !list ? null : dest === 'projects' && projectId ? (
    <ProjectScreen
      key={projectId}
      projectId={projectId}
      onOpenChat={openChat}
      onOpenLoop={l => setSel({kind: 'loop', id: l.id, name: l.name})}
      onOpenCompetition={c => setSel({kind: 'competition', id: c.slug, projectId, name: c.title})}
      onOpenParty={x => setSel({kind: 'party', id: x.id, name: x.title})}
      selectedChat={sel?.kind === 'chat' ? sel.id : undefined}
      onBack={() => go('projects')}
    />
  ) : dest === 'parties' ? (
    <PartiesScreen data={parties} onOpen={x => setSel({kind: 'party', id: x.id, name: x.title})} />
  ) : dest === 'chats' && notes ? (
    <View style={{flex: 1, paddingBottom: insets.bottom}}>
      <ForYouScreen
        onBack={() => setNotes(false)}
        onLeave={() => {
          forYou.todos.load();
          forYou.notes.load();
        }}
        onOpenChat={openChat}
        onOpenProject={openProject}
        onOpenLoop={(id, name) => setSel({kind: 'loop', id, name})}
      />
    </View>
  ) : dest === 'chats' ? (
    <View style={{flex: 1, paddingBottom: insets.bottom}}>
      <Header
        title="Chats"
        subtitle={chatsLine(chats)}
        actions={
          <IconAction
            icon={Bell}
            label="For you"
            badge={forYou.count}
            onPress={() => {
              forYou.notes.markSeen();
              setNotes(true);
            }}
          />
        }
      />
      <Chats data={chats} selected={sel?.kind === 'chat' ? sel.id : undefined} onOpen={openChat} />
    </View>
  ) : (
    <View style={{flex: 1, paddingBottom: insets.bottom}}>
      <Header title="Competitions" subtitle={activeLine(competitions.list)} />
      <ActiveCompetitions
        data={competitions}
        onOpen={c => c.project_id && setSel({kind: 'competition', id: c.slug, projectId: c.project_id, name: c.title})}
        onOpenModel={(m, all, view) => setSel({kind: 'model', id: m.key, model: m, all, view})}
      />
    </View>
  );

  return (
    <View style={{flex: 1, flexDirection: 'row', backgroundColor: t.bg}}>
      <View style={{width: RAIL, alignItems: 'center', paddingTop: insets.top + 10, paddingBottom: 12 + insets.bottom, backgroundColor: t.bg}}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="New chat"
          onPress={startChat}
          style={({pressed}) => ({width: 52, height: 52, borderRadius: 26, alignItems: 'center', justifyContent: 'center', backgroundColor: pressed ? t.accentSoft : t.surfaceHigh, marginBottom: 18})}>
          <Plus color={t.text} size={24} strokeWidth={2.25} />
        </Pressable>
        <RailItem icon={LayoutGrid} label="Projects" active={dest === 'projects'} badge={d.projects.filter(needsYou).length} onPress={() => go('projects')} />
        <RailItem icon={PartyPopper} label="Parties" active={dest === 'parties'} badge={(parties.parties ?? []).filter(waitsForYou).length} onPress={() => go('parties')} />
        <RailItem icon={Trophy} label="Competitions" active={dest === 'competitions'} badge={competitions.list?.length ?? 0} onPress={() => go('competitions')} />
        <RailItem icon={MessagesSquare} label="Chats" active={dest === 'chats'} onPress={() => go('chats')} />
        <View style={{flex: 1}} />
        <RailItem icon={Gear} label="Settings" active={dest === 'settings'} onPress={() => go('settings')} />
      </View>
      {grid ? (
        <View style={{flex: 1, borderLeftWidth: 1, borderColor: t.line}}>
          <ProjectsGrid onOpen={openProject} onNewChat={p => (setProjectId(p.id), openChat(p))} />
        </View>
      ) : (
        <SplitPane list={listPane} listWidth={listWidthFor(win.width)} open={listOpen} locked={!sel} onOpenChange={setListOpen}>
          <PaneContext.Provider value={list ? {listOpen, toggleList: () => setListOpen(!listOpen)} : null}>
            {/* Its own stack, so a page opened from the chat comes back to it. */}
            <Navigator key={selKey} root={page} />
          </PaneContext.Provider>
        </SplitPane>
      )}
      <Sheet open={newChat} onClose={() => setNewChat(false)} title="New chat in…">
        {d.projects.map(p => (
          <SheetRow
            key={p.id}
            label={p.name}
            onPress={() => {
              setNewChat(false);
              setDest('projects');
              setProjectId(p.id);
              openChat(p);
            }}
          />
        ))}
      </Sheet>
    </View>
  );
}

function RailItem({icon: Icon, label, active, badge, onPress}: {icon: LucideIcon; label: string; active: boolean; badge?: number; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{selected: active}}
      onPress={onPress}
      style={({pressed}) => ({width: 60, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center', marginVertical: 4, backgroundColor: active ? t.accentSoft : pressed ? t.surfaceHigh : 'transparent'})}>
      <Icon color={active ? t.accent : t.muted} size={24} strokeWidth={2} />
      {!!badge && (
        <View style={{position: 'absolute', top: 6, right: 10, minWidth: 16, height: 16, borderRadius: 8, paddingHorizontal: 3, alignItems: 'center', justifyContent: 'center', backgroundColor: '#f08a24'}}>
          <Text style={{color: '#fff', fontSize: 10, fontWeight: '800'}}>{badge}</Text>
        </View>
      )}
    </Pressable>
  );
}

/** Every project as an icon, the whole width: where the wide layout starts. */
function ProjectsGrid({onOpen, onNewChat}: {onOpen: (p: Project) => void; onNewChat: (p: Project) => void}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const d = usePartyData();
  const seen = useSeen();
  const [stored, setFilter] = usePref<UnitFilter>('party.unitFilter.v2', DEFAULT_FILTER);
  const filter = cleanFilter(stored as UnitFilter & Record<string, unknown>);
  const shown = useMemo(() => applyFilter(filter, d.projects), [filter, d.projects]);
  const [filtering, setFiltering] = useState(false);
  const [creating, setCreating] = useState(false);
  const [menuFor, setMenuFor] = useState<Project | null>(null);
  const [editing, setEditing] = useState<Project | null>(null);
  if (!d.loaded) return d.error ? <ErrorNote text={d.error} onRetry={refresh} /> : <Loading />;
  return (
    <View style={{flex: 1}}>
      <Header
        title="Projects"
        subtitle={filterActive(filter) ? `${shown.length} of ${d.projects.length} shown` : `${d.projects.length} projects`}
        actions={<IconAction icon={SlidersHorizontal} label="Filter and sort" badge={filterActive(filter)} onPress={() => setFiltering(true)} />}
      />
      <UnitsGrid projects={shown} defaultProjectId={d.settings.default_project} seen={seen} onOpen={onOpen} onMenu={setMenuFor} onRefresh={refresh} />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="New project"
        onPress={() => setCreating(true)}
        style={{position: 'absolute', right: 16, bottom: 16 + insets.bottom, flexDirection: 'row', alignItems: 'center', backgroundColor: t.accent, borderRadius: 16, paddingHorizontal: 18, paddingVertical: 14, elevation: 4}}>
        <FolderPlus color={t.onAccent} size={20} />
        <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', marginLeft: 8, fontSize: 15}}>New project</Text>
      </Pressable>
      <FilterSheet open={filtering} onClose={() => setFiltering(false)} filter={filter} onChange={setFilter} />
      <NewProjectSheet open={creating} onClose={() => setCreating(false)} projects={d.projects} onCreated={onOpen} />
      <UnitMenuSheet project={menuFor} isDefault={menuFor?.id === d.settings.default_project} onClose={() => setMenuFor(null)} onNewChat={onNewChat} onEdit={p => setEditing(p)} />
      <IconSheet project={editing} onClose={() => setEditing(null)} />
    </View>
  );
}
