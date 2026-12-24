import React, {useCallback, useState} from 'react';
import {ActivityIndicator, Alert, KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, TextInput, View} from 'react-native';
import {SendHorizontal} from 'lucide-react-native';

import {errorText} from '../api/client';
import {AuthorRole, partiesApi, PartyAgent, PartyComment} from '../api/parties';
import {ErrorNote, Header, Loading, Md} from '../components/ui';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import type {Look} from './look';
import {MentionBar} from './Mentions';
import {lookOf, RoleFace, roleColor, usePolled} from './pieces';

const KIND: Record<PartyComment['kind'], string> = {comment: '', result: 'Result', check: 'Check', flag: 'Flag'};

/** ONE THREAD: what opened it, its comments in order (one layer deep), and a box to add yours. */
export default function ThreadScreen({partyId, threadId, title, agents, onChanged}: {partyId: string; threadId: number; title: string; /** Who can be tagged, and how they look. */ agents: PartyAgent[]; onChanged?: () => void}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const get = useCallback(() => partiesApi.thread(partyId, threadId), [partyId, threadId]);
  const {data, error, load, put} = usePolled(get, 5000);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true);
    try {
      put(await partiesApi.comment(partyId, threadId, text.trim()));
      setText('');
      onChanged?.();
    } catch (e) {
      Alert.alert('Could not post it', errorText(e));
    }
    setBusy(false);
  };
  const th = data?.thread;
  const lookFor = (name: string) => lookOf(agents.find(a => a.name === name));
  // Who the server puts a comment to: the thread's agent, else the coordinator.
  const who = th?.agent || (th && ['engineer', 'researcher', 'verifier'].includes(th.role) ? th.author : 'Coordinator');
  const subtitle = th
    ? [th.kind[0].toUpperCase() + th.kind.slice(1), th.open ? (th.to === 'user' ? 'waits for you' : 'not answered yet') : null, `${data.comments.length} ${data.comments.length === 1 ? 'comment' : 'comments'}`]
        .filter(Boolean)
        .join(' · ')
    : undefined;
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={th?.title || title} subtitle={subtitle} />
      {!th ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <KeyboardAvoidingView style={{flex: 1}} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding: 16, paddingBottom: 24}}>
            <Post author={th.author} role={th.role} look={lookFor(th.author)} at={th.created_at} body={th.body} />
            <View style={{height: 1, backgroundColor: t.line, marginVertical: 14}} />
            {data.comments.map(c => (
              <View
                key={c.id}
                style={{
                  marginBottom: 18,
                  ...(c.kind === 'flag' ? {borderLeftWidth: 3, borderColor: t.error, paddingLeft: 10} : null),
                }}>
                <Post author={c.author} role={c.role} look={lookFor(c.author)} at={c.created_at} body={c.body} kind={KIND[c.kind]} flag={c.kind === 'flag'} />
              </View>
            ))}
            {!data.comments.length && <Text style={{color: t.faint, fontSize: 14}}>No comments yet</Text>}
            {!!error && <Text style={{color: t.error, fontSize: 13}}>{error}</Text>}
          </ScrollView>
          <View style={{paddingHorizontal: 12, borderTopWidth: 1, borderColor: t.line, backgroundColor: t.surface}}>
            <MentionBar text={text} onChange={setText} agents={agents} />
          </View>
          <View style={{flexDirection: 'row', alignItems: 'flex-end', paddingHorizontal: 12, paddingTop: 8, paddingBottom: 8 + insets.bottom, backgroundColor: t.surface}}>
            <TextInput
              accessibilityLabel="Comment"
              value={text}
              onChangeText={setText}
              multiline
              placeholder={`${th.open && th.to === 'user' ? 'Answer' : 'Write to'} ${who}`}
              placeholderTextColor={t.faint}
              style={{flex: 1, maxHeight: 140, color: t.text, backgroundColor: t.surfaceHigh, borderRadius: 18, paddingHorizontal: 14, paddingVertical: 9, fontSize: 15}}
            />
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Post comment"
              accessibilityState={{disabled: busy || !text.trim()}}
              disabled={busy || !text.trim()}
              hitSlop={6}
              onPress={send}
              style={{padding: 9, marginLeft: 6, opacity: busy || !text.trim() ? 0.4 : 1}}>
              {busy ? <ActivityIndicator color={t.accent} /> : <SendHorizontal color={t.accent} size={24} />}
            </Pressable>
          </View>
        </KeyboardAvoidingView>
      )}
    </View>
  );
}

function Post({author, role, look, at, body, kind, flag}: {author: string; role: AuthorRole; look?: Look; at: number; body: string; kind?: string; flag?: boolean}) {
  const t = useTheme();
  return (
    <View>
      <View style={{flexDirection: 'row', alignItems: 'center', marginBottom: 6}}>
        <RoleFace role={role} look={look} size={28} />
        <Text numberOfLines={1} style={{flex: 1, color: roleColor(t, role), fontSize: 14, fontWeight: '700', marginLeft: 8}}>
          {author}
        </Text>
        {!!kind && (
          <Text numberOfLines={1} style={{flexShrink: 0, color: flag ? t.error : t.muted, fontSize: 12, fontWeight: '700', marginLeft: 8}}>
            {kind}
          </Text>
        )}
        <Text numberOfLines={1} style={{flexShrink: 0, color: t.faint, fontSize: 12, marginLeft: 8}}>
          {ago(at)}
        </Text>
      </View>
      <Md text={body} />
    </View>
  );
}
