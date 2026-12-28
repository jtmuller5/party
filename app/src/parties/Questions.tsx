import React, {useCallback, useEffect, useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';
import {CircleHelp} from 'lucide-react-native';
import {LinkedText} from 'chatkit';

import {errorText} from '../api/client';
import {partiesApi, Party, PartyImage, PartyQuestion} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Md} from '../components/ui';
import {Button, Field} from '../loops/loop/form';
import {useTheme} from '../theme';
import {agoText} from '../units/stats';
import {Pictures} from './Pictures';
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

/** The pictures shown with a question: from its thread when the server leaves them out. */
function useImages(q: PartyQuestion): PartyImage[] {
  const [found, setFound] = useState<PartyImage[]>([]);
  const missing = !q.images;
  useEffect(() => {
    if (!missing) return;
    let live = true;
    partiesApi.thread(q.party_id, q.id).then(
      d => live && setFound(d.thread.images ?? []),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [missing, q.party_id, q.id]);
  return q.images ?? found;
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
  // Kept here: looking at a picture closes the sheet.
  const [draft, setDraft] = useState('');
  const images = useImages(q);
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
  const check = async () => {
    setBusy('check');
    try {
      await partiesApi.checkQuestion(q.party_id, q.id);
      setWriting(false);
      toast('The coordinator is checking');
      onAnswered();
    } catch (e) {
      Alert.alert('Could not ask', errorText(e));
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
            {from ? q.party_title : `${q.author} asks you`}
          </Text>
        </View>
        <LinkedText text={q.title} linkColor={t.accent} style={{fontSize: 17, lineHeight: 23, fontWeight: '700', marginTop: 6}} />
        <Text style={{color: t.muted, fontSize: 13, marginTop: 2}}>{`Asked ${askedAt(q.created_at)}${q.blocking === false ? '. The work goes on meanwhile.' : ''}`}</Text>
        {!!q.body && (
          <LinkedText text={q.body.replace(/^#+ /gm, '').replace(/[*`]/g, '').replace(/\s+/g, ' ')} linkColor={t.accent} numberOfLines={3} style={{fontSize: 14, lineHeight: 20, marginTop: 4}} />
        )}
        <Standing question={q} />
      </Pressable>
      <Pictures partyId={q.party_id} images={images} title={q.title} />
      <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12}}>
        {q.options.map(o => (
          <Button key={o} kind="outline" label={o} busy={busy === o} disabled={!!busy} onPress={() => answer(o)} />
        ))}
        <Button kind={q.options.length ? 'text' : undefined} label={q.options.length ? 'Something else' : 'Answer'} disabled={!!busy} onPress={() => setWriting(true)} />
      </View>
      <Sheet open={writing} onClose={() => setWriting(false)} title={q.title}>
        <Answer
          question={q}
          images={images}
          onPicture={() => setWriting(false)}
          text={draft}
          setText={setDraft}
          busy={busy}
          onAnswer={answer}
          onCheck={check}
          onThread={() => {
            setWriting(false);
            onOpen();
          }}
        />
      </Sheet>
    </View>
  );
}

/** "4h ago, 9:12" today; with the day before that. */
export function askedAt(ts: number, now = new Date()): string {
  const d = new Date(ts * 1000);
  const time = `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`;
  const day = d.toDateString() === now.toDateString() ? '' : `${d.toDateString().slice(0, 10)} `;
  return `${agoText(ts, now.getTime() / 1000)}, ${day}${time}`;
}

/** Whether it still matters, once somebody looked. */
function Standing({question: q}: {question: PartyQuestion}) {
  const t = useTheme();
  const text = q.checking ? 'The coordinator is checking whether this still matters.' : q.kept_at ? `Still needed (checked ${agoText(q.kept_at)}): ${q.kept_note}` : '';
  return text ? <Text style={{color: t.muted, fontSize: 13, lineHeight: 18, marginTop: 6}}>{text}</Text> : null;
}

function Answer({
  question: q,
  images,
  onPicture,
  text,
  setText,
  busy,
  onAnswer,
  onCheck,
  onThread,
}: {
  question: PartyQuestion;
  images: PartyImage[];
  onPicture: () => void;
  text: string;
  setText: (text: string) => void;
  busy: string;
  onAnswer: (text: string) => void;
  onCheck: () => void;
  onThread: () => void;
}) {
  const t = useTheme();
  return (
    <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
      <Text numberOfLines={1} style={{color: t.muted, fontSize: 13}}>{`${q.author} · ${q.party_title}`}</Text>
      <Text style={{color: t.muted, fontSize: 13, marginBottom: 6}}>{`Asked ${askedAt(q.created_at)}`}</Text>
      {!!q.body && <Md text={q.body} />}
      <Pictures partyId={q.party_id} images={images} title={q.title} onOpen={onPicture} />
      <Standing question={q} />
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
        {!q.checking && <Button kind="text" label="Still needed?" busy={busy === 'check'} disabled={!!busy} onPress={onCheck} />}
        <Button kind="text" label="Open the thread" onPress={onThread} />
      </View>
    </View>
  );
}
