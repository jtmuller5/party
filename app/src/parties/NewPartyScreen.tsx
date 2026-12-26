import React, {useCallback, useEffect, useState} from 'react';
import {Alert, ScrollView, View} from 'react-native';

import {errorText} from '../api/client';
import {MAX_AGENTS, MODEL_KEYS, partiesApi, Party, PartyModels, PartyPools} from '../api/parties';
import {crewFor, groupsApi, isGroup, movedCrew, PartyGroup, RosterAgent, rosterApi} from '../api/roster';
import {throwConfetti} from '../components/Confetti';
import {Header, HeaderAction} from '../components/ui';
import {Button, Chip, Chips, Field, Heading, Note, Select} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import AgentScreen from './AgentScreen';
import {GroupScreen} from './GroupScreen';
import {ModelFields, useTooSmall, withModels} from './pieces';
import {RosterRow} from './RosterRow';
import {useAgentSearch} from './FindAgent';

const EMPTY: PartyModels = {coordinator: '', engineer: '', researcher: '', verifier: '', checker: ''};

/**
 * THROWING A PARTY: the goal, the project it is for (a new one is made and named by the
 * server), which of your own agents come along, and a model for each kind of agent. The
 * crew is those pinned to the project, or else the last party's; the models are the last party's.
 */
export default function NewPartyScreen({projectId = '', onCreated}: {projectId?: string; onCreated: (p: Party) => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const {projects} = usePartyData();
  const [goal, setGoal] = useState('');
  const [project, setProject] = useState(projectId);
  const [models, setModels] = useState<PartyModels>(EMPTY);
  // Only what was picked here is sent; for the rest the server has the defaults.
  const [picked, setPicked] = useState<{models: Partial<PartyModels>; pools: PartyPools}>({models: {}, pools: {}});
  const [pools, setPools] = useState<PartyPools>({});
  // As it was last set, once the server has said so; null leaves it to the server.
  const [maxAgents, setMaxAgents] = useState<number | null>(null);
  const [roster, setRoster] = useState<RosterAgent[]>([]);
  const [last, setLast] = useState<string[]>([]);
  // Who was ticked by hand; null until then.
  const [ticked, setCrew] = useState<string[] | null>(null);
  const crew = ticked ?? crewFor(project, roster, last);
  const [groups, setGroups] = useState<PartyGroup[]>([]);
  const [saving, setSaving] = useState(false);

  const loadGroups = useCallback(() => {
    groupsApi
      .list()
      .then(got => setGroups(Array.isArray(got) ? got : []))
      .catch(() => {});
  }, []);
  useEffect(loadGroups, [loadGroups]);
  useEffect(() => {
    let live = true;
    partiesApi
      .defaults()
      .then(d => {
        if (!live) return;
        if (d?.models) setModels({...EMPTY, ...d.models});
        if (d?.max_agents) setMaxAgents(n => n ?? d.max_agents);
        if (d?.pools) setPools(d.pools);
        if (d?.crew) setLast(d.crew);
      })
      .catch(() => {});
    rosterApi
      .list()
      .then(got => {
        if (live && Array.isArray(got)) setRoster(got);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  const toggle = (id: string) => setCrew(crew.includes(id) ? crew.filter(x => x !== id) : [...crew, id]);
  const move = (to: string) => {
    if (ticked) setCrew(movedCrew(ticked, roster, project, to));
    setProject(to);
  };
  // Those of the last crew who have retired since do not count.
  const coming = crew.filter(id => roster.some(a => a.id === id));
  const makeAgent = () =>
    nav.push('new-agent', () => (
      <AgentScreen
        onSaved={a => {
          setRoster(r => [...r, a]);
          setCrew([...crew, a.id]);
        }}
      />
    ));

  const small = useTooSmall();
  const search = useAgentSearch(roster, crew);
  const nowModels = {...models, ...picked.models};
  const nowPools = {...pools, ...picked.pools};
  const start = async () => {
    const wrong = MODEL_KEYS.find(({key}) => ((key !== 'coordinator' && key !== 'checker' && nowPools[key]) || [nowModels[key]]).some(small));
    if (wrong) {
      Alert.alert(`Pick another model for: ${wrong.label.toLowerCase()}`, 'The one it has is too small for an agent. It would be full before the work begins.');
      return;
    }
    setSaving(true);
    try {
      const p = await partiesApi.create({goal: goal.trim(), project_id: project, ...picked, max_agents: maxAgents ?? undefined, crew: coming});
      if (!project) refresh();
      nav.pop();
      onCreated(p);
      throwConfetti();
    } catch (e) {
      setSaving(false);
      Alert.alert('Could not throw the party', errorText(e));
    }
  };

  const places = [
    {value: '', label: 'New project', detail: 'A folder of its own, named after the goal'},
    ...projects.filter(p => !p.archived || p.id === project).map(p => ({value: p.id, label: p.name})),
  ];
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Throw a party" actions={<HeaderAction label={saving ? 'Throwing…' : 'Throw'} disabled={saving || !goal.trim()} onPress={start} />} />
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 48}}>
        <Heading text="Goal" first />
        <Field
          accessibilityLabel="Goal"
          value={goal}
          onChangeText={setGoal}
          multiline
          autoCapitalize="sentences"
          placeholder="Find out why the app starts slowly, and fix what is worth fixing."
        />
        <Note text="A goal or an open question. The coordinator plans it and gives out the work." />
        <Heading text="Project" />
        <Select title="Project" value={project} options={places} onChange={move} />
        <Heading text="Your agents" />
        {groups.some(g => g.agents.length > 0) && (
          <View style={{flexDirection: 'row', flexWrap: 'wrap', marginBottom: 4}}>
            {groups
              .filter(g => g.agents.length > 0)
              .map(g => {
                const on = isGroup(g, coming);
                return <Chip key={g.id} label={g.name} on={on} onPress={() => setCrew(on ? [] : g.agents)} />;
              })}
          </View>
        )}
        {search.field}
        {search.found.map(a => (
          <RosterRow key={a.id} agent={a} picked={crew.includes(a.id)} pinned={!!project && a.pins?.includes(project)} onPress={() => toggle(a.id)} />
        ))}
        <View style={{flexDirection: 'row', flexWrap: 'wrap'}}>
          <Button kind="text" label="New agent" onPress={makeAgent} />
          {coming.length > 1 && !groups.some(g => isGroup(g, coming)) && (
            <Button kind="text" label="Save as a group" onPress={() => nav.push('new-group', () => <GroupScreen agents={coming} onChanged={loadGroups} />)} />
          )}
        </View>
        <Note text="They come along, and the coordinator gives them work first. It makes others when it needs more." />
        <ModelFields
          models={nowModels}
          pools={nowPools}
          onChange={(key, ids) => setPicked(v => withModels(v, key, ids))}
        />
        <Heading text="Agents at once" />
        <Chips options={MAX_AGENTS.map(v => ({value: v, label: String(v)}))} value={maxAgents ?? 0} onChange={setMaxAgents} />
      </ScrollView>
    </View>
  );
}
