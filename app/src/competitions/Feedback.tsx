import React, {useCallback, useEffect, useState} from 'react';
import {Alert, Pressable, Text, TextInput, View} from 'react-native';

import {errorText} from '../api/client';
import {Note, appliesText, competitionsApi, seconds, toName} from '../api/competitions';
import {HeaderAction} from '../components/ui';
import {Sheet} from '../components/Sheet';
import {useTheme} from '../theme';
import {Section} from './parts';

/**
 * FEEDBACK (2026-12-06): your notes to a competition's competitors and judges. They go in
 * `feedback.jsonl`, which the runner reads when a build starts and when judging starts, so
 * a note never changes a build already running: each one says which round it reaches.
 */
export function useFeedback(projectId: string, slug: string) {
  const [notes, setNotes] = useState<Note[] | null>(null);
  const [targets, setTargets] = useState<string[]>(['all', 'judge']);
  const load = useCallback(async () => {
    try {
      const got = await competitionsApi.feedback(projectId, slug);
      setNotes(Array.isArray(got?.notes) ? got.notes : []);
      if (Array.isArray(got?.targets) && got.targets.length) setTargets(got.targets);
    } catch {
      // An older server has no feedback: the board shows none.
    }
  }, [projectId, slug]);
  useEffect(() => {
    load();
  }, [load]);
  return {notes, targets, load};
}

const MAX = 4000;

/** The composer: who it is for, and what to say. */
export function FeedbackSheet({
  open,
  onClose,
  projectId,
  slug,
  targets,
  models,
  to: initial,
  onSent,
  ended,
}: {
  open: boolean;
  onClose: () => void;
  projectId: string;
  slug: string;
  targets: string[];
  models: Record<string, string>;
  to?: string;
  onSent?: (n: Note) => void;
  /** The competition has finished: notes reach it only if it keeps going. */
  ended?: boolean;
}) {
  const t = useTheme();
  const [to, setTo] = useState(initial ?? 'all');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) setTo(initial ?? 'all');
  }, [open, initial]);
  // Everyone first, the competitors, the judge last.
  const order = ['all', ...targets.filter(x => x !== 'all' && x !== 'judge'), 'judge'];
  const send = async () => {
    setBusy(true);
    try {
      const n = await competitionsApi.sendFeedback(projectId, slug, to, text.trim());
      setText('');
      onSent?.(n);
      onClose();
    } catch (e) {
      Alert.alert('Party', errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Feedback"
      action={<HeaderAction label={busy ? 'Sending…' : 'Send'} disabled={busy || !text.trim()} onPress={send} />}>
      <View style={{paddingHorizontal: 16, paddingBottom: 12}}>
        <Text style={{color: t.muted, fontSize: 13, marginBottom: 6}}>To</Text>
        <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 12}}>
          {order.map(x => (
            <Pressable
              key={x}
              accessibilityRole="radio"
              accessibilityState={{selected: x === to}}
              accessibilityLabel={`To ${toName(x, models)}`}
              onPress={() => setTo(x)}
              style={{paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16, backgroundColor: x === to ? t.accent : t.surfaceHigh}}>
              <Text numberOfLines={1} style={{color: x === to ? t.onAccent : t.text, fontWeight: '600', fontSize: 13}}>
                {toName(x, models)}
              </Text>
            </Pressable>
          ))}
        </View>
        <TextInput
          accessibilityLabel="Feedback text"
          value={text}
          onChangeText={v => setText(v.slice(0, MAX))}
          placeholder={to === 'judge' ? 'What the judge should weigh' : 'What to change in the next build'}
          placeholderTextColor={t.faint}
          multiline
          style={{
            minHeight: 110,
            maxHeight: 260,
            color: t.text,
            backgroundColor: t.surfaceHigh,
            borderRadius: 12,
            padding: 12,
            fontSize: 15,
            textAlignVertical: 'top',
          }}
        />
        <Text style={{color: t.faint, fontSize: 12, marginTop: 6}}>
          {ended
            ? 'The competition has finished: this applies if you keep going.'
            : to === 'judge'
            ? 'The judge reads it at the next judging.'
            : to === 'all'
            ? 'Every competitor reads it when its next build starts, and the judge at the next judging.'
            : `${to} reads it when its next build starts.`}
        </Text>
      </View>
    </Sheet>
  );
}

const when = (ts: string) => {
  const s = seconds(ts);
  return s ? new Date(s * 1000).toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) : '';
};

/** Your notes, newest first; a long press takes one back. */
export function NotesList({
  notes,
  models,
  projectId,
  slug,
  onChanged,
}: {
  notes: Note[];
  models: Record<string, string>;
  projectId: string;
  slug: string;
  onChanged: () => void;
}) {
  const t = useTheme();
  if (!notes.length) return null;
  const remove = (n: Note) =>
    Alert.alert('Delete this note?', 'Builds and judging that already read it keep what they read.', [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Delete',
        style: 'destructive',
        onPress: async () => {
          try {
            await competitionsApi.deleteFeedback(projectId, slug, n);
          } catch (e) {
            Alert.alert('Party', errorText(e));
          }
          onChanged();
        },
      },
    ]);
  return (
    <View style={{paddingHorizontal: 4, marginTop: 10}}>
      <Section text={`Your feedback · ${notes.length}`} />
      {notes.map(n => (
        <Pressable
          key={`${n.index}-${n.ts}`}
          accessibilityRole="button"
          accessibilityLabel={`Feedback to ${toName(n.to, models)}`}
          onLongPress={() => remove(n)}
          style={({pressed}) => ({paddingVertical: 6, borderRadius: 8, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
          <View style={{flexDirection: 'row', alignItems: 'center'}}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 13, fontWeight: '700'}}>
              {`To ${toName(n.to, models)}`}
            </Text>
            <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.faint, fontSize: 11}}>
              {when(n.ts)}
            </Text>
          </View>
          <Text numberOfLines={6} style={{color: t.text, fontSize: 14, lineHeight: 19, marginTop: 2}}>
            {n.text}
          </Text>
          <Text numberOfLines={1} style={{color: n.applies.builds || n.applies.judging ? t.muted : t.warn, fontSize: 12, marginTop: 2}}>
            {appliesText(n)}
          </Text>
        </Pressable>
      ))}
    </View>
  );
}
