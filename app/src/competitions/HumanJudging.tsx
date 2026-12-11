import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Linking, PanResponder, Pressable, RefreshControl, ScrollView, Text, TextInput, View} from 'react-native';
import {ExternalLink, Minus, Plus, Video} from 'lucide-react-native';

import {errorText, useConnection} from '../api/client';
import {HumanCard, HumanRound, fmtScore, humanApi, judgingOrder, snapScore} from '../api/competitions';
import {toast} from '../components/Toast';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, HeaderAction, Loading} from '../components/ui';
import {usePref} from '../prefs';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ImageGrid} from './parts';

/**
 * JUDGE A ROUND YOURSELF (a human-judged competition, skills/compete/human.py): one card per
 * entry under a letter (blind: no label, no model), with its screenshots, its live page (opened
 * in the browser through a short-lived preview link), its recordings and its write-up, and a
 * 0–10 slider in steps of 0.5 with an optional note. The stack re-sorts by score each time a
 * slider is let go (not while it moves: a card must not jump from under a finger), so the
 * order is visible while you score; ties keep their place. Submit (the app bar) is on once
 * every playable entry has a score; it confirms the order in a sheet, writes the verdict and
 * reveals who built what. Scores in progress are kept on the device until submitted.
 */
type Draft = {scores: Record<string, number>; notes: Record<string, string>};

export default function HumanJudgingScreen({
  projectId,
  slug,
  round,
  title,
  onDone,
}: {
  projectId: string;
  slug: string;
  round: number;
  title: string;
  onDone?: () => void;
}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const [data, setData] = useState<HumanRound | null>(null);
  const [error, setError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [draft, setDraft] = usePref<Draft>(`judge.${projectId}.${slug}.${round}`, {scores: {}, notes: {}});
  const [order, setOrder] = useState<string[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [sending, setSending] = useState(false);
  // A slider being dragged: drawn at once, saved (and the stack re-sorted) when let go.
  const [moving, setMoving] = useState<Record<string, number>>({});

  const load = useCallback(async () => {
    try {
      const got = await humanApi.round(projectId, slug, round);
      setData(got);
      setError('');
    } catch (e) {
      setError(errorText(e));
    }
  }, [projectId, slug, round]);
  useEffect(() => {
    load();
  }, [load]);

  const judged = !!data?.verdict;
  // Before the verdict: your draft. After: the scores as saved.
  const scores: Record<string, number | undefined> = useMemo(() => {
    if (!data) return {};
    if (judged) return Object.fromEntries(data.cards.map(c => [c.alias, c.score ?? undefined]));
    return {...draft.scores, ...moving};
  }, [data, judged, draft.scores, moving]);
  const resort = useCallback(
    (s: Record<string, number | undefined>) => data && setOrder(judgingOrder(data.cards, s)),
    [data],
  );
  useEffect(() => {
    if (!data) return;
    setOrder(judged && data.verdict?.order.length ? data.verdict.order : judgingOrder(data.cards, scores));
    // Only when the round loads: later, the order changes when a slider is let go.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  const playable = (data?.cards ?? []).filter(c => !c.dq);
  const scored = playable.filter(c => scores[c.alias] !== undefined).length;
  const ready = !!data && !judged && data.awaiting && playable.length > 0 && scored === playable.length;
  const setScore = (alias: string, v: number, commit: boolean) => {
    if (!commit) return setMoving(m => ({...m, [alias]: snapScore(v)}));
    const next = {...draft.scores, [alias]: snapScore(v)};
    setMoving(m => {
      const rest = {...m};
      delete rest[alias];
      return rest;
    });
    setDraft({...draft, scores: next});
    resort(next);
  };
  const submit = async () => {
    if (!data) return;
    setSending(true);
    try {
      const body = Object.fromEntries(playable.map(c => [c.alias, {score: draft.scores[c.alias]!, note: draft.notes[c.alias] ?? ''}]));
      const got = await humanApi.submit(projectId, slug, round, body, order);
      setData(got.round);
      setConfirming(false);
      setDraft({scores: {}, notes: {}});
      toast(`Round ${round} scored${got.runner_started ? ': the runner is back up' : ''}`);
      onDone?.();
    } catch (e) {
      toast(`Not saved: ${errorText(e)}`);
    } finally {
      setSending(false);
    }
  };

  const byAlias = new Map((data?.cards ?? []).map(c => [c.alias, c]));
  const shown = order.map(a => byAlias.get(a)).filter(Boolean) as HumanCard[];
  const subtitle = !data
    ? undefined
    : judged
    ? `Round ${round} · judged, names revealed`
    : !data.awaiting
    ? `Round ${round} · not waiting for scores`
    : `Round ${round} · ${scored} of ${playable.length} scored`;

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={`Judge: ${title}`}
        subtitle={subtitle}
        actions={!judged && data?.awaiting ? <HeaderAction label="Submit" disabled={!ready} onPress={() => setConfirming(true)} /> : undefined}
      />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{padding: 12, paddingBottom: insets.bottom + 96}}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                await load();
                setRefreshing(false);
              }}
            />
          }>
          {shown.map((c, i) => (
            <EntryCard
              key={c.alias}
              card={c}
              place={judged || scores[c.alias] !== undefined ? i + 1 : null}
              projectId={projectId}
              slug={slug}
              round={round}
              title={title}
              score={scores[c.alias]}
              note={judged ? c.note ?? '' : draft.notes[c.alias] ?? ''}
              locked={judged || !data.awaiting}
              onScore={(v, commit) => setScore(c.alias, v, commit)}
              onNote={text => setDraft({...draft, notes: {...draft.notes, [c.alias]: text}})}
            />
          ))}
        </ScrollView>
      )}
      <Sheet open={confirming} onClose={() => setConfirming(false)} title={`Submit round ${round}?`}>
        <Text style={{color: t.muted, fontSize: 13, marginBottom: 8}}>
          The order below is what the competitors are told, with your notes. You cannot change it afterwards.
        </Text>
        {shown
          .filter(c => !c.dq)
          .map((c, i) => (
            <View key={c.alias} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 6}}>
              <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15}}>
                {`${i + 1}. Entry ${c.alias}`}
              </Text>
              <Text numberOfLines={1} style={{flexShrink: 0, color: t.text, fontSize: 15, fontWeight: '700'}}>
                {fmtScore(scores[c.alias])}
              </Text>
            </View>
          ))}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Submit scores"
          disabled={sending}
          onPress={submit}
          style={({pressed}) => ({
            marginTop: 12,
            paddingVertical: 12,
            borderRadius: 22,
            alignItems: 'center',
            backgroundColor: t.accent,
            opacity: sending ? 0.5 : pressed ? 0.8 : 1,
          })}>
          <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', fontSize: 15}}>
            {sending ? 'Saving…' : 'Submit scores'}
          </Text>
        </Pressable>
      </Sheet>
    </View>
  );
}

