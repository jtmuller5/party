import React, {useEffect, useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';
import {ChevronDown, ChevronUp} from 'lucide-react-native';

import {errorText} from '../api/client';
import {agentStatus, partiesApi, Party, PartyAgent} from '../api/parties';
import {RosterAgent, rosterApi} from '../api/roster';
import {Sheet} from '../components/Sheet';
import {openLoopChat} from '../loops/openChat';
import {Button} from '../loops/loop/form';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {FaceButton, OpenAgent} from './AgentPage';
import {checkColor, CheckTag, leadRunsOn, lookOf, RoleFace, runsOn, useModelName} from './pieces';
import {RosterRow} from './RosterRow';
import {useAgentSearch} from './FindAgent';

const ENDED = new Set<PartyAgent['status']>(['idle', 'done', 'failed', 'stopped']);

/** WHO IS IN THE PARTY: a tap on one shows its task, its checker's word, and its transcripts. */
export function AgentsSheet({open, onClose, party, agents, onChanged, onAgent}: {onAgent: OpenAgent; open: boolean; onClose: () => void; party: Party; agents: PartyAgent[]; onChanged: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const nameOf = useModelName();
  const [shown, setShown] = useState<string | null>(null);
  const [stopping, setStopping] = useState('');
  const [roster, setRoster] = useState<RosterAgent[]>([]);
  useEffect(() => {
    if (!open) return;
    rosterApi
      .list()
      .then(got => setRoster(Array.isArray(got) ? got : []))
      .catch(() => {});
  }, [open]);
  const others = roster.filter(a => !agents.some(m => m.roster_id === a.id || m.name.toLowerCase() === a.name.toLowerCase()));
  const search = useAgentSearch(others);
  const [bringing, setBringing] = useState('');
  const bring = async (a: RosterAgent) => {
    setBringing(a.id);
    try {
      await partiesApi.bring(party.id, a.id);
      onChanged();
    } catch (e) {
      Alert.alert(`Could not bring in ${a.name}`, errorText(e));
    }
    setBringing('');
  };
  const read = (chatId: string, title: string) => {
    onClose();
    openLoopChat(nav, chatId, title);
  };
  const page = (a: PartyAgent) => {
    onClose();
    onAgent(a);
  };
  const stop = async (a: PartyAgent) => {
    setStopping(a.id);
    try {
      await partiesApi.stopAgent(party.id, a.id);
      onChanged();
    } catch (e) {
      Alert.alert(`Could not stop ${a.name}`, errorText(e));
    }
    setStopping('');
  };
  return (
    <Sheet open={open} onClose={onClose} title="Agents">
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Open the chat with the coordinator"
        onPress={() => read(party.coordinator_chat, 'Coordinator')}
        style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10}}>
        <RoleFace role="coordinator" model={leadRunsOn(party)} />
        <View style={{flex: 1, marginLeft: 12}}>
          <Text numberOfLines={1} style={{color: t.text, fontSize: 16, fontWeight: '600'}}>
            Coordinator
          </Text>
          <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
            {party.coordinator_busy ? 'Working' : party.status === 'running' ? 'Waiting for the agents' : 'Not running'}
          </Text>
        </View>
      </Pressable>
      {!agents.length && <Text style={{color: t.muted, paddingHorizontal: 16, paddingVertical: 10}}>It has not started any agents yet.</Text>}
      {agents.map(a => {
        const on = shown === a.id;
        const Chevron = on ? ChevronUp : ChevronDown;
        return (
          <View key={a.id}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${a.name}, ${agentStatus(a.status)}`}
              accessibilityState={{expanded: on}}
              onPress={() => setShown(on ? null : a.id)}
              style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10}}>
              {/* The coordinator's own have no page but the one under this sheet. */}
              <View>
                <FaceButton name={a.name} onPress={a.roster_id ? () => page(a) : undefined}>
                  <RoleFace role={a.role} look={lookOf(a)} model={runsOn(a)} />
                </FaceButton>
              </View>
              <View style={{flex: 1, marginLeft: 12}}>
                <View style={{flexDirection: 'row', alignItems: 'center'}}>
                  <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 16, fontWeight: '600'}}>
                    {a.name}
                  </Text>
                  <CheckTag state={a.check_state} />
                </View>
                <Text numberOfLines={1} style={{color: a.status === 'failed' || a.status === 'stuck' ? t.error : t.muted, fontSize: 13, marginTop: 2}}>
                  {[a.level ? `Lv ${a.level}` : null, a.waiting_for ? `Waiting for ${a.waiting_for}` : agentStatus(a.status), a.merged ? 'merged' : null, nameOf(a.model) || null, a.title].filter(Boolean).join(' · ')}
                </Text>
              </View>
              <Chevron color={t.muted} size={18} style={{marginLeft: 8}} />
            </Pressable>
            {on && (
              <View style={{paddingLeft: 60, paddingRight: 16, paddingBottom: 12}}>
                <Text selectable style={{color: t.text, fontSize: 14, lineHeight: 20}}>
                  {a.task || `Tag it in a post as @${a.name} to give it something to do, or leave that to the coordinator.`}
                </Text>
                {!!a.failure_reason && (
                  <Text selectable style={{color: t.error, fontSize: 14, lineHeight: 20, marginTop: 8}}>
                    {a.failure_reason}
                  </Text>
                )}
                {!!a.check_note && (
                  <Text selectable style={{color: checkColor(t, a.check_state), fontSize: 14, lineHeight: 20, marginTop: 8}}>
                    {`Checker: ${a.check_note}`}
                  </Text>
                )}
                {!!a.branch && (
                  <Text selectable style={{color: t.muted, fontSize: 13, marginTop: 8}}>
                    {`Branch ${a.branch}`}
                  </Text>
                )}
                <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10}}>
                  {!!a.chat_id && <Button kind="outline" label="Transcript" onPress={() => read(a.chat_id!, a.name)} />}
                  {!!a.checker_chat && <Button kind="outline" label="Checks" onPress={() => read(a.checker_chat!, `Checker of ${a.name}`)} />}
                  {!ENDED.has(a.status) && <Button kind="outline" danger label="Stop" busy={stopping === a.id} onPress={() => stop(a)} />}
                </View>
              </View>
            )}
          </View>
        );
      })}
      {others.length > 0 && (
        <View style={{paddingHorizontal: 12, paddingTop: 12}}>
          <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, fontWeight: '700', paddingHorizontal: 4, paddingBottom: 4}}>
            Tap to bring in
          </Text>
          {search.field}
          {search.found.map(a => (
            <RosterRow key={a.id} agent={a} disabled={!!bringing} onPress={() => bring(a)} />
          ))}
        </View>
      )}
    </Sheet>
  );
}
