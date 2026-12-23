import React, {useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';
import {ChevronDown, ChevronUp} from 'lucide-react-native';

import {errorText} from '../api/client';
import {agentStatus, partiesApi, Party, PartyAgent} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {openLoopChat} from '../loops/openChat';
import {Button} from '../loops/loop/form';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {checkColor, CheckTag, RoleFace} from './pieces';

const ENDED = new Set<PartyAgent['status']>(['done', 'failed', 'stopped']);

/** WHO IS IN THE PARTY: a tap on one shows its task, its checker's word, and its transcripts. */
export function AgentsSheet({open, onClose, party, agents, onChanged}: {open: boolean; onClose: () => void; party: Party; agents: PartyAgent[]; onChanged: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const [shown, setShown] = useState<string | null>(null);
  const [stopping, setStopping] = useState('');
  const read = (chatId: string, title: string) => {
    onClose();
    openLoopChat(nav, chatId, title);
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
        accessibilityLabel="Open the coordinator's transcript"
        onPress={() => read(party.coordinator_chat, 'Coordinator')}
        style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10}}>
        <RoleFace role="coordinator" />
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
              <RoleFace role={a.role} />
              <View style={{flex: 1, marginLeft: 12}}>
                <View style={{flexDirection: 'row', alignItems: 'center'}}>
                  <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 16, fontWeight: '600'}}>
                    {a.name}
                  </Text>
                  <CheckTag state={a.check_state} />
                </View>
                <Text numberOfLines={1} style={{color: a.status === 'failed' ? t.error : t.muted, fontSize: 13, marginTop: 2}}>
                  {[agentStatus(a.status), a.merged ? 'merged' : null, a.title].filter(Boolean).join(' · ')}
                </Text>
              </View>
              <Chevron color={t.muted} size={18} style={{marginLeft: 8}} />
            </Pressable>
            {on && (
              <View style={{paddingLeft: 60, paddingRight: 16, paddingBottom: 12}}>
                <Text selectable style={{color: t.text, fontSize: 14, lineHeight: 20}}>
                  {a.task}
                </Text>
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
    </Sheet>
  );
}
