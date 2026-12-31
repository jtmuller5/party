import React, {useEffect, useMemo, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {Bell, FolderPlus, LayoutGrid, PartyPopper, Settings as Gear, SlidersHorizontal, Trophy, Users} from 'lucide-react-native';

import {api, currentConnection, errorText} from '../api/client';
import type {Project} from '../api/types';
import {TabBar} from '../components/TabBar';
import {useForYou} from '../foryou/ForYou';
import ForYouScreen from '../foryou/ForYouScreen';
import {toast} from '../components/Toast';
import {useDeepLinks} from '../deepLinks';
import {NewProjectSheet} from '../components/NewProjectSheet';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {usePref, useSession} from '../prefs';
import {adoptProjects, useSeen} from '../seen';
import {partyData, refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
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
import AgentsScreen from '../parties/AgentsScreen';
import {Parties, partiesLine} from '../parties/PartiesScreen';
import SettingsScreen from './SettingsScreen';

type HomeTab = 'grid' | 'parties' | 'agents' | 'competitions' | 'settings';

/**
 * THE PHONE'S HOME, five tabs in a bottom bar (2026-12-06): every project's parties
 * (2026-12-23), first and where the app opens, the projects as a grid, your agents and what they
 * are doing (2026-12-30, in place of every project's chats: a project's are on its page, and a long
 * press on its icon starts one), the competitions still going across projects, and Settings. The
 * bell on the parties opens For you: open todos and what the loops reported.
 * The grid's filter is remembered on the device.
 */
export default function PartyScreen() {
  const t = useTheme();
  const nav = useNav();
  const d = usePartyData();
  const seen = useSeen();
  // The app always opens on the parties (2026-12-27); until then it opened on the last tab shown.
  const [tab, setTab] = useSession<HomeTab>('home.tab', 'parties');
  const competitions = useActiveCompetitions();
  const parties = useParties();
  const forYou = useForYou();
  const [storedFilter, setFilter] = usePref<UnitFilter>('party.unitFilter.v2', DEFAULT_FILTER);
  const filter = cleanFilter(storedFilter as UnitFilter & Record<string, unknown>);
  const [filtering, setFiltering] = useState(false);
  const [creating, setCreating] = useState(false);

  const shown = useMemo(() => applyFilter(filter, d.projects), [filter, d.projects]);
  // Which tabs have been shown: each mounts on first sight and then stays.
  const [shownTabs, setShownTabs] = useState<Record<HomeTab, boolean>>({grid: false, parties: false, agents: false, competitions: false, settings: false});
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
      {/* The agents have a header of their own, and no need of the projects. */}
      {(tab === 'agents' || shownTabs.agents) && (
        <View style={{flex: 1, display: tab === 'agents' ? 'flex' : 'none'}}>
          <AgentsScreen />
        </View>
      )}
      {(tab === 'settings' || shownTabs.settings) && (
        <View style={{flex: 1, display: tab === 'settings' ? 'flex' : 'none'}}>
          <SettingsScreen bottom={0} />
        </View>
      )}
      <View style={{flex: 1, display: tab === 'agents' || tab === 'settings' ? 'none' : 'flex'}}>
        <Header
          title={tab === 'parties' ? 'Parties' : tab === 'competitions' ? 'Competitions' : 'Party'}
          subtitle={tab === 'parties' ? partiesLine(parties.parties) : tab === 'competitions' ? activeLine(competitions.list) : tab === 'grid' && filterActive(filter) ? `${subtitle} · ${shown.length} shown` : subtitle}
          actions={
            <>
              {tab === 'parties' && <IconAction icon={Bell} label="For you" badge={forYou.count} onPress={openForYou} />}
              {tab === 'grid' && (
                <IconAction icon={SlidersHorizontal} label="Filter and sort" badge={filterActive(filter)} onPress={() => setFiltering(true)} />
              )}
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
                      onNewChat={p => openChat(nav, p)}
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
          </>
        )}
        {!!d.error && d.loaded && (
          <Text numberOfLines={2} style={{color: t.error, backgroundColor: t.surface, paddingHorizontal: 12, paddingVertical: 6}}>
            {d.error}
          </Text>
        )}
      </View>
      <TabBar<HomeTab>
        active={tab}
        onPick={setTab}
        tabs={[
          {key: 'parties', label: 'Parties', icon: PartyPopper, badge: (parties.parties ?? []).filter(waitsForYou).length},
          {key: 'grid', label: 'Projects', icon: LayoutGrid, badge: needsYou},
          {key: 'agents', label: 'Agents', icon: Users},
          {key: 'competitions', label: 'Competitions', icon: Trophy, badge: competitions.list?.length ?? 0},
          {key: 'settings', label: 'Settings', icon: Gear},
        ]}
      />
      <NewProjectSheet open={creating} onClose={() => setCreating(false)} projects={d.projects} onCreated={openProject} />
      <FilterSheet open={filtering} onClose={() => setFiltering(false)} filter={filter} onChange={setFilter} />
    </View>
  );
}
