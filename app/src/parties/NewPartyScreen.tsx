import React, {useEffect, useState} from 'react';
import {Alert, ScrollView, View} from 'react-native';

import {errorText} from '../api/client';
import {MAX_AGENTS, partiesApi, Party, PartyModels} from '../api/parties';
import {Header, HeaderAction} from '../components/ui';
import {Chips, Field, Heading, Note, Select} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {ModelFields} from './pieces';

const EMPTY: PartyModels = {coordinator: '', engineer: '', researcher: '', verifier: '', checker: ''};

/**
 * STARTING A PARTY: the goal, the project it is for (a new one is made and named by the
 * server), and a model for each kind of agent. The models start as the last party's.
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
  const [picked, setPicked] = useState<Partial<PartyModels>>({});
  const [maxAgents, setMaxAgents] = useState(4);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    partiesApi
      .defaults()
      .then(d => {
        if (live && d?.models) setModels({...EMPTY, ...d.models});
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  const start = async () => {
    setSaving(true);
    try {
      const p = await partiesApi.create({goal: goal.trim(), project_id: project, models: picked, max_agents: maxAgents});
      if (!project) refresh();
      nav.pop();
      onCreated(p);
    } catch (e) {
      setSaving(false);
      Alert.alert('Could not start the party', errorText(e));
    }
  };

  const places = [
    {value: '', label: 'New project', detail: 'A folder of its own, named after the goal'},
    ...projects.filter(p => !p.archived || p.id === project).map(p => ({value: p.id, label: p.name})),
  ];
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Start a party" actions={<HeaderAction label={saving ? 'Starting…' : 'Start'} disabled={saving || !goal.trim()} onPress={start} />} />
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
        <Select title="Project" value={project} options={places} onChange={setProject} />
        <ModelFields
          models={{...models, ...picked}}
          onChange={(key, model) => setPicked(v => ({...v, [key]: model}))}
        />
        <Heading text="Agents at once" />
        <Chips options={MAX_AGENTS.map(v => ({value: v, label: String(v)}))} value={maxAgents} onChange={setMaxAgents} />
      </ScrollView>
    </View>
  );
}
