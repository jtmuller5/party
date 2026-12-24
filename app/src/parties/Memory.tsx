import React, {useCallback, useState} from 'react';
import {Alert, Pressable, ScrollView, Text, View} from 'react-native';
import {Plus} from 'lucide-react-native';

import {errorText} from '../api/client';
import {memoryApi, PartyNote, RosterAgent, rosterApi} from '../api/roster';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, Loading} from '../components/ui';
import {Button, Field, Note} from '../loops/loop/form';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {Fab, usePolled} from './pieces';

const get = async (agent: string) => {
  const [notes, agents] = await Promise.all([memoryApi.list(agent), rosterApi.list()]);
  return {notes, agents};
};

/** WHAT THE COORDINATOR REMEMBERS about working with your agents, all of it. */
export default function MemoryScreen() {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const all = useCallback(() => get(''), []);
  const {data, error, load} = usePolled(all, 15000);
  const [editing, setEditing] = useState<PartyNote | 'new' | null>(null);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Coordinator's memory" subtitle={data ? `${data.notes.length} ${data.notes.length === 1 ? 'note' : 'notes'}` : undefined} />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView contentContainerStyle={{paddingHorizontal: 16, paddingTop: 12, paddingBottom: 96 + insets.bottom}}>
          {!data.notes.length && (
            <Text style={{color: t.muted, textAlign: 'center', padding: 24}}>
              Nothing yet. When something goes wrong in a party, or goes well, the coordinator writes down what to do next time, and starts the next party with it.
            </Text>
          )}
          {data.notes.map(n => (
            <NoteRow key={n.id} note={n} agents={data.agents} onPress={() => setEditing(n)} />
          ))}
        </ScrollView>
      )}
      <Fab icon={Plus} label="Add a note" onPress={() => setEditing('new')} bottom={16 + insets.bottom} />
      <NoteSheet editing={editing} about={[]} onClose={() => setEditing(null)} onChanged={load} />
    </View>
  );
}

/** What it remembers of one agent, on that agent's page. */
export function AgentMemory({agent}: {agent: RosterAgent}) {
  const t = useTheme();
  const its = useCallback(() => get(agent.id), [agent.id]);
  const {data, error, load} = usePolled(its, 15000);
  const [editing, setEditing] = useState<PartyNote | 'new' | null>(null);
  return (
    <View>
      {!!error && !data && <Note text={error} error />}
      {data?.notes.length === 0 && <Text style={{color: t.muted, fontSize: 14, lineHeight: 20}}>Nothing yet. It writes notes when parties teach it something.</Text>}
      {data?.notes.map(n => (
        <NoteRow key={n.id} note={n} agents={data.agents} onPress={() => setEditing(n)} />
      ))}
      <View style={{flexDirection: 'row'}}>
        <Button kind="text" label="Add a note" onPress={() => setEditing('new')} />
      </View>
      <NoteSheet editing={editing} about={[agent.id]} onClose={() => setEditing(null)} onChanged={load} />
    </View>
  );
}

function NoteRow({note: n, agents, onPress}: {note: PartyNote; agents: RosterAgent[]; onPress: () => void}) {
  const t = useTheme();
  const who = n.about.map(id => agents.find(a => a.id === id)?.name).filter(Boolean).join(' + ') || 'In general';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Note on ${who}`} onPress={onPress} style={({pressed}) => ({paddingVertical: 10, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <Text numberOfLines={1} style={{color: t.accent, fontSize: 13, fontWeight: '700'}}>
        {who}
      </Text>
      <Text style={{color: t.text, fontSize: 15, lineHeight: 21, marginTop: 2}}>{n.text}</Text>
      <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginTop: 3}}>
        {[n.party_id ? n.project_name || n.party_title || 'A party since deleted' : 'You wrote this', ago(n.updated_at)].join(' · ')}
      </Text>
    </Pressable>
  );
}

function NoteSheet({editing, about, onClose, onChanged}: {editing: PartyNote | 'new' | null; about: string[]; onClose: () => void; onChanged: () => void}) {
  const note = editing === 'new' ? null : editing;
  return (
    <Sheet open={!!editing} onClose={onClose} title={note ? 'Note' : 'New note'}>
      {!!editing && <NoteForm key={note?.id ?? 'new'} note={note} about={about} onClose={onClose} onChanged={onChanged} />}
    </Sheet>
  );
}

function NoteForm({note, about, onClose, onChanged}: {note: PartyNote | null; about: string[]; onClose: () => void; onChanged: () => void}) {
  const [text, setText] = useState(note?.text ?? '');
  const [busy, setBusy] = useState('');
  const act = async (what: string, run: () => Promise<unknown>) => {
    setBusy(what);
    try {
      await run();
      onClose();
      onChanged();
    } catch (e) {
      Alert.alert('That did not work', errorText(e));
      setBusy('');
    }
  };
  return (
    <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
      <Field accessibilityLabel="Note" value={text} onChangeText={setText} multiline maxLength={400} autoCapitalize="sentences" placeholder="Give them the exact files to change, or they read the whole project." />
      <Note text="The coordinator reads it at the start of every party it applies to." />
      <View style={{height: 14}} />
      <Button label="Save" busy={busy === 'save'} disabled={!text.trim() || !!busy} onPress={() => act('save', () => (note ? memoryApi.change(note.id, text.trim()) : memoryApi.add(text.trim(), about)))} />
      {note && (
        <View style={{marginTop: 8}}>
          <Button kind="text" danger label="Delete note" busy={busy === 'delete'} disabled={!!busy} onPress={() => act('delete', () => memoryApi.remove(note.id))} />
        </View>
      )}
    </View>
  );
}
