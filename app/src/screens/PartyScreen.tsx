import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {FlatList, Pressable, RefreshControl, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {FileKey, FolderPlus, Inbox, LayoutGrid, MessageSquarePlus, MessagesSquare, Settings as Gear, SlidersHorizontal} from 'lucide-react-native';

import {api, currentConnection, errorText} from '../api/client';
import type {Chat, Project} from '../api/types';
import {ChatRow} from '../components/ChatRow';
import {TabBar} from '../components/TabBar';
import {ForYou, useForYou, viewActive} from '../foryou/ForYou';
import {toast} from '../components/Toast';
import {useDeepLinks} from '../deepLinks';
import {NewProjectSheet} from '../components/NewProjectSheet';
import {DropCard} from '../requests/DropCard';
import {Sheet, SheetRow} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {usePref} from '../prefs';
import {adoptProjects, useSeen} from '../seen';
import {partyData, refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {IconSheet, UnitMenuSheet} from '../units/sheets';
import {FilterSheet} from '../units/sheets';
import {ProjectIcon} from '../units/ProjectIcon';
import {applyFilter, asksOpen, cleanFilter, DEFAULT_FILTER, dropsWaiting, filterActive, needsYou as isWaiting, requestsOpen, UnitFilter} from '../units/stats';
import {UnitsGrid} from '../units/UnitsGrid';
import {openChat} from './ProjectScreen';
import ProjectScreen from './ProjectScreen';
import LoopScreen from '../loops/LoopScreen';
import SettingsScreen from './SettingsScreen';

type HomeTab = 'grid' | 'chats' | 'foryou';

/**
 * THE PHONE'S HOME, three tabs in a bottom bar (2026-12-06): the projects as a grid,
 * the recent chats across projects, and For you (open todos and what the loops reported).
 * The tab and the grid's filter are remembered on the device.
 */
export default function PartyScreen() {
  const t = useTheme();
  const nav = useNav();
  const d = usePartyData();
  const seen = useSeen();
  const [tab, setTab] = usePref<HomeTab>('party.tab', 'grid');
  const forYou = useForYou();
  const [storedFilter, setFilter] = usePref<UnitFilter>('party.unitFilter', DEFAULT_FILTER);
  const filter = cleanFilter(storedFilter as UnitFilter & Record<string, unknown>);
  const [filtering, setFiltering] = useState(false);
  const [menuFor, setMenuFor] = useState<Project | null>(null);
  const [editing, setEditing] = useState<Project | null>(null);
  const [creating, setCreating] = useState(false);
  const [dropsOpen, setDropsOpen] = useState(false);

  const shown = useMemo(() => applyFilter(filter, d.projects), [filter, d.projects]);
  // Which tabs have been shown: each mounts on first sight and then stays.
  const [shownTabs, setShownTabs] = useState<Record<HomeTab, boolean>>({grid: false, chats: false, foryou: false});
  useEffect(() => {
    setShownTabs(v => (v[tab] ? v : {...v, [tab]: true}));
  }, [tab]);
  const needsYou = d.projects.reduce((n, p) => n + requestsOpen(p), 0);
  const loose = d.looseDrops.filter(x => x.status === 'waiting');
  const drops = d.projects.reduce((n, p) => n + dropsWaiting(p), 0) + loose.length;
  const waiting = d.projects.filter(p => !asksOpen(p) && isWaiting(p)).length;

  useEffect(() => {
    // In the demo, the last few hours count as unseen, so the mail bubble shows.
    if (d.loaded) adoptProjects(d.projects.map(p => p.id), Date.now() / 1000 - (currentConnection()?.demo ? 4 * 3600 : 0));
  }, [d.loaded, d.projects, seen]);

  const openProject = (p: Project) => nav.push(`project-${p.id}`, () => <ProjectScreen projectId={p.id} />);

  // party://chat/<id> and party://project/<id>: a message in Gus leads back here.
  useDeepLinks(async target => {
    try {
      if (target.kind === 'project') {
        const p = partyData().projects.find(x => x.id === target.id) ?? (await api.project(target.id)).project;
        openProject(p);
        return;
      }
      const {chat} = await api.chat(target.id);
      const p = partyData().projects.find(x => x.id === chat.project_id) ?? (await api.project(chat.project_id)).project;
      openChat(nav, p, chat);
    } catch (e) {
      toast(`Could not open it: ${errorText(e)}`);
    }
  });
  const subtitle = d.loaded
    ? [`${d.projects.length} ${d.projects.length === 1 ? 'project' : 'projects'}`, needsYou ? `${needsYou} ${needsYou === 1 ? 'request' : 'requests'} for you` : null, drops ? `${drops} ${drops === 1 ? 'drop' : 'drops'}` : null, waiting ? `${waiting} waiting` : null]
        .filter(Boolean)
        .join(' · ')
    : undefined;

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={tab === 'chats' ? 'Chats' : tab === 'foryou' ? 'For you' : 'Party'}
        subtitle={tab === 'foryou' ? forYouLine(forYou) : tab === 'grid' && filterActive(filter) ? `${subtitle} · ${shown.length} shown` : subtitle}
        actions={
          <>
            {loose.length > 0 && (
              <IconAction
                icon={FileKey}
                label={`${loose.length} ${loose.length === 1 ? 'drop' : 'drops'} waiting`}
                badge={loose.length}
                onPress={() => setDropsOpen(true)}
              />
            )}
            {tab === 'foryou' && (
              <IconAction
                icon={SlidersHorizontal}
                label="Sort and group"
                badge={viewActive(forYou.view)}
                onPress={() => forYou.setSorting(true)}
              />
            )}
            {tab === 'grid' && (
              <IconAction icon={SlidersHorizontal} label="Filter and sort" badge={filterActive(filter)} onPress={() => setFiltering(true)} />
            )}
            <IconAction icon={Gear} label="Settings" onPress={() => nav.push('settings', () => <SettingsScreen />)} />
          </>
        }
      />
      {!d.loaded ? (
        d.error ? <ErrorNote text={d.error} onRetry={refresh} /> : <Loading />
      ) : d.projects.length === 0 ? (
        <View style={{flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24, backgroundColor: t.bg}}>
          <Text style={{color: t.muted, textAlign: 'center', marginBottom: 12}}>No projects yet</Text>
          <Pressable accessibilityRole="button" onPress={() => setCreating(true)}>
            <Text style={{color: t.accent, fontWeight: '700'}}>New project</Text>
          </Pressable>
        </View>
      ) : (
        <>
          {/* Each tab stays mounted once shown and switching only hides it: coming back
              finds the grid laid out, with its icons already loaded. */}
          {(tab === 'grid' || shownTabs.grid) && (
            <View style={{flex: 1, display: tab === 'grid' ? 'flex' : 'none'}}>
                {shown.length === 0 ? (
                  <View style={{flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24}}>
                    <Text style={{color: t.muted, textAlign: 'center', marginBottom: 12}}>No project matches the filter</Text>
                    <Pressable accessibilityRole="button" onPress={() => setFilter(DEFAULT_FILTER)}>
                      <Text style={{color: t.accent, fontWeight: '700'}}>Reset the filter</Text>
                    </Pressable>
                  </View>
                ) : (
                  <UnitsGrid
                    projects={shown}
                    defaultProjectId={d.settings.default_project}
                    seen={seen}
                    onOpen={openProject}
                    onMenu={setMenuFor}
                    onRefresh={refresh}
                  />
                )}
                {/* The one thing added most on this screen (app-design: one FAB). */}
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="New project"
                  onPress={() => setCreating(true)}
                  style={{position: 'absolute', right: 16, bottom: 16, flexDirection: 'row', alignItems: 'center', backgroundColor: t.accent, borderRadius: 16, paddingHorizontal: 18, paddingVertical: 14, elevation: 4}}>
                  <FolderPlus color={t.onAccent} size={20} />
                  <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', marginLeft: 8, fontSize: 15}}>New project</Text>
                </Pressable>
            </View>
          )}
          {(tab === 'chats' || shownTabs.chats) && (
            <View style={{flex: 1, display: tab === 'chats' ? 'flex' : 'none'}}>
              <RecentChats projects={d.projects} defaultProject={d.settings.default_project} />
            </View>
          )}
          {(tab === 'foryou' || shownTabs.foryou) && (
            <View style={{flex: 1, display: tab === 'foryou' ? 'flex' : 'none'}}>
              <ForYou
                data={forYou}
                active={tab === 'foryou'}
                onOpenChat={(p, chat) => openChat(nav, p, chat)}
                onOpenProject={openProject}
                onOpenLoop={(id, name) => nav.push('loop', () => <LoopScreen id={id} name={name} />)}
              />
            </View>
          )}
        </>
      )}
      {!!d.error && d.loaded && (
        <Text numberOfLines={2} style={{color: t.error, backgroundColor: t.surface, paddingHorizontal: 12, paddingVertical: 6}}>
          {d.error}
        </Text>
      )}
      <TabBar<HomeTab>
        active={tab}
        onPick={setTab}
        tabs={[
          {key: 'grid', label: 'Projects', icon: LayoutGrid, badge: needsYou},
          {key: 'chats', label: 'Chats', icon: MessagesSquare},
          {key: 'foryou', label: 'For you', icon: Inbox, badge: forYou.count},
        ]}
      />
      <NewProjectSheet open={creating} onClose={() => setCreating(false)} projects={d.projects} onCreated={openProject} />
      <FilterSheet open={filtering} onClose={() => setFiltering(false)} filter={filter} onChange={setFilter} />
      <UnitMenuSheet
        project={menuFor}
        isDefault={!!menuFor && menuFor.id === d.settings.default_project}
        onClose={() => setMenuFor(null)}
        onNewChat={p => openChat(nav, p)}
        onEdit={p => setEditing(p)}
      />
      <IconSheet project={editing} onClose={() => setEditing(null)} />
      <Sheet open={dropsOpen && loose.length > 0} onClose={() => setDropsOpen(false)} title="Drops">
        <Text style={{color: t.muted, fontSize: 13, paddingHorizontal: 16, paddingBottom: 8}}>
          Sessions outside your projects need these on the server's machine.
        </Text>
        <View style={{paddingHorizontal: 12}}>
          {loose.map(x => (
            <DropCard key={x.id} drop={x} onChanged={refresh} />
          ))}
        </View>
      </Sheet>
    </View>
  );
}

/** The For you tab's subtitle: how many todos wait, and how many notifications are new. */
function forYouLine(f: ReturnType<typeof useForYou>): string | undefined {
  const n = f.todos.todos?.length ?? 0;
  const parts = [n ? `${n} ${n === 1 ? 'todo' : 'todos'}` : 'No todos', f.notes.unseen ? `${f.notes.unseen} new` : null];
  return parts.filter(Boolean).join(' · ');
}

/**
 * Recent chats across every project, newest first, with a New chat button. [onOpen]
 * decides where a chat opens (the wide layout's page pane); by default it is pushed.
 */
export function RecentChats({
  projects,
  defaultProject,
  onOpen,
  selected,
}: {
  projects: Project[];
  defaultProject: string;
  onOpen?: (p: Project, chat?: Chat) => void;
  /** The chat the page pane shows, marked in the list. */
  selected?: string;
}) {
  const t = useTheme();
  const nav = useNav();
  const open = onOpen ?? ((p: Project, chat?: Chat) => openChat(nav, p, chat));
  const insets = useSafeAreaInsets();
  const [chats, setChats] = useState<Chat[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [picking, setPicking] = useState(false);
  const byId = useMemo(() => new Map(projects.map(p => [p.id, p])), [projects]);

  const load = useCallback(async () => {
    try {
      setChats(await api.chats());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 8000);
    return () => clearInterval(timer);
  }, [load]);

  const newChat = () => {
    const p = byId.get(defaultProject);
    if (p) open(p);
    else setPicking(true);
  };

  return (
    <View style={{flex: 1}}>
      {chats === null ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <FlatList
          data={chats}
          keyExtractor={c => c.id}
          contentContainerStyle={{paddingTop: 4, paddingBottom: 96 + insets.bottom}}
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
          ListEmptyComponent={<Text style={{color: t.muted, textAlign: 'center', padding: 24}}>No chats yet</Text>}
          renderItem={({item}) => {
            const p = byId.get(item.project_id);
            return (
              <ChatRow
                chat={item}
                project={p}
                showProject
                selected={item.id === selected}
                onPress={() => p && open(p, item)}
                onChanged={load}
              />
            );
          }}
        />
      )}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="New chat"
        onPress={newChat}
        style={{
          position: 'absolute',
          right: 16,
          bottom: 16,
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
      <Sheet open={picking} onClose={() => setPicking(false)} title="New chat in…">
        {projects.map(p => (
          <Pressable
            key={p.id}
            accessibilityRole="button"
            accessibilityLabel={p.name}
            onPress={() => {
              setPicking(false);
              open(p);
            }}
            style={({pressed}) => ({
              flexDirection: 'row',
              alignItems: 'center',
              paddingHorizontal: 16,
              paddingVertical: 8,
              backgroundColor: pressed ? t.surfaceHigh : 'transparent',
            })}>
            <ProjectIcon project={p} size={36} />
            <Text numberOfLines={1} style={{flex: 1, marginLeft: 12, color: t.text, fontSize: 16}}>
              {p.name}
            </Text>
          </Pressable>
        ))}
        {projects.length === 0 && <SheetRow label="No projects yet" onPress={() => setPicking(false)} disabled />}
      </Sheet>
    </View>
  );
}
