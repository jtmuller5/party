import React, {useState} from 'react';
import {RefreshControl, ScrollView, Text, View} from 'react-native';
import {PartyPopper, Users} from 'lucide-react-native';

import {Party, waitsForYou} from '../api/parties';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {usePartyData} from '../store';
import {useTheme} from '../theme';
import {ProjectIcon} from '../units/ProjectIcon';
import NewPartyScreen from './NewPartyScreen';
import {useParties} from './PartiesSection';
import {PartyRow} from './PartyRow';
import PartyRoomScreen from './PartyRoomScreen';
import {Fab} from './pieces';
import {QuestionCard, useQuestions} from './Questions';
import RosterScreen from './RosterScreen';

/** What the header says of them: how many run, how many wait for you. */
export function partiesLine(parties: Party[] | null): string | undefined {
  if (!parties) return undefined;
  const waiting = parties.filter(waitsForYou).length;
  return [`${parties.filter(p => p.status === 'running').length} running`, waiting ? `${waiting} waiting for you` : null].filter(Boolean).join(' · ');
}

/** The header's way to the agents you made. */
export function YourAgents() {
  const nav = useNav();
  return <IconAction icon={Users} label="Your agents" onPress={() => nav.push('roster', () => <RosterScreen />)} />;
}

/** The parties as a page with its own header (the wide layout's list). */
export default function PartiesScreen({data, onOpen}: {data: PartiesData; onOpen?: (p: Party) => void}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Parties" subtitle={partiesLine(data.parties)} actions={<YourAgents />} />
      <Parties data={data} onOpen={onOpen} bottom={insets.bottom} />
    </View>
  );
}

export type PartiesData = ReturnType<typeof useParties>;

/** Every project's parties: those that wait for you first, then those running, then the rest.
 * The phone's tab shows this under the home screen's header. */
export function Parties({data, onOpen, bottom = 0}: {data: PartiesData; onOpen?: (p: Party) => void; /** The safe area to keep clear, where no tab bar does. */ bottom?: number}) {
  const t = useTheme();
  const nav = useNav();
  const {projects} = usePartyData();
  const {parties, error, load} = data;
  const asked = useQuestions();
  const [refreshing, setRefreshing] = useState(false);
  const open = onOpen ?? ((p: Party) => nav.push(`party-${p.id}`, () => <PartyRoomScreen id={p.id} title={p.title} onChanged={load} />));
  const start = () =>
    nav.push('new-party', () => (
      <NewPartyScreen
        onCreated={p => {
          load();
          open(p);
        }}
      />
    ));
  const rank = (p: Party) => (waitsForYou(p) ? 0 : p.status === 'running' ? 1 : 2);
  const sorted = [...(parties ?? [])].sort((a, b) => rank(a) - rank(b) || b.updated_at - a.updated_at);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      {!parties ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView
          contentContainerStyle={{paddingHorizontal: 12, paddingTop: 8, paddingBottom: 96 + bottom}}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                await Promise.all([load(), asked.load()]);
                setRefreshing(false);
              }}
            />
          }>
          {asked.questions.map(q => (
            <QuestionCard
              key={q.id}
              question={q}
              from
              onOpen={() => {
                const p = parties.find(x => x.id === q.party_id);
                if (p) open(p);
              }}
              onAnswered={() => {
                asked.load();
                load();
              }}
            />
          ))}
          {!sorted.length && (
            <Text style={{color: t.muted, textAlign: 'center', padding: 24}}>
              Give a goal to a coordinator. It starts engineers, researchers and verifiers, and they work it out in a forum you can read and join.
            </Text>
          )}
          {sorted.map(p => {
            const project = projects.find(x => x.id === p.project_id);
            return <PartyRow key={p.id} party={p} onPress={() => open(p)} avatar={project ? <ProjectIcon project={project} size={40} /> : undefined} />;
          })}
        </ScrollView>
      )}
      <Fab icon={PartyPopper} label="Start a party" onPress={start} bottom={16 + bottom} />
    </View>
  );
}
