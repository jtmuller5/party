import React, {useState} from 'react';
import {Alert, ScrollView, Text, View} from 'react-native';
import {BookOpen, Brain, Component, CopyPlus, EllipsisVertical, Search, UserPlus} from 'lucide-react-native';

import {errorText} from '../api/client';
import {RosterAgent, rosterApi} from '../api/roster';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {Sheet} from '../components/Sheet';
import {Button, MenuRow} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import AgentScreen, {Level} from './AgentScreen';
import {GroupsScreen} from './GroupScreen';
import {FindAgentSheet} from './FindAgent';
import {Formation, GOLD, INK, NIGHT} from './Formation';
import {lookFrom} from './look';
import MemoryScreen from './Memory';
import {usePolled} from './pieces';
import SkillLibraryScreen from './SkillLibrary';

/** YOUR AGENTS: in formation, with a card about the one you tapped. */
export default function RosterScreen() {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const {data, error, load} = usePolled(rosterApi.list, 15000);
  const [chosen, setChosen] = useState('');
  const [finding, setFinding] = useState(false);
  const [menu, setMenu] = useState(false);
  const go = (name: string, page: () => React.ReactElement) => {
    setMenu(false);
    nav.push(name, page);
  };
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
  const duplicate = async (a: RosterAgent) => {
    setMenu(false);
    try {
      const made = await rosterApi.duplicate(a.id, lookFrom(a.id, a.look));
      setChosen(made.id);
      load();
      open(made);
    } catch (e) {
      Alert.alert(`Could not duplicate ${a.name}`, errorText(e));
    }
  };
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="Your agents"
        subtitle={data ? [`${data.length} ${data.length === 1 ? 'agent' : 'agents'}`, working ? `${working} working` : null].filter(Boolean).join(' · ') : undefined}
        actions={
          <>
            {!!data?.length && <IconAction icon={Search} label="Find an agent" onPress={() => setFinding(true)} />}
            <IconAction icon={UserPlus} label="New agent" onPress={() => open()} />
            <IconAction icon={EllipsisVertical} label="More" onPress={() => setMenu(true)} />
          </>
        }
      />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : !one ? (
        <ScrollView contentContainerStyle={{padding: 24, alignItems: 'center'}}>
          <Text style={{color: t.muted, textAlign: 'center', marginBottom: 16}}>
            Make an engineer, a researcher or a verifier with a name and a way of working. Pick who comes along when you throw a party, and tag them there with @.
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
              {!!one.tags?.length && (
                <Text numberOfLines={1} style={{color: GOLD, fontSize: 13, marginTop: 8}}>
                  {one.tags.join(' · ')}
                </Text>
              )}
              {(one.proposes || !!one.prompt) && (
                <Text numberOfLines={2} style={{color: one.proposes ? INK : '#b9b1a0', fontSize: 13, lineHeight: 18, marginTop: one.tags?.length ? 4 : 8}}>
                  {one.proposes ? 'It proposes a change to its prompt. Tap Edit to read it.' : one.prompt.replace(/\s+/g, ' ')}
                </Text>
              )}
            </View>
          </View>
        </>
      )}
      <FindAgentSheet
        open={finding}
        onClose={() => setFinding(false)}
        agents={data ?? []}
        onPick={a => {
          setChosen(a.id);
          setFinding(false);
        }}
      />
      <Sheet open={menu} onClose={() => setMenu(false)} title="More">
        {one && <MenuRow icon={CopyPlus} title={`Duplicate ${one.name}`} value="Another like it, with its skills and notes, at level 1" onPress={() => duplicate(one)} />}
        <MenuRow icon={BookOpen} title="Skills" value="Everything your agents learnt to do, and who does it" onPress={() => go('skills', () => <SkillLibraryScreen />)} />
        <MenuRow icon={Component} title="Party groups" value="Agents who go together" onPress={() => go('groups', () => <GroupsScreen />)} />
        <MenuRow icon={Brain} title="Coordinator's memory" value="What it learnt about your agents" onPress={() => go('memory', () => <MemoryScreen />)} />
      </Sheet>
    </View>
  );
}
