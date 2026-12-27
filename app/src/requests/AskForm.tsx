import React, {useMemo, useState} from 'react';
import {Linking, Pressable, Text, TextInput, View} from 'react-native';
import {ChevronDown, ExternalLink} from 'lucide-react-native';

import {LinkedText} from 'chatkit';
import type {Question} from '../api/types';
import {Sheet, SheetRow} from '../components/Sheet';
import {Md} from '../components/ui';
import {useTheme} from '../theme';

/**
 * The form of an agent's request (Gus's agent_ask_card.dart): a short intro, then each
 * question as its control. Submit sends `{answers: {id: value}, note?}`. What is typed
 * stays here until it is sent, so a poll never wipes it: the form is keyed by its id.
 *
 * Types: text, long, choice (chips, or a picker above six options), multi, yes_no, number.
 */
const CHIPS_MAX = 6;

type Picked = Record<string, string | boolean | string[] | null>;

function initial(questions: Question[]): {text: Record<string, string>; picked: Picked} {
  const text: Record<string, string> = {};
  const picked: Picked = {};
  for (const q of questions) {
    const d = q.default;
    switch (q.type) {
      case 'choice':
        picked[q.id] = typeof d === 'string' && q.options?.includes(d) ? d : null;
        break;
      case 'multi': {
        const opts = q.options ?? [];
        const list = Array.isArray(d) ? d : typeof d === 'string' ? [d] : [];
        picked[q.id] = list.filter((x): x is string => typeof x === 'string' && opts.includes(x));
        break;
      }
      case 'yes_no': {
        let v: boolean | null = null;
        if (typeof d === 'boolean') v = d;
        if (typeof d === 'string') {
          const s = d.toLowerCase();
          if (s === 'yes' || s === 'true') v = true;
          if (s === 'no' || s === 'false') v = false;
        }
        picked[q.id] = v;
        break;
      }
      default:
        text[q.id] = d == null ? '' : String(d);
    }
  }
  return {text, picked};
}

const parseNumber = (s: string): number | null => {
  const v = s.trim();
  if (!v || !/^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/.test(v)) return null;
  return Number(v);
};

