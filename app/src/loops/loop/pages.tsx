import React, {useEffect, useState} from 'react';
import {ActivityIndicator, Alert, Pressable, ScrollView, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../../safeArea';
import {
  CircleAlert,
  CircleCheck,
  HardDrive,
  Hourglass,
  MailX,
  Package,
  X,
} from 'lucide-react-native';

import {ago, hoursLabel, until} from '../../api/loops';
import {
  EVENTS_ONLY,
  INTERVALS,
  LoopDetail,
  loopsApi,
  modelLabel,
  modelNote,
  REVIEW_OPTIONS,
  reviewEveryLabel,
} from '../../api/loops';
import {Header, Loading} from '../../components/ui';
import {useNav} from '../../nav';
import {useTheme} from '../../theme';
import {openLoopChat} from '../openChat';
import {Button, Chips, Field, Heading, Note, Select, Toggle} from './form';
import {LoopStore, modelOptions, useLoopState, useModels} from './store';

/**
 * Each of a loop's settings on its own page (Gus's loop_setting_pages.dart, 2026-11-20,
 * The user: "make it a menu page and give each setting its own dedicated page"). The menu is
 * LoopSettingsScreen; these are what its rows open. All read and save through one
 * LoopStore. Choices apply as they are made; long texts have a Save.
 */

/** A setting's page: its name as the title, the loop's as the subtitle, and its body. */
export function SettingPage({
  store,
  title,
  children,
  scroll = true,
  extra,
}: {
  store: LoopStore;
  title: string;
  children: (loop: LoopDetail) => React.ReactNode;
  scroll?: boolean;
  /** Sheets the page opens, drawn outside the scrolling body. */
  extra?: React.ReactNode;
}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const {loop, saving} = useLoopState(store);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={title} subtitle={saving ? 'Saving…' : loop?.name} />
      {!loop ? (
        <Loading />
      ) : scroll ? (
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 96}}>
          {children(loop)}
        </ScrollView>
      ) : (
        children(loop)
      )}
      {extra}
    </View>
  );
}

/** A text kept locally while typed, so a reload never lands over something half-written. */
function useDraft(value: string): [string, (v: string) => void, boolean, () => void] {
  const [text, setText] = useState(value);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    if (!dirty) setText(value);
  }, [value, dirty]);
  return [
    text,
    v => {
      setText(v);
      setDirty(true);
    },
    dirty,
    () => setDirty(false),
  ];
}

// ---------------------------------------------------------------- schedule

export const scheduleSummary = (l: LoopDetail) =>
  l.enabled ? hoursLabel(l.hours) : `Off · ${hoursLabel(l.hours).toLowerCase()}`;

/** What "Run this loop" (at the foot of the settings menu) says under its switch. */
export const runDetail = (l: LoopDetail) =>
  // Enabling SCHEDULES, it does not start: Run now is what means now.
  !l.enabled
    ? 'Off. Run now still works.'
    : l.hours === EVENTS_ONLY
    ? l.listening
      ? 'Listening. A run starts when something lands in the inbox.'
      : 'On events only. Nothing in the inbox starts it now; see Triggers.'
    : l.hours <= 0
    ? 'Constant. A new run starts as soon as the last ends.'
    : [hoursLabel(l.hours), l.next_run ? `next run ${until(l.next_run)}` : ''].filter(Boolean).join(' · ');

