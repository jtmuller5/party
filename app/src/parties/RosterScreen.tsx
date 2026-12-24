import React, {useState} from 'react';
import {ScrollView, Text, View} from 'react-native';
import {Brain, Component, UserPlus} from 'lucide-react-native';

import {RosterAgent, rosterApi} from '../api/roster';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {Button} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import AgentScreen, {Level} from './AgentScreen';
import {GroupsScreen} from './GroupScreen';
import {Formation, GOLD, INK, NIGHT} from './Formation';
import MemoryScreen from './Memory';
import {usePolled} from './pieces';

/** YOUR AGENTS: in formation, with a card about the one you tapped. */
export default function RosterScreen() {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const {data, error, load} = usePolled(rosterApi.list, 15000);
  const [chosen, setChosen] = useState('');
  const open = (a?: RosterAgent) =>
    nav.push(a ? `agent-${a.id}` : 'new-agent', () => (
      <AgentScreen
        agent={a}
        onSaved={saved => {
          setChosen(saved.id);
          load();
        }}
        onRetired={load}
      />
    ));
  const working = data?.filter(a => a.working).length ?? 0;
  const one = data?.find(a => a.id === chosen) ?? data?.[0];
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="Your agents"
        subtitle={data ? [`${data.length} ${data.length === 1 ? 'agent' : 'agents'}`, working ? `${working} working` : null].filter(Boolean).join(' · ') : undefined}
        actions={
          <>
            <IconAction icon={Brain} label="Coordinator's memory" onPress={() => nav.push('memory', () => <MemoryScreen />)} />
            <IconAction icon={Component} label="Party groups" onPress={() => nav.push('groups', () => <GroupsScreen />)} />
            <IconAction icon={UserPlus} label="New agent" onPress={() => open()} />
          </>
        }
      />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : !one ? (
        <ScrollView contentContainerStyle={{padding: 24, alignItems: 'center'}}>
          <Text style={{color: t.muted, textAlign: 'center', marginBottom: 16}}>
            Make an engineer, a researcher or a verifier with a name and a way of working. Pick who comes along when you start a party, and tag them there with @.
          </Text>
          <Button label="Make your first" onPress={() => open()} />
        </ScrollView>
      ) : (
        <>
          <Formation agents={data} chosen={one.id} onChoose={setChosen} />
          <View style={{backgroundColor: NIGHT, padding: 12, paddingBottom: 12 + insets.bottom}}>
            <View style={{borderWidth: 2, borderColor: GOLD, borderRadius: 10, backgroundColor: '#24222c', padding: 12}}>
              <View style={{flexDirection: 'row', alignItems: 'center'}}>
                <View style={{flex: 1, marginRight: 12}}>
                  <Text numberOfLines={1} style={{color: INK, fontSize: 18, fontWeight: '700', marginBottom: 2}}>
                    {one.name}
                  </Text>
                  <Level agent={one} color={INK} soft="#b9b1a0" track="#3a3745" bar={GOLD} />
                </View>
                <Button label="Edit" onPress={() => open(one)} />
              </View>
              {!!one.prompt && (
                <Text numberOfLines={2} style={{color: '#b9b1a0', fontSize: 13, lineHeight: 18, marginTop: 8}}>
                  {one.prompt.replace(/\s+/g, ' ')}
                </Text>
              )}
            </View>
          </View>
        </>
      )}
    </View>
  );
}
