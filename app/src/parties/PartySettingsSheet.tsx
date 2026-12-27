import React, {useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {AskMode, MAX_AGENTS, partiesApi, Party} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Button, Chips, Heading, Note} from '../loops/loop/form';
import {useTheme} from '../theme';
import {ModelFields, withModels} from './pieces';

/** A PARTY'S SETTINGS: models and size apply as they are changed; delete is last and asks. */
export function PartySettingsSheet({
  open,
  onClose,
  party,
  onChanged,
  onDeleted,
  onCrash,
  onFire,
  onModels,
  onAdd,
}: {
  open: boolean;
  onClose: () => void;
  party: Party;
  onChanged: () => void;
  onDeleted: () => void;
  /** Opens the sheet that crashes it. */
  onCrash: () => void;
  /** Opens the sheet that replaces its coordinator. */
  onFire: () => void;
  /** Opens which model ran when. */
  onModels: () => void;
  /** Opens the sheet that adds to the goal. */
  onAdd: () => void;
}) {
  const [busy, setBusy] = useState('');
  // Shown at once; the next read of the party brings the server's own.
  const [mine, setMine] = useState<{models?: Party['models']; max?: number; notify?: 'steps' | 'end'; ask?: AskMode; pools?: Party['pools']}>({});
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
    Alert.alert('Delete this party?', 'Its posts and transcripts go. The project and any work already merged stay.', [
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
        <Heading text="What you asked for" first />
        <Goal text={party.goal} />
        <View style={{height: 10}} />
        <Button kind="outline" label="Add a question or theme" onPress={onAdd} />
        <Heading text="The party" />
        <Button
          kind="outline"
          label={running ? 'Stop the party' : 'Resume the party'}
          busy={busy === 'run'}
          onPress={() => act('run', () => (running ? partiesApi.stop(party.id) : partiesApi.resume(party.id)))}
        />
        <View style={{height: 10}} />
        <Button kind="outline" danger label="Fire the coordinator" onPress={onFire} />
        <Note text="A new one takes over, on the same model or another. The agents carry on." />
        {party.agents > 0 && !party.crashing && (
          <>
            <View style={{height: 10}} />
            <Button kind="outline" danger label="Crash the party" onPress={onCrash} />
            <Note text="Stops everybody, has three critics go over the work, then starts again with their notes." />
          </>
        )}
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
          pools={{...party.pools, ...mine.pools}}
          onChange={(key, ids) => {
            const change = withModels({models: {}, pools: {}}, key, ids);
            setMine(v => ({...v, models: {...models, ...change.models}, pools: {...v.pools, ...change.pools}}));
            act('models', () => partiesApi.change(party.id, change));
          }}
        />
        <Note text="An agent whose model is no longer picked changes with its next turn. One that would have to change tools for it keeps its old one." />
        <View style={{height: 10}} />
        <Button kind="outline" label="Model history" onPress={onModels} />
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

/** What you asked for, cut where it is long until you want all of it. */
function Goal({text}: {text: string}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const long = text.length > 160 || text.split('\n').length > 4;
  return (
    <View>
      <Text numberOfLines={open || !long ? undefined : 4} style={{color: t.text, fontSize: 15, lineHeight: 21}}>
        {text}
      </Text>
      {long && (
        <Pressable accessibilityRole="button" accessibilityLabel={open ? 'Show less of the goal' : 'Read the whole goal'} hitSlop={8} onPress={() => setOpen(o => !o)} style={{paddingTop: 6}}>
          <Text style={{color: t.accent, fontWeight: '600'}}>{open ? 'Show less' : 'Read all'}</Text>
        </Pressable>
      )}
    </View>
  );
}
