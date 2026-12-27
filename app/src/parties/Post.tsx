import React, {useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {LinkedText} from 'chatkit';
import {MessageCircle, Pin} from 'lucide-react-native';

import {agentStatus, atWork, overview, PartyAgent, PartyThread, PartyUpdate, updatePreview} from '../api/parties';
import {Md} from '../components/ui';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {FaceButton, OpenAgent} from './AgentPage';
import {Pictures} from './Pictures';
import {CheckTag, lookOf, RoleFace, runsOn} from './pieces';

/**
 * ONE THREAD AS A TWEET (2026-12-25): whoever is on it says how it goes, in a few whole
 * sentences that stand without a title. The post opens the agent's whole session, the bubble under it what was said in the thread.
 */
export function Post({partyId, thread: th, agent: a, by, onOpen, onComments, onAgent}: {onAgent: OpenAgent; partyId: string; thread: PartyThread; agent?: PartyAgent; /** Who says it, once the agent has moved on too. */ by?: PartyAgent; onOpen: () => void; onComments: () => void}) {
  const t = useTheme();
  const status = a?.status ?? th.agent_status;
  const who = a ?? by;
  const role = who?.role ?? th.by_role ?? th.role;
  const working = !!a && atWork(a);
  const failed = status === 'failed' || status === 'stuck';
  const count = `${th.comments} ${th.comments === 1 ? 'comment' : 'comments'}`;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Post ${th.title}${status ? `, ${agentStatus(status).toLowerCase()}` : ''}`}
      onPress={onOpen}
      style={({pressed}) => ({flexDirection: 'row', paddingHorizontal: 16, paddingTop: 14, paddingBottom: 6, borderBottomWidth: 1, borderBottomColor: t.line, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <FaceButton name={who?.name ?? 'Coordinator'} onPress={who || role === 'coordinator' ? () => onAgent(who ?? null) : undefined}>
        <RoleFace role={role} look={lookOf(who)} size={42} model={runsOn(who)} />
      </FaceButton>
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
        <LinkedText text={overview(th, a)} linkColor={t.accent} style={{color: t.text, fontSize: 16, lineHeight: 23, marginTop: 2}} />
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

/**
 * THE COORDINATOR'S UPDATE as a post like the others: its headline and first sentences, and a
 * tap opens the rest in place. The newest is pinned above the feed.
 */
export function UpdatePost({update: u, pinned, busy, model, onAgent}: {onAgent: OpenAgent; update: PartyUpdate; /** What the coordinator runs on. */ model?: string; pinned?: boolean; /** The coordinator is at the next step. */ busy?: boolean}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const {text, more} = updatePreview(u);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${pinned ? 'Pinned update' : 'Update'} ${u.headline}`}
      accessibilityState={more ? {expanded: open} : undefined}
      onPress={more ? () => setOpen(o => !o) : undefined}
      style={({pressed}) => ({flexDirection: 'row', paddingHorizontal: 16, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: t.line, backgroundColor: pressed ? t.surfaceHigh : pinned ? t.surface : 'transparent'})}>
      <FaceButton name="Coordinator" onPress={() => onAgent(null)}>
        <RoleFace role="coordinator" size={42} model={model} />
      </FaceButton>
      <View style={{flex: 1, marginLeft: 12}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.text, fontSize: 15, fontWeight: '700'}}>
            Coordinator
          </Text>
          <Text numberOfLines={1} style={{flexShrink: 0, color: busy ? t.accent : t.muted, fontSize: 13, marginLeft: 6}}>
            {[busy ? 'Working' : null, ago(u.created_at)].filter(Boolean).join(' · ')}
          </Text>
          <View style={{flex: 1}} />
          {pinned && <Pin color={t.muted} size={15} />}
        </View>
        <LinkedText text={u.headline} linkColor={t.accent} style={{color: t.text, fontSize: 16, lineHeight: 23, fontWeight: '700', marginTop: 2}} />
        {open ? <Md text={u.body.trim()} /> : !!text && <LinkedText text={text} linkColor={t.accent} style={{color: t.text, fontSize: 16, lineHeight: 23, marginTop: 4}} />}
        {more && <Text style={{color: t.accent, fontWeight: '600', marginTop: 6}}>{open ? 'Show less' : 'Read all'}</Text>}
      </View>
    </Pressable>
  );
}
