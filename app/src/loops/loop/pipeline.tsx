import React, {useEffect, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {Bell, ClipboardCheck, Clock, Cpu, FileCode, FileText, LucideIcon, Zap} from 'lucide-react-native';

import {hoursLabel, until} from '../../api/loops';
import {EVENTS_ONLY, firstLine, Loaders, LoopDetail, loopsApi, modelLabel, REVIEW_OPTIONS, reviewEveryLabel} from '../../api/loops';
import {useNav} from '../../nav';
import {Theme, useTheme} from '../../theme';
import {Chips, Heading, Note} from './form';
import {InstructionsPage, ModelPage, NotificationsPage, notifySummary, ReviewPage, SchedulePage, SettingPage} from './pages';
import {SetupScriptsPage} from './setup';
import {LoopStore, useLoopState, useModels} from './store';
import {TriggersPage, triggersSummary} from './triggers';

/**
 * THE PIPELINE (2026-12-03: "an easy way to visualize the loop pipeline, including
 * the preload step, the basic turn prompt, and the review round with an easy way to
 * visualize the intervals"). One page that draws what a run is, in order: what starts it,
 * the setup scripts, the prompt, the turn, what is sent after, and the review run that
 * follows every N. Under it, the runs to come as a strip of dots, review runs marked, so
 * the review interval is seen rather than worked out. Each stage opens its own setting.
 */
export function PipelinePage({store}: {store: LoopStore}) {
  return <SettingPage store={store} title="Pipeline">{() => <PipelineView store={store} />}</SettingPage>;
}

/**
 * The pipeline itself, for a page of its own (the phone) or the loop page's right-hand
 * sidebar on a wide window (the Mac; 2026-12-03: "put that pipeline view into a
 * right-hand sidebar rather than burying it in the settings").
 */
export function PipelineView({store}: {store: LoopStore}) {
  const t = useTheme();
  const nav = useNav();
  const models = useModels();
  const {loop: l, saving} = useLoopState(store);
  const [loaders, setLoaders] = useState<Loaders | null>(null);

  useEffect(() => {
    loopsApi.loaders(store.id).then(setLoaders, () => setLoaders(null));
  }, [store.id]);

  const open = (key: string, page: (s: LoopStore) => React.ReactElement) => () => nav.push(`loop-${key}`, () => page(store));

  if (!l) return null;
  const reviewOn = l.review_every > 0 || l.review_pending;
  const options = [...new Set([...(l.review_options ?? REVIEW_OPTIONS), l.review_every])].sort((a, b) => a - b);
  return (
    <>
      <Heading text="One run, in order" first />
      <Stage
        n={1}
        icon={l.hours === EVENTS_ONLY ? Zap : Clock}
        title="Starts"
        lines={startLines(l)}
        onPress={l.hours === EVENTS_ONLY ? open('triggers', s => <TriggersPage store={s} />) : open('schedule', s => <SchedulePage store={s} />)}
      />
      <Stage
        n={2}
        icon={FileCode}
        title="Setup scripts"
        lines={setupLines(loaders)}
        onPress={open('setup', s => <SetupScriptsPage store={s} />)}
      />
      <Stage
        n={3}
        icon={FileText}
        title="The prompt"
        lines={promptLines(l)}
        onPress={open('instructions', s => <InstructionsPage store={s} />)}
      />
      <Stage
        n={4}
        icon={Cpu}
        title="The turn"
        lines={turnLines(l, modelLabel(models ?? [], l.model))}
        onPress={open('model', s => <ModelPage store={s} />)}
      />
      <Stage
        n={5}
        icon={Bell}
        title="After the run"
        lines={[notifySummary(l) === 'Off' ? 'Nothing is sent' : notifySummary(l)]}
        onPress={open('notify', s => <NotificationsPage store={s} />)}
      />
      <Stage
        icon={ClipboardCheck}
        tone={reviewOn ? t.review : undefined}
        title="Review run"
        lines={reviewLines(l)}
        last
        onPress={open('review', s => <ReviewPage store={s} />)}
      />

      <Heading text="Runs and reviews" />
      <Cadence loop={l} />
      <Heading text="Review after every N runs" />
      <Chips
        options={options.map(n => ({value: n, label: reviewEveryLabel(n)}))}
        value={l.review_every}
        disabled={saving}
        onChange={n => store.save({review_every: n})}
      />
    </>
  );
}

// ---------------------------------------------------------------- the stages, in words

function startLines(l: LoopDetail): string[] {
  const off = l.enabled ? [] : ['Off: only Run now starts it'];
  if (l.hours === EVENTS_ONLY) return [...off, `On events only · ${triggersSummary(l).toLowerCase()}`];
  if (l.hours <= 0) return [...off, 'Constant: the next run starts as one ends'];
  return [...off, [hoursLabel(l.hours), l.enabled && l.next_run ? `next ${until(l.next_run)}` : ''].filter(Boolean).join(' · ')];
}

function setupLines(loaders: Loaders | null): string[] {
  if (!loaders) return ['…'];
  const names = loaders.scripts.map(s => s.name);
  if (!names.length) return ['None: the run fetches what it needs itself'];
  return [names.join(' → '), 'No model; their output goes into the prompt'];
}

function promptLines(l: LoopDetail): string[] {
  const own = firstLine(l.prompt.trim() ? l.prompt : l.default_prompt);
  const extras = [
    l.shared_prompts?.length ? `${l.shared_prompts.length} attached prompt${l.shared_prompts.length === 1 ? '' : 's'}` : '',
    l.has_global ? 'the standing instructions' : '',
  ].filter(Boolean);
  return [`“${own}”`, `Plus ${[...extras, 'the folder, inbox and last run'].join(', ')}`];
}

function turnLines(l: LoopDetail, model: string): string[] {
  if (l.session !== 'persistent') return [`${model} · a fresh session`];
  const refresh = [
    l.refresh_ctx_pct > 0 ? `at ${l.refresh_ctx_pct}% context` : '',
    l.refresh_every > 0 ? `every ${l.refresh_every} check-ins` : '',
  ].filter(Boolean);
  return [
    `${model} · a check-in in session ${l.session_no || 1}`,
    refresh.length ? `New session ${refresh.join(' or ')}` : 'The session is never refreshed on its own',
  ];
}

function reviewLines(l: LoopDetail): string[] {
  if (l.review_running) return ['Running now'];
  if (l.review_every <= 0 && !l.review_pending) return ['Off'];
  const when = l.review_every > 0 ? `After every ${l.review_every} runs` : 'Once, after the next run';
  return [when, `“${firstLine(l.review_prompt.trim() ? l.review_prompt : l.default_review_prompt)}”`];
}

/** One stage: a numbered node on the line, its title and what it is set to. */
function Stage({
  n,
  icon: Icon,
  title,
  lines,
  onPress,
  tone,
  last,
}: {
  n?: number;
  icon: LucideIcon;
  title: string;
  lines: string[];
  onPress: () => void;
  tone?: string;
  last?: boolean;
}) {
  const t = useTheme();
  const color = tone ?? t.accent;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={title}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', backgroundColor: pressed ? t.surfaceHigh : 'transparent', borderRadius: 8})}>
      <View style={{width: 40, alignItems: 'center'}}>
        <View
          style={{
            width: 32,
            height: 32,
            borderRadius: 16,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: tone ? t.surfaceHigh : t.accentSoft,
            borderWidth: last ? 1 : 0,
            borderStyle: 'dashed',
            borderColor: color,
          }}>
          <Icon color={color} size={16} strokeWidth={2.2} />
        </View>
        {!last && <View style={{flex: 1, width: 2, minHeight: 12, backgroundColor: t.line}} />}
      </View>
      <View style={{flex: 1, marginLeft: 10, paddingTop: 5, paddingBottom: 16}}>
        <Text numberOfLines={1} style={{color: t.text, fontSize: 15, fontWeight: '600'}}>
          {n ? `${n}. ` : last ? 'Every N runs: ' : ''}
          {title}
        </Text>
        {lines.map((line, i) => (
          <Text key={i} numberOfLines={2} style={{color: i ? t.faint : t.muted, fontSize: 13, marginTop: 2}}>
            {line}
          </Text>
        ))}
      </View>
    </Pressable>
  );
}

