import React, {useCallback} from 'react';
import {Pressable, Text, View} from 'react-native';
import {PartyPopper, Plus} from 'lucide-react-native';

import {partiesApi, Party} from '../api/parties';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import NewPartyScreen from './NewPartyScreen';
import {PartyRow} from './PartyRow';
import PartyRoomScreen from './PartyRoomScreen';
import {usePolled} from './pieces';
import {QuestionsOf, useQuestions} from './Questions';

/** A project's parties, or every project's with no id. Null until the first answer, and
 * on a server that has none, which then shows nothing about them. */
export function useParties(projectId = '') {
  const get = useCallback(async () => {
    const got = await partiesApi.list(projectId);
    return Array.isArray(got) ? got : [];
  }, [projectId]);
  const {data, error, load} = usePolled(get, 10000, `parties-${projectId}`);
  return {parties: data, error, load};
}

/** THE PARTIES SECTION of a project's page: each on a row, and Add. */
export function PartiesSection({
  projectId,
  state,
  onOpen,
}: {
  projectId: string;
  state: ReturnType<typeof useParties>;
  /** Where a party opens (the wide layout's page pane); by default it is pushed. */
  onOpen?: (p: Party) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const {parties, load} = state;
  const asked = useQuestions();
  if (!parties) return null;
  const open = onOpen ?? ((p: Party) => nav.push(`party-${p.id}`, () => <PartyRoomScreen id={p.id} title={p.title} onChanged={load} />));
  const add = () =>
    nav.push('new-party', () => (
      <NewPartyScreen
        projectId={projectId}
        onCreated={p => {
          load();
          open(p);
        }}
      />
    ));
  if (!parties.length) {
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Throw a party"
        onPress={add}
        style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', marginHorizontal: 12, marginTop: 4, paddingHorizontal: 4, paddingVertical: 8, opacity: pressed ? 0.6 : 1})}>
        <PartyPopper color={t.accent} size={18} />
        <Text numberOfLines={1} style={{flex: 1, color: t.accent, fontWeight: '600', marginLeft: 8}}>
          Throw a party
        </Text>
      </Pressable>
    );
  }
  return (
    <View style={{paddingHorizontal: 12, paddingTop: 12}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '700', paddingHorizontal: 4, paddingBottom: 8}}>
          {`Parties · ${parties.length}`}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Throw a party"
          hitSlop={10}
          onPress={add}
          style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingBottom: 8}}>
          <Plus color={t.accent} size={18} />
          <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', marginLeft: 4}}>
            Add
          </Text>
        </Pressable>
      </View>
      {parties.map(p => (
        <View key={p.id}>
          <PartyRow party={p} onPress={() => open(p)} />
          <QuestionsOf party={p} asked={asked} onOpen={() => open(p)} onAnswered={load} />
        </View>
      ))}
    </View>
  );
}
