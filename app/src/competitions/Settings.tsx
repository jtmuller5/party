import React, {useEffect, useState} from 'react';
import {Alert, Pressable, ScrollView, Switch, Text, TextInput, View} from 'react-native';
import {ChevronDown} from 'lucide-react-native';

import {errorText} from '../api/client';
import {Competition, CompetitionOptions, ModelChoice, choiceId, competitionsApi} from '../api/competitions';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, HeaderAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ModelRows, leanByDefault} from './Roster';
import {confirmDisqualify} from './actions';

type RosterEntry = {label: string; kind?: string; model?: string; lean?: boolean; context?: number; max_output?: number; benched?: boolean};

const num = (v: string) => (v.trim() === '' ? undefined : Number(v));

/**
 * A COMPETITION'S SETTINGS (2026-12-06: change the minutes per round after creation): the
 * minutes, the target, the rounds and best ball, each from the next round.
 */
type BoardMode = 'categories' | 'feed' | 'broadcast';

/** How competitors read the findings board (skills/compete/feed.py). The runner reads it when it starts. */
const BOARD_MODES: {key: BoardMode; label: string; about: string}[] = [
  {key: 'categories', label: 'Categories', about: 'Universal posts for all; each build picks one approach category. Applies when the runner next starts.'},
  {key: 'feed', label: 'For you', about: 'A classifier routes posts by relevance to each competitor; urgent ones go to its inbox. Applies when the runner next starts.'},
  {key: 'broadcast', label: 'Everything', about: 'Every moderated post in every prompt. Applies when the runner next starts.'},
];

export function CompetitionSettingsSheet({
  open,
  onClose,
  competition: c,
  projectId,
  slug,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  competition: Competition | null;
  projectId: string;
  slug: string;
  onSaved: (fresh?: Competition) => void;
}) {
  const t = useTheme();
  const spec = (c?.spec ?? {}) as {
    timeout_min?: number;
    best_ball?: boolean;
    rolling?: boolean;
    board_mode?: BoardMode;
    selfchecks_per_build?: number;
    max_seasons?: number;
    season?: number;
  };
  // A bracket's rounds are its levels: it has SEASONS instead (skills/compete/bracket.py).
  const bracket = c?.format === 'bracket';
  const [minutes, setMinutes] = useState('60');
  const [target, setTarget] = useState('9.0');
  const [rounds, setRounds] = useState('3');
  const [bestBall, setBestBall] = useState(false);
  const [rolling, setRolling] = useState(false);
  const [boardMode, setBoardMode] = useState<BoardMode>('categories');
  const [selfchecks, setSelfchecks] = useState('0');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open || !c) return;
    setMinutes(String(spec.timeout_min ?? 60));
    setTarget((c.target ?? 9).toFixed(1));
    setRounds(String(bracket ? spec.max_seasons ?? 1 : c.max_rounds ?? 3));
    setBestBall(!!spec.best_ball);
    setRolling(!!spec.rolling);
    setBoardMode(spec.board_mode ?? 'categories');
    setSelfchecks(String(spec.selfchecks_per_build ?? 0));
    // Only when it opens: a poll must not overwrite what is being typed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const save = async () => {
    setBusy(true);
    try {
      const got = await competitionsApi.settings(projectId, slug, {
        timeout_min: num(minutes),
        target: num(target),
        ...(bracket ? {max_seasons: num(rounds)} : {max_rounds: num(rounds)}),
        best_ball: bestBall,
        ...(rolling !== !!spec.rolling ? {rolling} : {}),
        board_mode: boardMode,
        selfchecks_per_build: num(selfchecks) ?? 0,
      });
      onSaved(got.competition);
      onClose();
    } catch (e) {
      Alert.alert('Party', errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const field = {color: t.text, backgroundColor: t.surfaceHigh, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 8, fontSize: 15} as const;
  return (
    <Sheet open={open} onClose={onClose} title="Settings" action={<HeaderAction label={busy ? 'Saving…' : 'Save'} disabled={busy} onPress={save} />}>
      <View style={{paddingHorizontal: 16, paddingBottom: 12}}>
        <Text style={{color: t.muted, fontSize: 13, marginBottom: 10}}>{`Changes apply from round ${(c?.round ?? 0) + 1}.`}</Text>
        <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 10}}>
          {[
            {k: 'Minutes a round', v: minutes, set: setMinutes, hint: '10 to 240'},
            {k: 'Target score', v: target, set: setTarget, hint: '1 to 10'},
            bracket
              ? {k: 'Seasons', v: rounds, set: setRounds, hint: `${Math.max(1, spec.season ?? 1)} or more`}
              : {k: 'Rounds', v: rounds, set: setRounds, hint: `${Math.max(1, c?.round ?? 0)} or more`},
            {k: 'Self-checks a build', v: selfchecks, set: setSelfchecks, hint: '0: unlimited'},
          ].map(f => (
            <View key={f.k} style={{flexGrow: 1, flexBasis: 96}}>
              <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginBottom: 4}}>
                {f.k}
              </Text>
              <TextInput accessibilityLabel={f.k} value={f.v} onChangeText={f.set} keyboardType="decimal-pad" style={field} />
              <Text numberOfLines={1} style={{color: t.faint, fontSize: 11, marginTop: 2}}>
                {f.hint}
              </Text>
            </View>
          ))}
        </View>
        <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 14}}>
          <View style={{flex: 1}}>
            <Text style={{color: t.text, fontSize: 15}}>Best ball</Text>
            <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>
              Everyone starts each round from the leader's code (their own is kept as a tag). Raises the floor, cuts diversity.
            </Text>
          </View>
          <Switch accessibilityLabel="Best ball: everyone starts each round from the leader" value={bestBall} onValueChange={setBestBall} />
        </View>
        <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 14}}>
          <View style={{flex: 1}}>
            <Text style={{color: t.text, fontSize: 15}}>Rolling rounds</Text>
            <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>
              {c && (c.status === 'running' || c.status === 'judging' || c.status === 'awaiting_judge')
                ? 'Each competitor builds and is judged at its own pace. Stop the competition to switch it.'
                : 'Each competitor builds and is judged at its own pace. Takes effect when the competition starts.'}
            </Text>
          </View>
          <Switch
            accessibilityLabel="Rolling rounds: each competitor at its own pace"
            value={rolling}
            disabled={!!c && (c.status === 'running' || c.status === 'judging' || c.status === 'awaiting_judge')}
            onValueChange={setRolling}
          />
        </View>
        <Text style={{color: t.text, fontSize: 15, marginTop: 14}}>Findings board</Text>
        <Text style={{color: t.faint, fontSize: 12, marginTop: 2, marginBottom: 8}}>{BOARD_MODES.find(m => m.key === boardMode)?.about}</Text>
        <View style={{flexDirection: 'row', gap: 8}}>
          {BOARD_MODES.map(m => (
            <Pressable
              key={m.key}
              accessibilityRole="button"
              accessibilityState={{selected: boardMode === m.key}}
              onPress={() => setBoardMode(m.key)}
              style={{flex: 1, paddingVertical: 8, borderRadius: 10, alignItems: 'center',
                      backgroundColor: boardMode === m.key ? t.accent : t.surfaceHigh}}>
              <Text numberOfLines={1} style={{color: boardMode === m.key ? t.onAccent : t.text, fontSize: 14, fontWeight: '600'}}>
                {m.label}
              </Text>
            </Pressable>
          ))}
        </View>
      </View>
    </Sheet>
  );
}

