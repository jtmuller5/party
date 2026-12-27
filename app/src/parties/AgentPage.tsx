import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, View} from 'react-native';

import type {PartyAgent} from '../api/parties';
import {errorText} from '../api/client';
import {RosterAgent, rosterApi} from '../api/roster';
import {ErrorNote, Header, Loading} from '../components/ui';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import AgentScreen from './AgentScreen';
import CrewScreen from './CrewScreen';

/** Opens the page of whoever a face in a party belongs to; null is the coordinator. */
export type OpenAgent = (a: PartyAgent | null) => void;

/**
 * A TAP ON A FACE (2026-12-27): one of your own agents opens on its own page. The coordinator
 * and the agents it made have none, so they open on the party's agents, chosen there.
 */
export function useOpenAgent(partyId: string, onChanged?: () => void): OpenAgent {
  const {push} = useNav();
  return useCallback(
    a =>
      push(`agent-of-${partyId}-${a?.id ?? 'coordinator'}`, () =>
        a?.roster_id ? <AgentPage partyId={partyId} agent={a} onChanged={onChanged} /> : <CrewScreen id={partyId} first={a?.id ?? 'coordinator'} onChanged={onChanged} />,
      ),
    [push, partyId, onChanged],
  );
}

function AgentPage({partyId, agent: a, onChanged}: {partyId: string; agent: PartyAgent; onChanged?: () => void}) {
  const t = useTheme();
  const [found, setFound] = useState<RosterAgent | null>();
  const [error, setError] = useState('');
  const load = useCallback(() => {
    setError('');
    rosterApi
      .list()
      .then(all => setFound(all.find(x => x.id === a.roster_id) ?? null))
      .catch(e => setError(errorText(e)));
  }, [a.roster_id]);
  useEffect(load, [load]);
  if (found) return <AgentScreen agent={found} session={a.chat_id ?? undefined} onSaved={() => onChanged?.()} onRetired={onChanged} />;
  // Retired since: what is left of it is its part in this party.
  if (found === null) return <CrewScreen id={partyId} first={a.roster_id} onChanged={onChanged} />;
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={a.name} />
      {error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}
    </View>
  );
}

/** A face that opens its agent's page. Without [onPress] it is only the face. */
export function FaceButton({name, onPress, children}: {name: string; onPress?: () => void; children: React.ReactNode}) {
  if (!onPress) return <>{children}</>;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`${name}'s page`} hitSlop={8} onPress={onPress} style={({pressed}) => ({alignSelf: 'flex-start', opacity: pressed ? 0.6 : 1})}>
      {children}
    </Pressable>
  );
}