function EntryCard({
  card: c,
  place,
  projectId,
  slug,
  round,
  title,
  score,
  note,
  locked,
  onScore,
  onNote,
}: {
  card: HumanCard;
  place: number | null;
  projectId: string;
  slug: string;
  round: number;
  title: string;
  score: number | undefined;
  note: string;
  locked: boolean;
  onScore: (v: number, commit: boolean) => void;
  onNote: (text: string) => void;
}) {
  const t = useTheme();
  const conn = useConnection();
  const [open, setOpen] = useState(false);
  const openLink = async (which: 'site' | number) => {
    try {
      const link = await humanApi.preview(projectId, slug, round, c.alias);
      const path = which === 'site' ? link.url : link.videos[which];
      if (!path || !conn) return toast('Nothing to open');
      await Linking.openURL(`${conn.url}${path}`);
    } catch (e) {
      toast(`Could not open it: ${errorText(e)}`);
    }
  };
  const who = c.label ? [c.label, c.model].filter(Boolean).join(' · ') : null;
  return (
    <View style={{backgroundColor: t.surface, borderRadius: 12, padding: 12, marginBottom: 12, opacity: c.dq ? 0.7 : 1}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <View style={{flex: 1}}>
          <Text numberOfLines={1} style={{color: t.text, fontSize: 17, fontWeight: '700'}}>
            {[place ? `${place}.` : null, `Entry ${c.alias}`].filter(Boolean).join(' ')}
          </Text>
          {!!who && (
            <Text numberOfLines={1} style={{color: t.accent, fontSize: 13, fontWeight: '600'}}>
              {who}
            </Text>
          )}
        </View>
        <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: c.dq ? t.error : t.text, fontSize: 22, fontWeight: '800'}}>
          {c.dq ? 'DQ' : fmtScore(score)}
        </Text>
      </View>
      {c.dq && !!c.dq_reason && (
        <Text numberOfLines={4} style={{color: t.error, fontSize: 13, marginTop: 6}}>
          {c.dq_reason}
        </Text>
      )}
      {(c.site || c.videos.length > 0) && (
        <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10}}>
          {c.site && <LinkButton icon={ExternalLink} label="Open live page" onPress={() => openLink('site')} />}
          {c.videos.map((v, i) => (
            <LinkButton key={v} icon={Video} label={c.videos.length > 1 ? `Watch recording ${i + 1}` : 'Watch recording'} onPress={() => openLink(i)} />
          ))}
        </View>
      )}
      {c.images.length > 0 && (
        <View style={{marginTop: 10}}>
          <ImageGrid projectId={projectId} slug={slug} paths={c.images.slice(0, 6)} title={`${title}: entry ${c.alias}`} />
        </View>
      )}
      {!!c.writeup && (
        <Pressable accessibilityRole="button" accessibilityLabel={open ? 'Show less of the write-up' : 'Show the whole write-up'} onPress={() => setOpen(!open)}>
          <Text numberOfLines={open ? undefined : 4} style={{color: t.text, fontSize: 14, lineHeight: 20, marginTop: 10}}>
            {c.writeup}
          </Text>
          <Text numberOfLines={1} style={{color: t.accent, fontSize: 13, marginTop: 2}}>
            {open ? 'Show less' : 'Show all'}
          </Text>
        </Pressable>
      )}
      {!c.dq && (
        <>
          <ScoreSlider value={score} disabled={locked} onChange={onScore} label={`Score for entry ${c.alias}`} />
          {locked ? (
            !!note && (
              <Text style={{color: t.muted, fontSize: 13, marginTop: 6}}>{note}</Text>
            )
          ) : (
            <TextInput
              accessibilityLabel={`Note for entry ${c.alias}`}
              value={note}
              onChangeText={onNote}
              placeholder="Note (optional): what worked, what to change"
              placeholderTextColor={t.faint}
              multiline
              maxLength={2000}
              style={{color: t.text, fontSize: 14, backgroundColor: t.surfaceHigh, borderRadius: 8, padding: 8, marginTop: 8, minHeight: 40}}
            />
          )}
        </>
      )}
    </View>
  );
}

