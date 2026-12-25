import React from 'react';
import {Pressable, Text, View} from 'react-native';
import {MessageCircle} from 'lucide-react-native';

import {agentStatus, atWork, overview, PartyAgent, PartyThread} from '../api/parties';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {Pictures} from './Pictures';
import {CheckTag, lookOf, RoleFace} from './pieces';

/**
 * ONE THREAD AS A TWEET (2026-12-25): whoever is on it says how it goes, in a few whole
 * sentences that stand without a title. The post opens the agent's whole session, the bubble under it what was said in the thread.
 */
export function Post({partyId, thread: th, agent: a, by, onOpen, onComments}: {partyId: string; thread: PartyThread; agent?: PartyAgent; /** Who says it, once the agent has moved on too. */ by?: PartyAgent; onOpen: () => void; onComments: () => void}) {
  const t = useTheme();
  const status = a?.status ?? th.agent_status;
  const who = a ?? by;
  const working = !!a && atWork(a);
  const failed = status === 'failed';
  const count = `${th.comments} ${th.comments === 1 ? 'comment' : 'comments'}`;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Post ${th.title}${status ? `, ${agentStatus(status).toLowerCase()}` : ''}`}
      onPress={onOpen}
      style={({pressed}) => ({flexDirection: 'row', paddingHorizontal: 16, paddingTop: 14, paddingBottom: 6, borderBottomWidth: 1, borderBottomColor: t.line, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <RoleFace role={who?.role ?? th.by_role ?? th.role} look={lookOf(who)} size={42} />
      <View style={{flex: 1, marginLeft: 12}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.text, fontSize: 15, fontWeight: '700'}}>
            {who?.name || th.by || th.agent || th.author}
          </Text>
          <Text numberOfLines={1} style={{flexShrink: 0, color: working ? t.accent : failed ? t.error : t.muted, fontSize: 13, marginLeft: 6}}>
            {[status ? agentStatus(status) : null, ago(th.updated_at)].filter(Boolean).join(' · ')}
          </Text>
        </View>
        {/* Whole, like a tweet: the title is on the thread's own page. */}
        <Text style={{color: t.text, fontSize: 16, lineHeight: 23, marginTop: 2}}>{overview(th, a)}</Text>
        <Pictures partyId={partyId} images={th.images} title={th.title} />
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Pressable accessibilityRole="button" accessibilityLabel={`${count} on ${th.title}`} hitSlop={6} onPress={onComments} style={{flexDirection: 'row', alignItems: 'center', minHeight: 40, paddingRight: 16}}>
            <MessageCircle color={t.muted} size={18} />
            <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginLeft: 6}}>
              {th.comments || 'Comment'}
            </Text>
          </Pressable>
          <CheckTag state={a?.check_state ?? th.check_state} />
        </View>
      </View>
    </Pressable>
  );
}
