import React, {useEffect, useMemo, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {Bell, FolderPlus, LayoutGrid, MessagesSquare, PartyPopper, Settings as Gear, SlidersHorizontal, Trophy} from 'lucide-react-native';

import {api, currentConnection, errorText} from '../api/client';
import type {Project} from '../api/types';
import {TabBar} from '../components/TabBar';
import {Chats, chatsLine, useChats} from '../chats/Chats';
import {useForYou} from '../foryou/ForYou';
import ForYouScreen from '../foryou/ForYouScreen';
import {toast} from '../components/Toast';
import {useDeepLinks} from '../deepLinks';
import {NewProjectSheet} from '../components/NewProjectSheet';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {usePref} from '../prefs';
import {adoptProjects, useSeen} from '../seen';
import {partyData, refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {IconSheet, UnitMenuSheet} from '../units/sheets';
import {FilterSheet} from '../units/sheets';
import {applyFilter, asksOpen, cleanFilter, DEFAULT_FILTER, filterActive, needsYou as isWaiting, requestsOpen, UnitFilter} from '../units/stats';
import {UnitsGrid} from '../units/UnitsGrid';
import {openChat} from './ProjectScreen';
import ProjectScreen from './ProjectScreen';
import LoopScreen from '../loops/LoopScreen';
import {ActiveCompetitions, activeLine, useActiveCompetitions} from '../competitions/ActiveCompetitions';
import CompetitionScreen from '../competitions/CompetitionScreen';
import type {CompetitionSummary} from '../api/competitions';
import {judgingOfNote, partyOfNote, waitsForYou} from '../api/parties';
import HumanJudgingScreen from '../competitions/HumanJudging';
import PartyRoomScreen from '../parties/PartyRoomScreen';
import {useParties} from '../parties/PartiesSection';
import {Parties, partiesLine, YourAgents} from '../parties/PartiesScreen';
import SettingsScreen from './SettingsScreen';

type HomeTab = 'grid' | 'parties' | 'competitions' | 'chats';

/**
 * THE PHONE'S HOME, four tabs in a bottom bar (2026-12-06): the projects as a grid,
 * every project's parties (2026-12-23),
 * the competitions still going across projects, and every project's chats (2026-12-13, in
 * place of For you, which its bell now opens: open todos and what the loops reported).
 * The tab and the grid's filter are remembered on the device.
 */
export default function PartyScreen() {
  const t = useTheme();
  const nav = useNav();
  const d = usePartyData();
  const seen = useSeen();
  const [storedTab, setTab] = usePref<HomeTab>('party.tab', 'grid');
  // A phone that last showed For you, when it was a tab, opens on the grid.
  const tab: HomeTab = storedTab === 'parties' || storedTab === 'competitions' || storedTab === 'chats' ? storedTab : 'grid';
  const competitions = useActiveCompetitions();
  const parties = useParties();
  const chats = useChats(tab === 'chats');
  const forYou = useForYou();
  const [storedFilter, setFilter] = usePref<UnitFilter>('party.unitFilter.v2', DEFAULT_FILTER);
  const filter = cleanFilter(storedFilter as UnitFilter & Record<string, unknown>);
  const [filtering, setFiltering] = useState(false);
  const [menuFor, setMenuFor] = useState<Project | null>(null);
  const [editing, setEditing] = useState<Project | null>(null);
  const [creating, setCreating] = useState(false);

  const shown = useMemo(() => applyFilter(filter, d.projects), [filter, d.projects]);
  // Which tabs have been shown: each mounts on first sight and then stays.
  const [shownTabs, setShownTabs] = useState<Record<HomeTab, boolean>>({grid: false, parties: false, competitions: false, chats: false});
  useEffect(() => {
    setShownTabs(v => (v[tab] ? v : {...v, [tab]: true}));
  }, [tab]);
  const needsYou = d.projects.reduce((n, p) => n + requestsOpen(p), 0);
  const waiting = d.projects.filter(p => !asksOpen(p) && isWaiting(p)).length;

  useEffect(() => {
    // In the demo, the last few hours count as unseen, so the mail bubble shows.
    if (d.loaded) adoptProjects(d.projects.map(p => p.id), Date.now() / 1000 - (currentConnection()?.demo ? 4 * 3600 : 0));
  }, [d.loaded, d.projects, seen]);

  const openProject = (p: Project) => nav.push(`project-${p.id}`, () => <ProjectScreen projectId={p.id} />);
  const openForYou = () => {
    forYou.notes.markSeen();
    nav.push('foryou', () => (
      <ForYouScreen
        onLeave={() => {
          forYou.todos.load();
          forYou.notes.load();
        }}
        onOpenChat={(p, chat) => openChat(nav, p, chat)}
        onOpenProject={openProject}
        onOpenLoop={(id, name) => nav.push('loop', () => <LoopScreen id={id} name={name} />)}
      />
    ));
  };
  const openCompetition = (c: CompetitionSummary) =>
    c.project_id &&
    nav.push(`competition-${c.slug}`, () => <CompetitionScreen projectId={c.project_id!} slug={c.slug} title={c.title} />);

  // party://chat/<id> and party://project/<id>: a message in Gus leads back here.
  // party://new/<project id>: the widget's message box, carried on here.
  useDeepLinks(async target => {
    try {
      if (target.kind === 'note') {
        const judge = judgingOfNote(target.id);
        const party = partyOfNote(target.id);
        if (judge) return nav.push(`human-${judge.slug}-${judge.round}`, () => <HumanJudgingScreen {...judge} title={target.name} />);
        if (party) return nav.push(`party-${party}`, () => <PartyRoomScreen id={party} title={target.name} />);
        if (!target.chat) return nav.push('loop', () => <LoopScreen id={target.id} name={target.name} />);
      }
      if (target.kind === 'project' || target.kind === 'new') {
        const p = partyData().projects.find(x => x.id === target.id) ?? (await api.project(target.id)).project;
        if (target.kind === 'new') openChat(nav, p, undefined, target.text);
        else openProject(p);
        return;
      }
      const {chat} = await api.chat(target.kind === 'note' ? target.chat! : target.id);
      const p = partyData().projects.find(x => x.id === chat.project_id) ?? (await api.project(chat.project_id)).project;
      openChat(nav, p, chat);
    } catch (e) {
      toast(`Could not open it: ${errorText(e)}`);
    }
  });
  const subtitle = d.loaded
    ? [`${d.projects.length} ${d.projects.length === 1 ? 'project' : 'projects'}`, needsYou ? `${needsYou} ${needsYou === 1 ? 'request' : 'requests'} for you` : null, waiting ? `${waiting} waiting` : null]
        .filter(Boolean)
        .join(' · ')
    : undefined;

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={tab === 'parties' ? 'Parties' : tab === 'competitions' ? 'Competitions' : tab === 'chats' ? 'Chats' : 'Party'}
        subtitle={tab === 'parties' ? partiesLine(parties.parties) : tab === 'chats' ? chatsLine(chats) : tab === 'competitions' ? activeLine(competitions.list) : tab === 'grid' && filterActive(filter) ? `${subtitle} · ${shown.length} shown` : subtitle}
        actions={
          <>
            {tab === 'parties' && <YourAgents />}
            {tab === 'chats' && <IconAction icon={Bell} label="For you" badge={forYou.count} onPress={openForYou} />}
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
          {(tab === 'parties' || shownTabs.parties) && (
            <View style={{flex: 1, display: tab === 'parties' ? 'flex' : 'none'}}>
              <Parties data={parties} />
            </View>
          )}
          {(tab === 'competitions' || shownTabs.competitions) && (
            <View style={{flex: 1, display: tab === 'competitions' ? 'flex' : 'none'}}>
              <ActiveCompetitions data={competitions} onOpen={openCompetition} />
            </View>
          )}
          {(tab === 'chats' || shownTabs.chats) && (
            <View style={{flex: 1, display: tab === 'chats' ? 'flex' : 'none'}}>
              <Chats data={chats} onOpen={(p, chat) => openChat(nav, p, chat)} />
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
          {key: 'parties', label: 'Parties', icon: PartyPopper, badge: (parties.parties ?? []).filter(waitsForYou).length},
          {key: 'competitions', label: 'Competitions', icon: Trophy, badge: competitions.list?.length ?? 0},
          {key: 'chats', label: 'Chats', icon: MessagesSquare},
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
    </View>
  );
}
