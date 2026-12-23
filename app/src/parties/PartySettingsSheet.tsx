import React, {useState} from 'react';
import {Alert, View} from 'react-native';

import {errorText} from '../api/client';
import {MAX_AGENTS, partiesApi, Party} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Button, Chips, Heading, Note} from '../loops/loop/form';
import {ModelFields} from './pieces';

/** A PARTY'S SETTINGS: models and size apply as they are changed; delete is last and asks. */
export function PartySettingsSheet({
  open,
  onClose,
  party,
  onChanged,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  party: Party;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const [busy, setBusy] = useState('');
  // Shown at once; the next read of the party brings the server's own.
  const [mine, setMine] = useState<{models?: Party['models']; max?: number}>({});
  const models = mine.models ?? party.models;
  const act = async (what: string, run: () => Promise<unknown>) => {
    setBusy(what);
    try {
      await run();
      onChanged();
    } catch (e) {
      setMine({});
      Alert.alert('That did not work', errorText(e));
    }
    setBusy('');
  };
  const running = party.status === 'running';
  const remove = () =>
    Alert.alert('Delete this party?', 'Its forum and transcripts go. The project and any work already merged stay.', [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          setBusy('delete');
          try {
            const {kept} = await partiesApi.remove(party.id);
            if (kept?.length) toast(`Kept unmerged work in ${kept.join(', ')}`);
            onClose();
            onDeleted();
          } catch (e) {
            Alert.alert('Could not delete it', errorText(e));
          }
          setBusy('');
        },
      },
    ]);
  return (
    <Sheet open={open} onClose={onClose} title="Party settings">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <Button
          kind="outline"
          label={running ? 'Stop the party' : 'Resume the party'}
          busy={busy === 'run'}
          onPress={() => act('run', () => (running ? partiesApi.stop(party.id) : partiesApi.resume(party.id)))}
        />
        <ModelFields
          models={models}
          onChange={(key, model) => {
            setMine(v => ({...v, models: {...models, [key]: model}}));
            act('models', () => partiesApi.change(party.id, {models: {[key]: model}}));
          }}
        />
        <Note text="A new model starts with each agent's next turn. An agent that would have to change tools for it keeps its old one." />
        <Heading text="Agents at once" />
        <Chips
          options={MAX_AGENTS.map(v => ({value: v, label: String(v)}))}
          value={mine.max ?? party.max_agents}
          onChange={v => {
            setMine(m => ({...m, max: v}));
            act('max', () => partiesApi.change(party.id, {max_agents: v}));
          }}
        />
        <View style={{height: 24}} />
        <Button kind="text" danger label="Delete the party" busy={busy === 'delete'} onPress={remove} />
      </View>
    </Sheet>
  );
}
