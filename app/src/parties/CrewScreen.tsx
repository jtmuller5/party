import React, {useCallback, useState} from 'react';
import {ScrollView, Text, View} from 'react-native';
import {List} from 'lucide-react-native';

import {agentStatus, partiesApi, Party, PartyAgent} from '../api/parties';
import {roleLabel} from '../api/roster';
import {toast} from '../components/Toast';
import {ErrorNote, Header, IconAction, Loading} from '../components/ui';
import {Button} from '../loops/loop/form';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import AgentScreen from './AgentScreen';
import {useOpenAgent} from './AgentPage';
import {AgentsSheet} from './AgentsSheet';
import {Formation, GOLD, INK, NIGHT, Stander} from './Formation';
import {leadRunsOn, usePolled} from './pieces';
import ThreadScreen from './ThreadScreen';

const LEAD = 'coordinator';
const SOFT = '#b9b1a0';
const AT_WORK = new Set<PartyAgent['status']>(['starting', 'working', 'checking']);
// At work first, then those with something still to come, then the rest.
const rank = (a: PartyAgent) => (AT_WORK.has(a.status) ? 0 : a.status === 'waiting' || a.status === 'queued' ? 1 : a.status === 'idle' ? 2 : 3);

/** What stands before a name: nothing for one at work, which moves. */
function sign(a: PartyAgent): string | undefined {
  if (a.status === 'failed' || a.status === 'stuck' || a.status === 'stopped') return '✕';
  if (a.check_state === 'flag') return '!';
  if (a.status === 'done') return '✓';
  if (a.status === 'waiting') return a.waiting_for ? '…' : '?';
  return undefined;
}

/** The coordinator in front, then the party's agents, those at work first. */
export function crewOf(party: Party, agents: PartyAgent[]): Stander[] {
  return [
    {id: LEAD, name: 'Coordinator', role: LEAD, level: 0, working: party.coordinator_busy, status: party.coordinator_busy ? 'Working' : party.status === 'running' ? 'Waiting for the agents' : 'Not running'},
    ...[...agents]
      .sort((a, b) => rank(a) - rank(b) || b.updated_at - a.updated_at)
      .map(a => ({
        // One of your own looks as it does on its own page.
        id: a.roster_id || a.id,
        name: a.name,
        role: a.role,
        level: a.level ?? 0,
        working: AT_WORK.has(a.status),
        look: a.look,
        status: a.waiting_for ? `Waiting for ${a.waiting_for}` : agentStatus(a.status),
        sign: sign(a),
        dim: rank(a) > 1,
      })),
  ];
}

/** WHO IS IN THE PARTY, in formation: whoever works moves, and a card tells what the one you tapped is at. */
export default function CrewScreen({id, first = '', onChanged}: {id: string; /** Who is chosen when it opens. */ first?: string; onChanged?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const get = useCallback(() => partiesApi.get(id), [id]);
  const {data, error, load} = usePolled(get, 5000);
  const [chosen, setChosen] = useState(first);
  const [listing, setListing] = useState(false);
  const changed = () => {
    load();
    onChanged?.();
  };
  const openAgent = useOpenAgent(id, changed);
  if (!data) {
    return (
      <View style={{flex: 1, backgroundColor: t.bg}}>
        <Header title="Agents" />
        {error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}
      </View>
    );
  }
  const {party, agents} = data;
  const crew = crewOf(party, agents);
  // At first, somebody at work.
  const one = crew.find(c => c.id === chosen) ?? crew.find(c => c.working && c.id !== LEAD) ?? crew[0];
  const a = agents.find(x => (x.roster_id || x.id) === one.id);
  const thread = a && data.threads.find(th => th.id === a.thread_id);
  const chat = a ? a.chat_id : party.coordinator_chat;
  const working = agents.filter(x => AT_WORK.has(x.status)).length;
  const flagged = a?.check_state === 'flag';
  const modelNote = a ? a.model_note : party.model_note;
  const about = a ? (flagged ? `Checker: ${a.check_note}` : a.doing) : party.headline;
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="Agents"
        subtitle={[`${working} of ${agents.length} working`, party.title].join(' · ')}
        actions={<IconAction icon={List} label="List and bring in" onPress={() => setListing(true)} />}
      />
      <Formation agents={crew} chosen={one.id} onChoose={setChosen} />
      <View style={{backgroundColor: NIGHT, padding: 12, paddingBottom: 12 + insets.bottom}}>
        <View style={{borderWidth: 2, borderColor: GOLD, borderRadius: 10, backgroundColor: '#24222c', padding: 12}}>
          <Text numberOfLines={1} style={{color: INK, fontSize: 18, fontWeight: '700'}}>
            {one.name}
          </Text>
          <Text numberOfLines={1} style={{color: GOLD, fontSize: 13, marginTop: 2}}>
            {[one.status, a ? roleLabel(a.role) : null, one.level ? `level ${one.level}` : null].filter(Boolean).join(' · ')}
          </Text>
          <ScrollView style={{maxHeight: 130, marginTop: 6}}>
            {!!a && <Text style={{color: INK, fontSize: 15, lineHeight: 21}}>{a.title || 'No task yet. The coordinator gives it one, or you do by tagging it in a post.'}</Text>}
            {!!about && <Text style={{color: flagged ? '#f0a35e' : SOFT, fontSize: 13, lineHeight: 18, marginTop: 4}}>{about}</Text>}
            {!!modelNote && <Text style={{color: SOFT, fontSize: 13, lineHeight: 18, marginTop: 4}}>{modelNote}</Text>}
          </ScrollView>
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10}}>
            {!!thread && (
              <Button
                label="Open task"
                onPress={() => nav.push(`thread-${thread.id}`, () => <ThreadScreen partyId={id} threadId={thread.id} title={thread.title} agents={agents} lead={leadRunsOn(party)} onChanged={changed} />)}
              />
            )}
            {!!a?.roster_id && <Button kind="outline" label="Its page" onPress={() => openAgent(a)} />}
            {!!a && !a.roster_id && (
              <Button
                kind="outline"
                label="Add to my agents"
                onPress={() =>
                  nav.push(`keep-${a.id}`, () => (
                    <AgentScreen
                      from={{partyId: id, member: a}}
                      onSaved={saved => {
                        setChosen(saved.id);
                        toast(`${saved.name} is one of your agents now`);
                        changed();
                      }}
                    />
                  ))
                }
              />
            )}
            {!!chat && <Button kind={thread ? 'outline' : undefined} label={a ? 'Transcript' : 'Open chat'} onPress={() => openLoopChat(nav, chat, one.name)} />}
          </View>
        </View>
      </View>
      <AgentsSheet onAgent={openAgent} open={listing} onClose={() => setListing(false)} party={party} agents={agents} onChanged={changed} />
    </View>
  );
}