export function AskForm({
  intro,
  questions: given,
  submit,
}: {
  intro?: string;
  questions: Question[];
  submit: (reply: {answers: Record<string, unknown>; note?: string}) => Promise<boolean>;
}) {
  const t = useTheme();
  const questions = useMemo(() => given ?? [], [given]);
  const [state] = useState(() => initial(questions));
  const [text, setText] = useState(state.text);
  const [picked, setPicked] = useState<Picked>(state.picked);
  const [note, setNote] = useState('');
  const [noting, setNoting] = useState(false);
  const [sending, setSending] = useState(false);
  const [picking, setPicking] = useState<Question | null>(null);

  const value = (q: Question): unknown => {
    switch (q.type) {
      case 'choice':
      case 'yes_no':
        return picked[q.id] ?? null;
      case 'multi': {
        const s = (picked[q.id] as string[]) ?? [];
        return s.length ? s : null;
      }
      case 'number':
        return parseNumber(text[q.id] ?? '');
      default: {
        const s = (text[q.id] ?? '').trim();
        return s ? s : null;
      }
    }
  };
  const complete = questions.every(q => q.optional || value(q) != null);

  const send = async () => {
    setSending(true);
    const answers: Record<string, unknown> = {};
    for (const q of questions) answers[q.id] = value(q);
    const ok = await submit({answers, ...(note.trim() ? {note: note.trim()} : {})});
    if (!ok) setSending(false);
  };

  const chip = (label: string, on: boolean, onPress: () => void, key: string) => (
    <Pressable
      key={key}
      accessibilityRole="button"
      accessibilityState={{selected: on}}
      accessibilityLabel={label}
      onPress={onPress}
      style={{
        paddingHorizontal: 12,
        paddingVertical: 6,
        borderRadius: 8,
        borderWidth: 1,
        borderColor: on ? t.accent : t.line,
        backgroundColor: on ? t.accentSoft : t.surface,
        maxWidth: '100%',
      }}>
      <Text numberOfLines={2} style={{color: on ? t.accent : t.text, fontWeight: on ? '600' : '400'}}>
        {label}
      </Text>
    </Pressable>
  );

  const input = (q: Question) => {
    const long = q.type === 'long';
    const number = q.type === 'number';
    const v = text[q.id] ?? '';
    const bad = number && v.trim() !== '' && parseNumber(v) == null;
    return (
      <>
        <TextInput
          accessibilityLabel={q.label}
          value={v}
          onChangeText={s => setText({...text, [q.id]: s})}
          placeholder={q.placeholder}
          placeholderTextColor={t.faint}
          multiline={long}
          keyboardType={number ? 'numbers-and-punctuation' : 'default'}
          style={{
            color: t.text,
            borderWidth: 1,
            borderColor: bad ? t.error : t.line,
            borderRadius: 8,
            paddingHorizontal: 10,
            paddingVertical: 8,
            fontSize: 15,
            minHeight: long ? 80 : undefined,
            maxHeight: long ? 180 : undefined,
            textAlignVertical: long ? 'top' : 'center',
            backgroundColor: t.surface,
          }}
        />
        {bad && <Text style={{color: t.error, fontSize: 12, marginTop: 2}}>A number</Text>}
      </>
    );
  };

  const control = (q: Question) => {
    switch (q.type) {
      case 'choice': {
        const opts = q.options ?? [];
        const cur = picked[q.id] as string | null;
        if (opts.length > CHIPS_MAX) {
          return (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${q.label}: ${cur ?? 'Choose'}`}
              onPress={() => setPicking(q)}
              style={{
                flexDirection: 'row',
                alignItems: 'center',
                borderWidth: 1,
                borderColor: t.line,
                borderRadius: 8,
                paddingHorizontal: 10,
                paddingVertical: 9,
                backgroundColor: t.surface,
              }}>
              <Text numberOfLines={1} style={{flex: 1, color: cur ? t.text : t.faint, fontSize: 15}}>
                {cur ?? q.placeholder ?? 'Choose'}
              </Text>
              <ChevronDown size={18} color={t.muted} />
            </Pressable>
          );
        }
        return (
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 6}}>
            {opts.map(o => chip(o, cur === o, () => setPicked({...picked, [q.id]: cur === o ? null : o}), o))}
          </View>
        );
      }
      case 'multi': {
        const cur = (picked[q.id] as string[]) ?? [];
        return (
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 6}}>
            {(q.options ?? []).map(o =>
              chip(
                o,
                cur.includes(o),
                () => setPicked({...picked, [q.id]: cur.includes(o) ? cur.filter(x => x !== o) : [...cur, o]}),
                o,
              ),
            )}
          </View>
        );
      }
      case 'yes_no': {
        const cur = picked[q.id] as boolean | null;
        return (
          <View style={{flexDirection: 'row', gap: 6}}>
            {chip('Yes', cur === true, () => setPicked({...picked, [q.id]: cur === true ? null : true}), 'yes')}
            {chip('No', cur === false, () => setPicked({...picked, [q.id]: cur === false ? null : false}), 'no')}
          </View>
        );
      }
      default:
        return input(q);
    }
  };

  return (
    <View>
      {!!intro && <Md text={intro} small />}
      {questions.map(q => (
        <View key={q.id} style={{marginTop: 10}}>
          <Text style={{color: t.text, fontSize: 14, fontWeight: '600'}}>
            <LinkedText text={q.label} linkColor={t.accent} style={{fontSize: 14, lineHeight: undefined}} />
            {q.optional ? <Text style={{color: t.faint, fontWeight: '400', fontSize: 12}}>{'  optional'}</Text> : null}
          </Text>
          {(!!q.help || !!q.link) && (
            <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 2}}>
              <LinkedText text={q.help ?? ''} linkColor={t.accent} style={{flex: 1, color: t.muted, fontSize: 12, lineHeight: 17}} />
              {!!q.link && (
                <Pressable
                  accessibilityRole="link"
                  accessibilityLabel="Open link"
                  onPress={() => Linking.openURL(q.link!).catch(() => {})}
                  style={{flexDirection: 'row', alignItems: 'center', paddingLeft: 8, paddingVertical: 4}}>
                  <ExternalLink size={14} color={t.accent} />
                  <Text style={{color: t.accent, marginLeft: 4, fontWeight: '600'}}>Open</Text>
                </Pressable>
              )}
            </View>
          )}
          <View style={{height: 6}} />
          {control(q)}
        </View>
      ))}
      {noting && (
        <TextInput
          accessibilityLabel="Note for the agent"
          value={note}
          onChangeText={setNote}
          placeholder="Note for the agent"
          placeholderTextColor={t.faint}
          multiline
          style={{
            marginTop: 10,
            color: t.text,
            borderWidth: 1,
            borderColor: t.line,
            borderRadius: 8,
            paddingHorizontal: 10,
            paddingVertical: 8,
            fontSize: 15,
            maxHeight: 120,
            backgroundColor: t.surface,
          }}
        />
      )}
      <View style={{flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'flex-end', alignItems: 'center', marginTop: 10, gap: 8}}>
        {!noting && (
          <Pressable accessibilityRole="button" accessibilityLabel="Add a note" onPress={() => setNoting(true)} style={{paddingVertical: 8, paddingHorizontal: 8}}>
            <Text style={{color: t.accent, fontWeight: '600'}}>Add a note</Text>
          </Pressable>
        )}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Submit"
          accessibilityState={{disabled: !complete || sending}}
          disabled={!complete || sending}
          onPress={send}
          style={{
            backgroundColor: t.accent,
            borderRadius: 18,
            paddingHorizontal: 18,
            paddingVertical: 8,
            opacity: !complete || sending ? 0.4 : 1,
          }}>
          <Text style={{color: t.onAccent, fontWeight: '700'}}>Submit</Text>
        </Pressable>
      </View>
      <Sheet open={!!picking} onClose={() => setPicking(null)} title={picking?.label}>
        {(picking?.options ?? []).map(o => (
          <SheetRow
            key={o}
            label={o}
            selected={picked[picking!.id] === o}
            onPress={() => {
              setPicked({...picked, [picking!.id]: o});
              setPicking(null);
            }}
          />
        ))}
      </Sheet>
    </View>
  );
}