/** How often it runs. Whether it runs at all is "Run this loop", on the menu (2026-11-21). */
export function SchedulePage({store}: {store: LoopStore}) {
  const {saving} = useLoopState(store);
  return (
    <SettingPage store={store} title="Schedule">
      {l => {
        const base = [...(l.project_id ? [EVENTS_ONLY] : []), ...INTERVALS];
        const choices = (base.includes(l.hours) ? base : [...base, l.hours]).sort((a, b) => a - b);
        return (
          <>
            <Heading text="How often" />
            <Chips
              options={choices.map(h => ({value: h, label: hoursLabel(h)}))}
              value={l.hours}
              disabled={saving}
              onChange={h => store.save({hours: h})}
            />
            <Note text={l.running ? `Run ${l.runs_done} is going now.` : `The next run is run ${l.runs_done + 1}.`} />
            {!l.enabled && <Note text="This loop is off. Turn it on with Run this loop, at the foot of its settings." />}
          </>
        );
      }}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- model

export function ModelPage({store}: {store: LoopStore}) {
  const models = useModels();
  const {saving} = useLoopState(store);
  return (
    <SettingPage store={store} title="Model">
      {l => (
        <>
          <Select
            title="Model"
            value={l.model}
            disabled={saving}
            options={modelOptions(models, l.model)}
            onChange={m => store.save({model: m})}
          />
          <Note text={modelNote(l.model, modelLabel(models ?? [], l.model))} />
        </>
      )}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- session

const CTX_OPTIONS = [0, 40, 50, 60, 70, 80, 90];
const EVERY_OPTIONS = [0, 12, 24, 48, 96];

export const sessionSummary = (l: LoopDetail) =>
  l.session === 'persistent' ? `One long-running session · session ${l.session_no || 1}` : 'A fresh session each run';

export function SessionPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const {loop, saving} = useLoopState(store);
  const def = loop?.default_refresh_prompt ?? '';
  const [prompt, setPrompt, dirtyPrompt, clean] = useDraft(loop ? loop.refresh_prompt || def : '');
  const [ctx, setCtx] = useState<number | null>(null);
  const [every, setEvery] = useState<number | null>(null);

  const saveRefresh = async (l: LoopDetail) => {
    const body: Record<string, unknown> = {};
    // '' means "use the default", so only a prompt that differs from it is sent.
    const p = prompt === def ? '' : prompt;
    if (p !== l.refresh_prompt) body.refresh_prompt = p;
    if (ctx !== null && ctx !== l.refresh_ctx_pct) body.refresh_ctx_pct = ctx;
    if (every !== null && every !== l.refresh_every) body.refresh_every = every;
    if (Object.keys(body).length && !(await store.save(body))) return;
    clean();
    setCtx(null);
    setEvery(null);
  };

  const confirm = (title: string, text: string, ok: string, f: () => void) =>
    Alert.alert(title, text, [
      {text: 'Cancel', style: 'cancel'},
      {text: ok, onPress: f},
    ]);

  return (
    <SettingPage store={store} title="Session">
      {l => {
        const persistent = l.session === 'persistent';
        const ctxNow = ctx ?? l.refresh_ctx_pct;
        const everyNow = every ?? l.refresh_every;
        const dirty = dirtyPrompt || (ctx !== null && ctx !== l.refresh_ctx_pct) || (every !== null && every !== l.refresh_every);
        return (
          <>
            <Toggle
              title="Persistent session"
              detail={
                persistent
                  ? 'One long-running session you can chat with between check-ins.'
                  : 'Every run is a new chat. On keeps one session you can talk to.'
              }
              value={persistent}
              disabled={saving}
              onChange={v => store.save({session: v ? 'persistent' : 'fresh'})}
            />
            {persistent && (
              <>
                <Note
                  text={
                    l.session_chat_id
                      ? `Session ${l.session_no || 1}, ${l.session_ticks} check-ins so far.`
                      : 'The session starts with the next check-in.'
                  }
                />
                <Heading text="Refresh" />
                <Note text="A refresh runs a wrap-up turn (a retro and a hand-off), then starts a new session with the same settings." />
                <View style={{height: 10}} />
                <Field label="Refresh prompt" value={prompt} onChangeText={setPrompt} multiline />
                <Pressable onPress={() => setPrompt(def)} style={{alignSelf: 'flex-end', padding: 8}}>
                  <Text style={{color: t.accent, fontWeight: '600'}}>Reset to default</Text>
                </Pressable>
                <Select
                  label="Refresh when context reaches"
                  title="Refresh when context reaches"
                  value={ctxNow}
                  options={[...new Set([...CTX_OPTIONS, l.refresh_ctx_pct])].sort((a, b) => a - b).map(p => ({value: p, label: p === 0 ? 'Off' : `${p}%`}))}
                  onChange={setCtx}
                />
                <View style={{height: 12}} />
                <Select
                  label="Refresh every"
                  title="Refresh every"
                  value={everyNow}
                  options={[...new Set([...EVERY_OPTIONS, l.refresh_every])].sort((a, b) => a - b).map(n => ({value: n, label: n === 0 ? 'Off' : `${n} check-ins`}))}
                  onChange={setEvery}
                />
                <View style={{marginTop: 16}}>
                  <Button label="Save" disabled={!dirty || saving} onPress={() => saveRefresh(l)} />
                </View>
                {!!l.session_chat_id && (
                  <>
                    <Heading text="Now" />
                    <Button
                      kind="outline"
                      label="Refresh session now"
                      disabled={saving || l.running || l.refreshing}
                      onPress={() =>
                        confirm(
                          'Refresh session?',
                          'A wrap-up turn runs first, then a new session starts right away with the same settings and that hand-off. The current session stays as history.',
                          'Refresh',
                          () => store.apply(() => loopsApi.refreshSession(l.id)),
                        )
                      }
                    />
                    <View style={{height: 8}} />
                    <Button
                      kind="text"
                      danger
                      label="Reset session (no wrap-up)"
                      disabled={saving || l.running}
                      onPress={() =>
                        confirm(
                          'Start a fresh session?',
                          'The current session chat is left as history. The next check-in starts a brand new one.',
                          'Start fresh',
                          () => store.apply(() => loopsApi.resetSession(l.id)),
                        )
                      }
                    />
                  </>
                )}
                {!!l.last_handoff && (
                  <>
                    <Heading text="Last hand-off" />
                    <Text selectable style={{color: t.muted, fontSize: 14, lineHeight: 20}}>
                      {l.last_handoff}
                    </Text>
                  </>
                )}
              </>
            )}
          </>
        );
      }}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- notifications

export const notifySummary = (l: LoopDetail) => {
  const n = l.notify_emails?.length ?? 0;
  const parts = [l.notify_after ? 'Phone' : '', l.email_after ? 'Email to you' : '', n ? `${n} other${n === 1 ? '' : 's'}` : ''];
  return parts.filter(Boolean).join(' · ') || 'Off';
};

const EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

/**
 * EVERYTHING SENT WHEN A RUN ENDS, on one page (2026-11-24: "merge the email page on
 * settings into the notifications page"). A phone notification (2026-11-21) with its own
 * guidelines; an email to the user (`email_after`, sent by Loopland itself since 2026-11-24)
 * and to anyone he adds (2026-11-24), written apart at email length, with "how to write
 * the email". Toggles and addresses save at once; the two texts have a Save each.
 */
export function NotificationsPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const {loop, saving} = useLoopState(store);
  const [style, setStyle, dirty, clean] = useDraft(loop?.notify_style ?? '');
  const [mailStyle, setMailStyle, mailDirty, mailClean] = useDraft(loop?.email_style ?? '');
  const [adding, setAdding] = useState('');
  const [bad, setBad] = useState(false);
  return (
    <SettingPage store={store} title="Notifications">
      {l => {
        const emails = l.notify_emails ?? [];
        const add = async () => {
          const e = adding.trim().toLowerCase();
          if (!EMAIL.test(e)) return setBad(true);
          setBad(false);
          if (emails.includes(e) || (await store.save({notify_emails: [...emails, e]}))) setAdding('');
        };
        return (
          <>
            <Heading text="On this phone" />
            <Toggle
              title="Notify me when a run ends"
              detail="A notification on this phone after every normal run and review run, saying what happened."
              value={!!l.notify_after}
              disabled={saving}
              onChange={v => store.save({notify_after: v})}
            />
            {!!l.notify_after && (
              <>
                <Field
                  accessibilityLabel="Notification guidelines"
                  value={style}
                  onChangeText={setStyle}
                  multiline
                  placeholder="Guidelines (optional): lead with what changed. Mention new jobs by company. No emoji."
                />
                <View style={{marginTop: 8, alignItems: 'flex-end'}}>
                  <Button
                    label="Save"
                    kind="outline"
                    disabled={!dirty || saving}
                    onPress={async () => {
                      if (await store.save({notify_style: style.trim()})) clean();
                    }}
                  />
                </View>
              </>
            )}

            <Heading text="By email" />
            <Toggle
              title="Email me after each run"
              detail="Party emails you a write-up of every run when it ends. Runs do not send report emails themselves; an email that is the loop's job, like a digest, still goes."
              value={!!l.email_after}
              disabled={saving}
              onChange={v => store.save({email_after: v})}
            />
            <Text style={{color: t.muted, fontSize: 13, marginTop: 8, marginBottom: 2}}>Also email</Text>
            {emails.map(e => (
              <View key={e} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 8}}>
                <Text numberOfLines={1} ellipsizeMode="middle" style={{flex: 1, color: t.text, fontSize: 15}}>
                  {e}
                </Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Remove ${e}`}
                  disabled={saving}
                  hitSlop={10}
                  onPress={() => store.save({notify_emails: emails.filter(x => x !== e)})}
                  style={{paddingLeft: 12}}>
                  <X color={t.faint} size={18} />
                </Pressable>
              </View>
            ))}
            <View style={{flexDirection: 'row', alignItems: 'center', gap: 8}}>
              <View style={{flex: 1}}>
                <Field
                  accessibilityLabel="Email address to notify"
                  value={adding}
                  onChangeText={v => {
                    setAdding(v);
                    setBad(false);
                  }}
                  onSubmitEditing={add}
                  placeholder="name@example.com"
                  keyboardType="email-address"
                  autoCapitalize="none"
                  autoCorrect={false}
                  returnKeyType="done"
                />
              </View>
              <Button label="Add" kind="outline" disabled={!adding.trim() || saving} onPress={add} />
            </View>
            <Note
              error={bad}
              text={bad ? "That doesn't look like an email address." : 'They get the same email after every run, and their replies go to the loop.'}
            />
            <Heading text="How to write the email (optional)" />
            <Field
              accessibilityLabel="How to write the email"
              value={mailStyle}
              onChangeText={setMailStyle}
              multiline
              placeholder="Short subject with the date. One line per item with its link. No bold, no emoji."
            />
            <Note text="For the after-run email, and for any email this loop's runs send as their work (like a digest). Blank leaves the format to the writer." />
            <View style={{marginTop: 8, alignItems: 'flex-end'}}>
              <Button
                label="Save"
                disabled={!mailDirty || saving}
                onPress={async () => {
                  if (await store.save({email_style: mailStyle.trim()})) mailClean();
                }}
              />
            </View>
          </>
        );
      }}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- where it runs

export const placeSummary = (l: LoopDetail) => l.workdir;

export function PlacePage({store}: {store: LoopStore}) {
  const {loop, saving} = useLoopState(store);
  const [dir, setDir, dirty, clean] = useDraft(loop?.workdir_override ?? '');
  return (
    <SettingPage store={store} title="Where it runs">
      {l => (
        <>
          <Note text={`Runs in ${l.workdir || 'its default folder'}.`} />
          <Heading text="Directory" />
          <Field
            accessibilityLabel="Directory"
            value={dir}
            onChangeText={setDir}
            autoCapitalize="none"
            autoCorrect={false}
            placeholder={l.project_id ? 'The project folder' : 'The machine’s home folder'}
          />
          <Note
            text={
              l.project_id
                ? 'Blank runs in the project’s folder. A worktree beside the checkout lets two loops run at once.'
                : 'Blank runs in the machine’s home folder.'
            }
          />
          <View style={{marginTop: 16, alignItems: 'flex-end'}}>
            <Button
              label="Save"
              disabled={!dirty || saving}
              onPress={async () => {
                if (await store.save({workdir: dir.trim()})) clean();
              }}
            />
          </View>
        </>
      )}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- instructions

export function InstructionsPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const {loop, saving} = useLoopState(store);
  const [text, setText, dirty, clean] = useDraft(loop?.prompt ?? '');
  return (
    <SettingPage store={store} title="Instructions">
      {l => (
        <>
          <Note
            // What else is in the prompt, so this box is not mistaken for all of it.
            text={[
              "What this loop is for and how it works. It is the loop's LOOP.md, and goes first in every run.",
              l.has_global ? 'The standing instruction follows.' : '',
              l.shared_prompts?.length ? `Then ${l.shared_prompts.join(', ')}.` : '',
              'The folder, the checkout and the inbox go underneath.',
            ]
              .filter(Boolean)
              .join(' ')}
          />
          <View style={{height: 12}} />
          <Field
            accessibilityLabel="Instructions"
            value={text}
            onChangeText={setText}
            multiline
            placeholder={l.default_prompt}
            style={{minHeight: 240}}
          />
          <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 12}}>
            <Text style={{flex: 1, color: t.faint, fontSize: 12}} numberOfLines={2}>
              {text.trim() ? '' : 'Empty uses the default shown above.'}
            </Text>
            <Button
              label="Save"
              disabled={!dirty || saving}
              onPress={async () => {
                if (await store.save({prompt: text})) clean();
              }}
            />
          </View>
        </>
      )}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- review runs

export const reviewSummary = (l: LoopDetail) => (l.review_every <= 0 ? 'Off' : `After every ${l.review_every} runs`);

function reviewStatus(l: LoopDetail): string {
  if (l.review_running) return 'Review running now';
  if (l.review_after_next) return 'Review after the next run';
  if (l.runs_until_review != null) return `Next review after ${l.runs_until_review} more runs`;
  return 'Off';
}

/** THE REVIEW RUN: an extra run after a normal one, never instead of it, that improves the loop. */
export function ReviewPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const {loop, saving} = useLoopState(store);
  const [text, setText, dirty, clean] = useDraft(loop?.review_prompt ?? '');
  return (
    <SettingPage store={store} title="Review runs">
      {l => {
        const options = [...new Set([...(l.review_options ?? REVIEW_OPTIONS), l.review_every])].sort((a, b) => a - b);
        return (
          <>
            <Text style={{color: t.text, fontSize: 16, fontWeight: '600'}}>{reviewStatus(l)}</Text>
            <Note text="An extra run after a normal one that improves this loop: its LOOP.md, notes and scripts. It never replaces a run." />
            <Heading text="Review after every N runs" />
            <Chips
              options={options.map(n => ({value: n, label: reviewEveryLabel(n)}))}
              value={l.review_every}
              disabled={saving}
              onChange={n => store.save({review_every: n})}
            />
            <View style={{marginTop: 8}}>
              {l.review_pending ? (
                <Button kind="outline" label="Cancel the extra review" disabled={saving} onPress={() => store.save({review_now: false})} />
              ) : (
                <Button
                  kind="outline"
                  label="Review after the next run"
                  disabled={saving || l.review_after_next}
                  onPress={() => store.save({review_now: true})}
                />
              )}
            </View>
            <Heading text="What the review is told" />
            <Field
              accessibilityLabel="What the review is told"
              value={text}
              onChangeText={setText}
              multiline
              placeholder={l.default_review_prompt}
              style={{minHeight: 160}}
            />
            <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 12}}>
              <Text style={{flex: 1, color: t.faint, fontSize: 12}} numberOfLines={2}>
                {text.trim() ? '' : 'Empty uses the default shown in the box.'}
              </Text>
              <Button
                label="Save"
                disabled={!dirty || saving}
                onPress={async () => {
                  if (await store.save({review_prompt: text})) clean();
                }}
              />
            </View>
          </>
        );
      }}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- health and runs

export const healthSummary = (l: LoopDetail) =>
  !l.last_status ? 'No runs yet' : `Last: ${l.last_status}${l.last_run ? `, ${ago(l.last_run)} ago` : ''}`;

export function needsAttention(l: LoopDetail): boolean {
  const h = l.health ?? {};
  return (l.last_status ?? '').startsWith('failed') || !!h.backoff_until || (!!h.near_cap && !!h.peak_bytes && !!h.mem_cap_bytes);
}

const gb = (b: number) => `${(b / 2 ** 30).toFixed(1)} GB`;

export function HealthPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const nav = useNav();
  return (
    <SettingPage store={store} title="Health and runs">
      {l => {
        const h = l.health ?? {};
        const rows: {icon: typeof CircleCheck; text: string; color?: string}[] = [];
        if ((h.fail_streak ?? 0) > 0) {
          rows.push({icon: CircleAlert, text: h.fail_streak! > 1 ? `Last ${h.fail_streak} runs failed` : 'Last run failed', color: t.error});
        } else {
          rows.push({icon: CircleCheck, text: 'Last run did not fail'});
        }
        if (h.backoff_until) rows.push({icon: Hourglass, text: `Backing off, next ${until(h.backoff_until)}`, color: t.warn});
        // Plain: for a watch loop, nothing to ship is the job done right.
        if ((h.empty_streak ?? 0) >= 2) rows.push({icon: Package, text: `Shipped nothing in ${h.empty_streak} runs`});
        if (h.no_mail_rules) rows.push({icon: MailX, text: 'No mail rules: only a note can wake this loop', color: t.warn});
        if (h.peak_bytes && h.mem_cap_bytes) {
          rows.push({icon: HardDrive, text: `Memory peak ${gb(h.peak_bytes)} of ${gb(h.mem_cap_bytes)}`, color: h.near_cap ? t.warn : undefined});
        } else if (h.peak_bytes) {
          rows.push({icon: HardDrive, text: `Memory peak ${gb(h.peak_bytes)}`});
        }
        const runs = l.runs ?? [];
        return (
          <>
            <Heading text="Health" first />
            {rows.map(r => (
              <View key={r.text} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 4}}>
                <r.icon color={r.color ?? t.muted} size={16} />
                <Text style={{flex: 1, marginLeft: 8, color: r.color ?? t.text, fontSize: 15}}>{r.text}</Text>
              </View>
            ))}
            <Heading text="Runs" />
            {runs.length === 0 && <Text style={{color: t.muted}}>No runs yet.</Text>}
            <View style={{marginHorizontal: -16}}>
              {runs.map(r => {
                const title = r.run_no != null ? `Run ${r.run_no} · ${ago(r.started_at)} ago` : r.title;
                return (
                  <Pressable
                    key={r.chat_id}
                    accessibilityRole="button"
                    onPress={() => openLoopChat(nav, r.chat_id, r.title)}
                    style={({pressed}) => ({
                      flexDirection: 'row',
                      paddingHorizontal: 16,
                      paddingVertical: 10,
                      backgroundColor: pressed ? t.surfaceHigh : 'transparent',
                    })}>
                    <View style={{width: 22, paddingTop: 2}}>
                      {r.busy ? (
                        <ActivityIndicator size="small" color={t.accent} />
                      ) : r.error ? (
                        <CircleAlert color={t.error} size={18} />
                      ) : (
                        <CircleCheck color={t.muted} size={18} />
                      )}
                    </View>
                    <View style={{flex: 1, marginLeft: 10}}>
                      <Text numberOfLines={1} style={{color: t.text, fontSize: 15}}>
                        {title}
                      </Text>
                      {!!r.summary && (
                        <Text numberOfLines={3} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
                          {r.summary.replace(/[*`#]/g, '')}
                        </Text>
                      )}
                    </View>
                  </Pressable>
                );
              })}
            </View>
          </>
        );
      }}
    </SettingPage>
  );
}