function LinkButton({icon: Icon, label, onPress}: {icon: typeof ExternalLink; label: string; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="link"
      accessibilityLabel={label}
      onPress={onPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        maxWidth: '100%',
        paddingHorizontal: 12,
        paddingVertical: 7,
        borderRadius: 16,
        backgroundColor: pressed ? t.surfaceHigh : t.accentSoft,
      })}>
      <Icon color={t.accent} size={16} />
      <Text numberOfLines={1} style={{flexShrink: 1, color: t.accent, fontWeight: '600', fontSize: 14, marginLeft: 6}}>
        {label}
      </Text>
    </Pressable>
  );
}

/**
 * A 0–10 slider in steps of 0.5 (React Native has none built in). Drag or tap the track;
 * − and + step by 0.5; screen readers adjust it too. `commit` is true on release and on a step.
 */
export function ScoreSlider({
  value,
  disabled,
  onChange,
  label,
}: {
  value: number | undefined;
  disabled?: boolean;
  onChange: (v: number, commit: boolean) => void;
  label: string;
}) {
  const t = useTheme();
  const width = useRef(1);
  const latest = useRef(onChange);
  latest.current = onChange;
  const at = (x: number) => snapScore((x / Math.max(1, width.current)) * 10);
  const pan = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => !disabled,
        onMoveShouldSetPanResponder: () => !disabled,
        onPanResponderTerminationRequest: () => false,
        onPanResponderGrant: e => latest.current(at(e.nativeEvent.locationX), false),
        onPanResponderMove: e => latest.current(at(e.nativeEvent.locationX), false),
        onPanResponderRelease: e => latest.current(at(e.nativeEvent.locationX), true),
      }),
    [disabled],
  );
  const step = (d: number) => !disabled && onChange(snapScore((value ?? 5) + d), true);
  const pct = value === undefined ? 0 : value * 10;
  return (
    <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 12, opacity: disabled ? 0.6 : 1}}>
      <Pressable accessibilityRole="button" accessibilityLabel={`${label}: down 0.5`} disabled={disabled} hitSlop={6} onPress={() => step(-0.5)} style={{padding: 6}}>
        <Minus color={t.text} size={18} />
      </Pressable>
      <View
        accessible
        accessibilityRole="adjustable"
        accessibilityLabel={label}
        accessibilityValue={{min: 0, max: 10, now: value, text: value === undefined ? 'not scored' : fmtScore(value)}}
        accessibilityActions={[{name: 'increment'}, {name: 'decrement'}]}
        onAccessibilityAction={e => step(e.nativeEvent.actionName === 'increment' ? 0.5 : -0.5)}
        onLayout={e => (width.current = e.nativeEvent.layout.width)}
        style={{flex: 1, height: 36, justifyContent: 'center'}}
        {...pan.panHandlers}>
        <View pointerEvents="none" style={{height: 6, borderRadius: 3, backgroundColor: t.surfaceHigh}}>
          <View style={{width: `${pct}%`, height: 6, borderRadius: 3, backgroundColor: t.accent}} />
        </View>
        {value !== undefined && (
          <View
            pointerEvents="none"
            style={{position: 'absolute', left: `${pct}%`, marginLeft: -11, width: 22, height: 22, borderRadius: 11, backgroundColor: t.accent}}
          />
        )}
      </View>
      <Pressable accessibilityRole="button" accessibilityLabel={`${label}: up 0.5`} disabled={disabled} hitSlop={6} onPress={() => step(0.5)} style={{padding: 6}}>
        <Plus color={t.text} size={18} />
      </Pressable>
    </View>
  );
}