/**
 * ONE COMPETITOR'S SETTINGS (2026-12-06: "swap models mid competition"): its model, lean mode
 * and limits, and whether it plays. From the next round: a new model keeps the label, branch
 * and history and carries on from the branch as it stands.
 */
export function CompetitorSettingsScreen({projectId, slug, label, onSaved}: {projectId: string; slug: string; label: string; onSaved?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [c, setC] = useState<Competition | null>(null);
  const [opts, setOpts] = useState<CompetitionOptions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<ModelChoice | null>(null);
  const [lean, setLean] = useState(false);
  const [context, setContext] = useState('');
  const [maxOut, setMaxOut] = useState('');
  const [benched, setBenched] = useState(false);
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [got, o] = await Promise.all([competitionsApi.get(projectId, slug), competitionsApi.options(projectId)]);
        setC(got);
        setOpts(o);
        const roster = ((got.spec as {roster?: RosterEntry[]}).roster ?? []) as RosterEntry[];
        const me = roster.find(r => r.label === label);
        if (me) {
          const choice =
            o.competitors.find(m => m.kind === me.kind && m.model === me.model) ??
            ({kind: (me.kind as 'claude' | 'gateway') ?? 'claude', model: me.model ?? '', label: me.model ?? ''} as ModelChoice);
          setPick(choice);
          setLean(!!me.lean);
          setContext(me.context ? String(me.context) : choice.context ? String(choice.context) : '');
          setMaxOut(me.max_output ? String(me.max_output) : '');
          setBenched(!!me.benched);
        }
      } catch (e) {
        setError(errorText(e));
      }
    })();
  }, [projectId, slug, label]);

  const save = async () => {
    if (!pick) return;
    setBusy(true);
    try {
      await competitionsApi.configure(projectId, slug, label, {
        model: choiceId(pick),
        lean: pick.kind === 'gateway' ? lean : undefined,
        context: pick.kind === 'gateway' ? num(context) : undefined,
        max_output: pick.kind === 'gateway' ? num(maxOut) : undefined,
        benched,
      });
      onSaved?.();
      nav.pop();
    } catch (e) {
      Alert.alert('Party', errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const field = {color: t.text, backgroundColor: t.surfaceHigh, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 8, fontSize: 15} as const;
  const gateway = pick?.kind === 'gateway';
  const out = c?.live?.find(x => x.label === label)?.disqualified;
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={`${label} settings`}
        subtitle={out ? 'Disqualified for good' : c ? `Changes apply from ${c.join?.from ?? `round ${c.round + 1}`}` : undefined}
        actions={<HeaderAction label={busy ? 'Saving…' : 'Save'} disabled={busy || !pick || !!out} onPress={save} />}
      />
      {!c || !opts ? (
        error ? <ErrorNote text={error} /> : <Loading />
      ) : (
        <ScrollView contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 48}}>
          <Text style={{color: t.text, fontSize: 14, fontWeight: '700', marginBottom: 6}}>Model</Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Model: ${pick?.label ?? 'none'}`}
            onPress={() => setPicking(true)}
            style={[field, {flexDirection: 'row', alignItems: 'center'}]}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15}}>
              {pick?.label ?? 'Pick a model'}
            </Text>
            <ChevronDown color={t.muted} size={18} />
          </Pressable>
          <Text style={{color: t.faint, fontSize: 12, marginTop: 4}}>
            A new model keeps the label, the branch and the history, and carries on from the branch as it stands.
          </Text>

          {gateway && (
            <>
              <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 16}}>
                <View style={{flex: 1}}>
                  <Text style={{color: t.text, fontSize: 15}}>Lean mode</Text>
                  <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>For small context windows: a shorter prompt and careful reading.</Text>
                </View>
                <Switch accessibilityLabel="Lean mode (for small context windows)" value={lean} onValueChange={setLean} />
              </View>
              <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginTop: 14}}>
                {[
                  {k: 'Context window', v: context, set: setContext},
                  {k: 'Max output', v: maxOut, set: setMaxOut},
                ].map(f => (
                  <View key={f.k} style={{flexGrow: 1, flexBasis: 130}}>
                    <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginBottom: 4}}>
                      {f.k}
                    </Text>
                    <TextInput accessibilityLabel={f.k} value={f.v} onChangeText={v => f.set(v.replace(/[^0-9]/g, ''))} keyboardType="number-pad" placeholder="gateway default" placeholderTextColor={t.faint} style={field} />
                  </View>
                ))}
              </View>
            </>
          )}

          <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 18}}>
            <View style={{flex: 1}}>
              <Text style={{color: t.text, fontSize: 15}}>Sit out</Text>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>It skips the rounds from the next one; its history stays on the board.</Text>
            </View>
            <Switch accessibilityLabel="Sit out" value={benched} onValueChange={setBenched} />
          </View>

          {c.format === 'bracket' && (
            <View style={{marginTop: 32}}>
              {!out && (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Disqualify ${label}`}
                  onPress={() =>
                    confirmDisqualify(projectId, slug, label, () => {
                      onSaved?.();
                      nav.pop();
                    })
                  }
                  style={({pressed}) => ({alignItems: 'center', paddingVertical: 10, borderRadius: 16, borderWidth: 1, borderColor: t.error, opacity: pressed ? 0.7 : 1})}>
                  <Text numberOfLines={1} style={{color: t.error, fontSize: 15, fontWeight: '700'}}>
                    Disqualify
                  </Text>
                </Pressable>
              )}
              <Text style={{color: t.faint, fontSize: 12, marginTop: 6}}>
                {out ? `Disqualified: ${out}` : "Out for good: its opponent wins their match, and it won't play any later season."}
              </Text>
            </View>
          )}
        </ScrollView>
      )}
      <Sheet open={picking} onClose={() => setPicking(false)} title={`${label}'s model`}>
        <ModelRows
          options={opts?.competitors ?? []}
          selected={pick}
          onPick={m => {
            setPick(m);
            if (m.kind === 'gateway') {
              setLean(leanByDefault(m));
              setContext(m.context ? String(m.context) : '');
              setMaxOut('');
            }
            setPicking(false);
          }}
        />
      </Sheet>
    </View>
  );
}