// ---------------------------------------------------------------- the cadence strip

export type Slot = {kind: 'run' | 'review'; no: number; at: number | null};

/**
 * The runs to come, in order, with a review slot after every review_every-th: what the
 * server's runs_until_review says (0 = one is owed now, 1 = after the next run). Reviews
 * take no clock slot of their own; they start as the run before them ends.
 */
export function upcoming(l: LoopDetail, runs = cadenceLength(l)): Slot[] {
  const slots: Slot[] = [];
  let left = l.runs_until_review;
  const timed = l.hours > 0 && l.enabled && !!l.next_run;
  if (left === 0) {
    slots.push({kind: 'review', no: l.runs_done, at: null});
    left = l.review_every > 0 ? l.review_every : null;
  }
  for (let k = 1; k <= runs; k++) {
    const no = l.runs_done + k;
    slots.push({kind: 'run', no, at: timed ? l.next_run! + (k - 1) * l.hours * 3600 : null});
    if (left != null && k === left) {
      slots.push({kind: 'review', no, at: null});
      left = l.review_every > 0 ? left + l.review_every : null;
    }
  }
  return slots;
}

/** Two review cycles, so the rhythm shows; at least 6 runs, at most 24. */
const cadenceLength = (l: LoopDetail) => Math.max(6, Math.min(24, (l.runs_until_review ?? 0) + Math.max(l.review_every, 0) * 2 || 8));

