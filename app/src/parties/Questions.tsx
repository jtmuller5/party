import React, {useCallback, useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';
import {CircleHelp} from 'lucide-react-native';

import {errorText} from '../api/client';
import {partiesApi, Party, PartyQuestion} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Md} from '../components/ui';
import {Button, Field} from '../loops/loop/form';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {usePolled} from './pieces';

/** Every open question for you, from every party. Empty on a server that has none. */
export function useQuestions() {
  const get = useCallback(async () => {
    const got = await partiesApi.questions();
    return Array.isArray(got) ? got : [];
  }, []);
  const {data, load} = usePolled(get, 10000);
  return {questions: data ?? [], load};
}

/** What one party asks, under its row in a list of parties. */
export function QuestionsOf({party, asked, onOpen, onAnswered}: {party: Party; asked: ReturnType<typeof useQuestions>; onOpen: () => void; onAnswered: () => void}) {
  const its = asked.questions.filter(q => q.party_id === party.id);
  if (!its.length) return null;
  return (
    <View style={{marginTop: 4, marginBottom: 8}}>
      {its.map(q => (
        <QuestionCard
          key={q.id}
          question={q}
          onOpen={onOpen}
          onAnswered={() => {
            asked.load();
            onAnswered();
          }}
        />
      ))}
    </View>
  );
}

/** ONE QUESTION FOR YOU, answered where you see it: tap an answer, or write your own. */
export function QuestionCard({
  question: q,
  from,
  onOpen,
  onAnswered,
}: {
  question: PartyQuestion;
  /** Names the party too, where the card is not on that party's page. */
  from?: boolean;
  onOpen: () => void;
  onAnswered: () => void;
}) {
  const t = useTheme();
  const [busy, setBusy] = useState('');
  const [writing, setWriting] = useState(false);
  const [sent, setSent] = useState(false);
  const answer = async (text: string) => {
    setBusy(text);
    try {
      await partiesApi.comment(q.party_id, q.id, text);
      setSent(true);
      setWriting(false);
      toast('Answer sent');
      onAnswered();
    } catch (e) {
      Alert.alert('Could not send it', errorText(e));
    }
    setBusy('');
  };
  if (sent) return null;
  return (
    <View style={{backgroundColor: t.warnSoft, borderRadius: 14, padding: 14, marginBottom: 12}}>
      <Pressable accessibilityRole="button" accessibilityLabel={`Question ${q.title}`} onPress={() => setWriting(true)}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <CircleHelp color={t.warn} size={16} />
          <Text numberOfLines={1} style={{flex: 1, color: t.warn, fontSize: 13, fontWeight: '700', marginLeft: 6}}>
            {`${from ? q.party_title : `${q.author} asks you`} · ${ago(q.created_at)}`}
          </Text>
        </View>
        <Text style={{color: t.text, fontSize: 17, lineHeight: 23, fontWeight: '700', marginTop: 6}}>{q.title}</Text>
        {!!q.body && (
          <Text numberOfLines={3} style={{color: t.text, fontSize: 14, lineHeight: 20, marginTop: 4}}>
            {q.body.replace(/[*`#]/g, '').replace(/\s+/g, ' ')}
          </Text>
        )}
      </Pressable>
      <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12}}>
        {q.options.map(o => (
          <Button key={o} kind="outline" label={o} busy={busy === o} disabled={!!busy} onPress={() => answer(o)} />
        ))}
        <Button kind={q.options.length ? 'text' : undefined} label={q.options.length ? 'Something else' : 'Answer'} disabled={!!busy} onPress={() => setWriting(true)} />
      </View>
      <Sheet open={writing} onClose={() => setWriting(false)} title={q.title}>
        <Answer
          question={q}
          busy={busy}
          onAnswer={answer}
          onThread={() => {
            setWriting(false);
            onOpen();
          }}
        />
      </Sheet>
    </View>
  );
}

function Answer({question: q, busy, onAnswer, onThread}: {question: PartyQuestion; busy: string; onAnswer: (text: string) => void; onThread: () => void}) {
  const t = useTheme();
  const [text, setText] = useState('');
  return (
    <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
      <Text style={{color: t.muted, fontSize: 13, marginBottom: 6}}>{`${q.author} · ${q.party_title}`}</Text>
      {!!q.body && <Md text={q.body} />}
      <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginVertical: 12}}>
        {q.options.map(o => (
          <Button key={o} kind="outline" label={o} busy={busy === o} disabled={!!busy} onPress={() => onAnswer(o)} />
        ))}
      </View>
      <Field accessibilityLabel="Your answer" placeholder="Write your own answer" value={text} onChangeText={setText} multiline autoCapitalize="sentences" />
      <View style={{height: 12}} />
      <Button label="Send" busy={!!text && busy === text.trim()} disabled={!text.trim() || !!busy} onPress={() => onAnswer(text.trim())} />
      <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8}}>
        <Button kind="text" label="You decide" disabled={!!busy} onPress={() => onAnswer('You decide: go on with what you think is best.')} />
        <Button kind="text" label="Open the thread" onPress={onThread} />
      </View>
    </View>
  );
}
