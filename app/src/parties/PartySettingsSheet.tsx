import React, {useState} from 'react';
import {Alert, View} from 'react-native';

import {errorText} from '../api/client';
import {AskMode, MAX_AGENTS, partiesApi, Party} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Button, Chips, Heading, Note, Toggle} from '../loops/loop/form';
import {ModelFields, RANDOM_AGENTS} from './pieces';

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
  const [mine, setMine] = useState<{models?: Party['models']; max?: number; notify?: 'steps' | 'end'; ask?: AskMode; varied?: boolean}>({});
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
        <Heading text="Questions on my phone" />
        <Chips
          options={[
            {value: 'remind' as const, label: 'Until I answer'},
            {value: 'once' as const, label: 'Once'},
            {value: 'off' as const, label: 'Off'},
          ]}
          value={mine.ask ?? party.ask ?? 'remind'}
          onChange={ask => {
            setMine(m => ({...m, ask}));
            act('ask', () => partiesApi.change(party.id, {ask}));
          }}
        />
        <Note text="Until I answer: reminders after 2, 10 and 34 hours, by day. New parties start with what you pick here." />
        <Heading text="Progress on my phone" />
        <Chips
          options={[
            {value: 'steps' as const, label: 'When a step is done'},
            {value: 'end' as const, label: 'Only at the end'},
          ]}
          value={mine.notify ?? party.notify ?? 'steps'}
          onChange={notify => {
            setMine(m => ({...m, notify}));
            act('notify', () => partiesApi.change(party.id, {notify}));
          }}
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
        <View style={{height: 12}} />
        <Toggle
          title="Random agents"
          detail={`${RANDOM_AGENTS} For agents made from now on.`}
          value={mine.varied ?? !!party.varied}
          onChange={varied => {
            setMine(m => ({...m, varied}));
            act('varied', () => partiesApi.change(party.id, {varied}));
          }}
        />
        <View style={{height: 24}} />
        <Button kind="text" danger label="Delete the party" busy={busy === 'delete'} onPress={remove} />
      </View>
    </Sheet>
  );
}
