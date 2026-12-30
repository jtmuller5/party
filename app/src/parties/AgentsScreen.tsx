import React, {useState} from 'react';
import {Alert, ScrollView, Text, View} from 'react-native';
import {BookOpen, Brain, Component, CopyPlus, EllipsisVertical, LayoutGrid, List, Search, UserPlus} from 'lucide-react-native';

import {errorText} from '../api/client';
import {RosterAgent, rosterApi} from '../api/roster';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {Sheet} from '../components/Sheet';
import {Button, Heading, MenuRow} from '../loops/loop/form';
import {useNav} from '../nav';
import {usePref} from '../prefs';
import {useTheme} from '../theme';
import {ActivityRow, byActivity, Jobs, lastLine} from './Activity';
import AgentScreen, {Level} from './AgentScreen';
import {GroupsScreen} from './GroupScreen';
import {FindAgentSheet} from './FindAgent';
import {Formation, GOLD, INK, NIGHT} from './Formation';
import {lookFrom} from './look';
import MemoryScreen from './Memory';
import {Fab, usePolled} from './pieces';
import SkillLibraryScreen from './SkillLibrary';

/**
 * YOUR AGENTS AND WHAT THEY ARE DOING, a tab since 2026-12-30: in formation, with a card about the
 * one you tapped, or as a list by activity. Which of the two is remembered on the device.
 */
export default function AgentsScreen({actions, bottom = 0}: {/** After its own in the header. */ actions?: React.ReactNode; /** The safe area to keep clear, where no tab bar does. */ bottom?: number}) {
  const t = useTheme();
  const nav = useNav();
  const [view, setView] = usePref<'grid' | 'list'>('agents.view', 'grid');
  const list = view === 'list';
  const {data, error, load} = usePolled(rosterApi.list, 15000, 'roster');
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
        title="Agents"
        subtitle={data ? [`${data.length} ${data.length === 1 ? 'agent' : 'agents'}`, working ? `${working} working` : null].filter(Boolean).join(' · ') : undefined}
        actions={
          <>
            {!!data?.length && <IconAction icon={list ? LayoutGrid : List} label={list ? 'Show as a grid' : 'Show as a list'} onPress={() => setView(list ? 'grid' : 'list')} />}
            <IconAction icon={EllipsisVertical} label="More" onPress={() => setMenu(true)} />
            {actions}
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
      ) : list ? (
        <View style={{flex: 1}}>
          <ScrollView contentContainerStyle={{paddingHorizontal: 16, paddingTop: 12, paddingBottom: 96 + bottom}}>
            {byActivity(data).map((g, i) => (
              <View key={g.title}>
                <Heading text={g.title} first={!i} />
                {g.agents.map(a => (
                  <ActivityRow key={a.id} agent={a} onOpen={() => open(a)} />
                ))}
              </View>
            ))}
          </ScrollView>
          <Fab icon={UserPlus} label="New agent" onPress={() => open()} bottom={16 + bottom} />
        </View>
      ) : (
        <>
          <View style={{flex: 1}}>
            <Formation agents={data} chosen={one.id} onChoose={setChosen} />
            <Fab icon={UserPlus} label="New agent" onPress={() => open()} />
          </View>
          <View style={{backgroundColor: NIGHT, padding: 12, paddingBottom: 12 + bottom}}>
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
              {one.proposes && <Text style={{color: INK, fontSize: 13, lineHeight: 18, marginTop: 8}}>It proposes a change to its prompt. Tap Edit to read it.</Text>}
              {one.now?.length ? (
                <View style={{marginTop: 4}}>
                  <Jobs agent={one} colors={{text: INK, soft: '#b9b1a0', busy: GOLD, press: '#3a3745'}} />
                </View>
              ) : (
                <Text numberOfLines={2} style={{color: '#b9b1a0', fontSize: 13, lineHeight: 18, marginTop: 8}}>
                  {one.last ? lastLine(one) : one.prompt.replace(/\s+/g, ' ')}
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
          setFinding(false);
          if (list) open(a);
          else setChosen(a.id);
        }}
      />
      <Sheet open={menu} onClose={() => setMenu(false)} title="More">
        {one && (
          <MenuRow
            icon={Search}
            title="Find an agent"
            value="By name, role, tag or what its prompt says"
            onPress={() => {
              setMenu(false);
              setFinding(true);
            }}
          />
        )}
        {one && !list && <MenuRow icon={CopyPlus} title={`Duplicate ${one.name}`} value="Another like it, with its skills and notes, at level 1" onPress={() => duplicate(one)} />}
        <MenuRow icon={BookOpen} title="Skills" value="Everything your agents learnt to do, and who does it" onPress={() => go('skills', () => <SkillLibraryScreen />)} />
        <MenuRow icon={Component} title="Party groups" value="Agents who go together" onPress={() => go('groups', () => <GroupsScreen />)} />
        <MenuRow icon={Brain} title="Coordinator's memory" value="What it learnt about your agents" onPress={() => go('memory', () => <MemoryScreen />)} />
      </Sheet>
    </View>
  );
}