function Cadence({loop: l}: {loop: LoopDetail}) {
  const t = useTheme();
  const slots = upcoming(l);
  const nextReview = slots.find(s => s.kind === 'review');
  const reviewedRun = nextReview && slots.find(s => s.kind === 'run' && s.no === nextReview.no);
  const past = [...(l.runs ?? [])].sort((a, b) => a.started_at - b.started_at).slice(-3);
  return (
    <View>
      <View style={{flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center'}}>
        {past.map(r => (
          <Dot key={r.chat_id} label={r.run_no != null ? String(r.run_no) : '·'} color={r.error ? t.error : t.faint} t={t} hollow />
        ))}
        {!!past.length && <View accessibilityLabel="now" style={{width: 2, height: 22, backgroundColor: t.text, marginRight: 6, marginBottom: 6}} />}
        {slots.map((s, i) => (
          <Dot key={i} label={s.kind === 'review' ? 'R' : String(s.no)} color={s.kind === 'review' ? t.review : t.accent} t={t} />
        ))}
        <Text style={{color: t.faint, fontSize: 13, marginBottom: 6}}>…</Text>
      </View>
      <Note text={cadenceText(l, nextReview, reviewedRun)} />
      <Note text={spacingText(l)} />
    </View>
  );
}

function Dot({label, color, t, hollow}: {label: string; color: string; t: Theme; hollow?: boolean}) {
  return (
    <View
      style={{
        minWidth: 24,
        height: 24,
        paddingHorizontal: 4,
        borderRadius: 12,
        marginRight: 6,
        marginBottom: 6,
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: hollow ? 'transparent' : color,
        borderWidth: hollow ? 1.5 : 0,
        borderColor: color,
      }}>
      <Text allowFontScaling={false} style={{color: hollow ? color : t.onAccent, fontSize: 10, fontWeight: '700'}}>
        {label}
      </Text>
    </View>
  );
}

function cadenceText(l: LoopDetail, review?: Slot, run?: Slot): string {
  if (!review) return 'No review runs: turn one on below.';
  if (l.review_running) return 'A review is running now.';
  if (l.runs_until_review === 0) return 'A review is owed: it runs next.';
  const when = run?.at ? ` (${until(run.at)})` : '';
  return `Next review after run ${review.no}${when}${l.review_every > 0 ? `, then every ${l.review_every} runs` : ''}.`;
}

function spacingText(l: LoopDetail): string {
  if (!l.enabled) return 'The loop is off, so no run is scheduled.';
  if (l.hours === EVENTS_ONLY) return 'Runs start on events, so there is no clock between them.';
  if (l.hours <= 0) return 'Runs go back to back.';
  return `${hoursLabel(l.hours)} between runs; a review starts as the run before it ends.`;
}
