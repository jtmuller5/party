import React, {useCallback, useEffect, useState} from 'react';
import {Alert, Pressable, ScrollView, Text, View} from 'react-native';
import {Plus} from 'lucide-react-native';

import {errorText} from '../api/client';
import {groupsApi, PartyGroup, RosterAgent, rosterApi} from '../api/roster';
import {ErrorNote, Header, HeaderAction, Loading} from '../components/ui';
import {Button, Field, Heading} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {Portrait} from './Figure';
import {lookFrom} from './look';
import {Fab, usePolled} from './pieces';
import {RosterRow} from './RosterRow';
import {useAgentSearch} from './FindAgent';

const FACES = 4;
const NONE: RosterAgent[] = [];

/** YOUR PARTY GROUPS: agents who go together, ticked with one tap when a party starts. */
export function GroupsScreen() {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const get = useCallback(async () => {
    const [groups, agents] = await Promise.all([groupsApi.list(), rosterApi.list()]);
    return {groups, agents};
  }, []);
  const {data, error, load} = usePolled(get, 15000);
  const open = (g?: PartyGroup) => nav.push(g ? `group-${g.id}` : 'new-group', () => <GroupScreen group={g} onChanged={load} />);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Party groups" subtitle={data ? `${data.groups.length} ${data.groups.length === 1 ? 'group' : 'groups'}` : undefined} />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView contentContainerStyle={{paddingHorizontal: 12, paddingTop: 8, paddingBottom: 96 + insets.bottom}}>
          {!data.groups.length && (
            <Text style={{color: t.muted, textAlign: 'center', padding: 24}}>
              Put agents who work well together in a group. When you throw a party, one tap brings them all.
            </Text>
          )}
          {data.groups.map(g => {
            const members = g.agents.flatMap(id => data.agents.find(a => a.id === id) ?? []);
            return (
              <Pressable
                key={g.id}
                accessibilityRole="button"
                accessibilityLabel={`Group ${g.name}`}
                onPress={() => open(g)}
                style={({pressed}) => ({paddingHorizontal: 4, paddingVertical: 10, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
                <Text numberOfLines={1} style={{color: t.text, fontSize: 16, fontWeight: '600'}}>
                  {g.name}
                </Text>
                <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 6}}>
                  {members.slice(0, FACES).map(a => (
                    <View key={a.id} style={{marginRight: 5}}>
                      <Portrait look={lookFrom(a.id, a.look)} size={30} />
                    </View>
                  ))}
                  <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 13, marginLeft: 4}}>
                    {members.length ? members.map(a => a.name).join(', ') : 'Everyone in it has retired'}
                  </Text>
                </View>
              </Pressable>
            );
          })}
        </ScrollView>
      )}
      <Fab icon={Plus} label="New group" onPress={() => open()} bottom={16 + insets.bottom} />
    </View>
  );
}

/** One group, or a new one, which can start with [agents] ticked. */
export function GroupScreen({group, agents = [], onChanged}: {group?: PartyGroup; agents?: string[]; onChanged: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [name, setName] = useState(group?.name ?? '');
  const [picked, setPicked] = useState<string[]>(group?.agents ?? agents);
  const [roster, setRoster] = useState<RosterAgent[] | null>(null);
  const search = useAgentSearch(roster ?? NONE, picked);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const load = useCallback(() => {
    setError('');
    rosterApi.list().then(setRoster, e => setError(errorText(e)));
  }, []);
  useEffect(load, [load]);

  const save = async () => {
    setSaving(true);
    try {
      const fields = {name: name.trim(), agents: picked};
      await (group ? groupsApi.change(group.id, fields) : groupsApi.add(fields));
      nav.pop();
      onChanged();
    } catch (e) {
      setSaving(false);
      Alert.alert('Could not save the group', errorText(e));
    }
  };
  const remove = () =>
    Alert.alert(`Delete ${group!.name}?`, 'Only the group goes. Its agents stay.', [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          try {
            await groupsApi.remove(group!.id);
            nav.pop();
            onChanged();
          } catch (e) {
            Alert.alert('Could not delete the group', errorText(e));
          }
        },
      },
    ]);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={group ? group.name : 'New group'}
        subtitle={`${picked.length} picked`}
        actions={<HeaderAction label={saving ? 'Saving…' : 'Save'} disabled={saving || !name.trim() || !picked.length} onPress={save} />}
      />
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 48}}>
        <Field label="Name" accessibilityLabel="Group name" value={name} onChangeText={setName} maxLength={40} autoCapitalize="sentences" placeholder="App crew" />
        <Heading text="Who is in it" />
        {search.field}
        {!roster ? (
          error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
        ) : (
          search.found.map(a => (
            <RosterRow key={a.id} agent={a} picked={picked.includes(a.id)} onPress={() => setPicked(p => (p.includes(a.id) ? p.filter(x => x !== a.id) : [...p, a.id]))} />
          ))
        )}
        {roster?.length === 0 && <Text style={{color: t.muted, fontSize: 14}}>You have no agents yet. Make some first, on the Your agents page.</Text>}
        {group && (
          <View style={{marginTop: 36}}>
            <Button kind="outline" danger label="Delete group" onPress={remove} />
          </View>
        )}
      </ScrollView>
    </View>
  );
}
