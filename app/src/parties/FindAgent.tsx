import React, {useState} from 'react';
import {Text, View} from 'react-native';

import {findAgents, RosterAgent, tagsOf} from '../api/roster';
import {Sheet} from '../components/Sheet';
import {Chip, Field} from '../loops/loop/form';
import {useTheme} from '../theme';
import {RosterRow} from './RosterRow';

/** From this many agents on, a list to pick from can be searched. */
const MANY = 7;
const TAGS = 10;

const SearchField = ({value, onChange}: {value: string; onChange: (v: string) => void}) => (
  <Field accessibilityLabel="Search agents" value={value} onChangeText={onChange} autoCapitalize="none" autoCorrect={false} returnKeyType="search" clearButtonMode="while-editing" placeholder="Name, specialty or stack" />
);

/** A search over a list of agents to pick from, once it is long. Those in [keep] (ticked) stay in view. */
export function useAgentSearch(agents: RosterAgent[], keep: string[] = []) {
  const t = useTheme();
  const [query, setQuery] = useState('');
  if (agents.length < MANY) return {field: null, found: agents};
  const hits = findAgents(agents, query);
  return {
    found: [...hits, ...agents.filter(a => keep.includes(a.id) && !hits.includes(a))],
    field: (
      <View style={{marginBottom: 6}}>
        <SearchField value={query} onChange={setQuery} />
        {!hits.length && <Text style={{color: t.muted, fontSize: 14, marginTop: 8}}>Nobody matches that.</Text>}
      </View>
    ),
  };
}

/** FIND ONE OF YOUR AGENTS by its name, its role, a tag or what its prompt says. */
export function FindAgentSheet({open, onClose, agents, onPick}: {open: boolean; onClose: () => void; agents: RosterAgent[]; onPick: (a: RosterAgent) => void}) {
  return (
    <Sheet open={open} onClose={onClose} title="Find an agent">
      {open && <Find agents={agents} onPick={onPick} />}
    </Sheet>
  );
}

function Find({agents, onPick}: {agents: RosterAgent[]; onPick: (a: RosterAgent) => void}) {
  const t = useTheme();
  const [query, setQuery] = useState('');
  const found = findAgents(agents, query);
  const tags = tagsOf(agents).slice(0, TAGS);
  return (
    <View style={{paddingHorizontal: 16, paddingTop: 4}}>
      <SearchField value={query} onChange={setQuery} />
      {!query && tags.length > 0 && (
        <View style={{flexDirection: 'row', flexWrap: 'wrap', marginTop: 10}}>
          {tags.map(x => (
            <Chip key={x} label={x} on={false} onPress={() => setQuery(x)} />
          ))}
        </View>
      )}
      <View style={{marginTop: 6}}>
        {found.map(a => (
          <RosterRow key={a.id} agent={a} onPress={() => onPick(a)} />
        ))}
        {!found.length && <Text style={{color: t.muted, fontSize: 14, paddingVertical: 12}}>Nobody matches that.</Text>}
      </View>
    </View>
  );
}
