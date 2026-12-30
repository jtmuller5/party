import React from 'react';
import {Pressable, Text, View} from 'react-native';
import {ChevronRight} from 'lucide-react-native';

import {agentStatus} from '../api/parties';
import {AgentJob, RosterAgent, roleLabel} from '../api/roster';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {agoText} from '../units/stats';
import {lookFrom} from './look';
import PartyRoomScreen from './PartyRoomScreen';
import {RoleFace} from './pieces';

type Colors = {text: string; soft: string; busy: string; press: string};
const isBusy = (j: AgentJob) => j.status === 'working' || j.status === 'starting' || j.status === 'checking';

/** WHAT ONE OF YOUR AGENTS IS DOING, a line for each party it has work in. A tap opens the session. */
export function Jobs({agent: a, colors: c}: {agent: RosterAgent; colors: Colors}) {
  const nav = useNav();
  return (
    <>
      {(a.now ?? []).map(j => (
        <Pressable
          key={j.party_id}
          accessibilityRole="button"
          accessibilityLabel={`${a.name} in ${j.party_title}: ${j.title}, ${agentStatus(j.status).toLowerCase()}`}
          // Before its first turn there is no session yet: then the party.
          onPress={() => (j.chat_id ? openLoopChat(nav, j.chat_id, a.name) : nav.push(`party-${j.party_id}`, () => <PartyRoomScreen id={j.party_id} title={j.party_title} />))}
          style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', minHeight: 44, borderRadius: 10, backgroundColor: pressed ? c.press : 'transparent'})}>
          <View style={{flex: 1}}>
            <Text numberOfLines={1} style={{color: c.text, fontSize: 14}}>
              {j.title}
            </Text>
            <Text numberOfLines={1} style={{color: c.soft, fontSize: 13, marginTop: 1}}>
              <Text style={{color: isBusy(j) ? c.busy : c.soft, fontWeight: '600'}}>{agentStatus(j.status)}</Text>
              {` · ${j.party_title}`}
            </Text>
          </View>
          <ChevronRight color={c.soft} size={18} />
        </Pressable>
      ))}
    </>
  );
}

/** What it did last, for one with nothing to do. */
export const lastLine = (a: RosterAgent) => (a.last ? `${a.last.title} · ${a.last.party_title} · ${agoText(a.last.updated_at)}` : 'No work yet');

/** YOUR AGENTS IN A LIST: a tap on one is its page, a tap on its work that session. */
export function ActivityRow({agent: a, onOpen}: {agent: RosterAgent; onOpen: () => void}) {
  const t = useTheme();
  const jobs = a.now?.length ?? 0;
  return (
    <View style={{paddingBottom: jobs ? 6 : 0}}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${a.name}, ${roleLabel(a.role)}, level ${a.level}${a.working ? ', working' : ''}`}
        onPress={onOpen}
        style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingVertical: 8, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
        <RoleFace role={a.role} look={lookFrom(a.id, a.look)} size={44} model={a.model || undefined} />
        <View style={{flex: 1, marginLeft: 12}}>
          <View style={{flexDirection: 'row', alignItems: 'center'}}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 16, fontWeight: '600'}}>
              {a.name}
            </Text>
            <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.accent, fontSize: 12, fontWeight: '700'}}>
              {`Lv ${a.level}`}
            </Text>
          </View>
          <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
            {[roleLabel(a.role), a.proposes ? 'proposes a change' : null, jobs || !a.now ? (a.working && !jobs ? 'working' : a.tags?.join(', ')) : lastLine(a)].filter(Boolean).join(' · ')}
          </Text>
        </View>
      </Pressable>
      {jobs > 0 && (
        <View style={{marginLeft: 56}}>
          <Jobs agent={a} colors={{text: t.text, soft: t.muted, busy: t.accent, press: t.surfaceHigh}} />
        </View>
      )}
    </View>
  );
}

/** Those at work, then those who have something waiting, then the rest: by what they did last. */
export function byActivity(agents: RosterAgent[]): {title: string; agents: RosterAgent[]}[] {
  const at = (a: RosterAgent) => a.now?.[0]?.updated_at ?? a.last?.updated_at ?? 0;
  const sorted = [...agents].sort((a, b) => at(b) - at(a));
  return [
    {title: 'Working', agents: sorted.filter(a => a.working)},
    {title: 'Waiting', agents: sorted.filter(a => !a.working && a.now?.length)},
    {title: 'Free', agents: sorted.filter(a => !a.working && !a.now?.length)},
  ].filter(g => g.agents.length);
}
