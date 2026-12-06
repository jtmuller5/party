import React, {useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, Alert, Pressable, Share, Text, View} from 'react-native';
import {AtSign, Link2, Mail, Plus, Search, Type, X} from 'lucide-react-native';

import {errorText, hoursLabel} from '../../api/loops';
import {partyData} from '../../store';
import {Check, Hook, loopsApi, LoopDetail, MailAccount, MailRule} from '../../api/loops';
import {Sheet} from '../../components/Sheet';
import {useTheme} from '../../theme';
import {Button, Chips, Field, Heading, Note, Select, Toggle} from './form';
import {SettingPage} from './pages';
import {ChecksSection} from './checks';
import {LoopStore, useLoopState} from './store';

/**
 * WHAT STARTS AN "ON EVENTS ONLY" LOOP (2026-11-21: "We need a better way in the
 * app to specify what events trigger a loop that runs on events"; he picked mail rules
 * and a webhook). Both file an item into the loop's project inbox, and the listening
 * loop (server/core/listen.py) is started by it. On a schedule they still file the item;
 * it simply waits for the next run.
 */
export const triggersSummary = (l: LoopDetail) =>
  l.hours !== -1 ? 'Its schedule' : startsOnInbox(l) ? 'New inbox items' : 'Only when you run it';

/** Whether something new for this loop starts it: On events only, and the switch on. */
export const startsOnInbox = (l: LoopDetail) => l.hours === -1 && l.wake_on_inbox !== false;

const KINDS: {value: MailRule['kind']; label: string; icon: typeof Mail; hint: string}[] = [
  {value: 'sender', label: 'From', icon: AtSign, hint: 'alerts@sentry.io, or just sentry.io'},
  {value: 'subject', label: 'Subject', icon: Type, hint: 'Words in the subject, e.g. "deploy failed"'},
  {value: 'text', label: 'Anywhere', icon: Search, hint: 'Words anywhere in the email'},
];

const ruleLabel = (r: MailRule) =>
  `${KINDS.find(k => k.value === r.kind)?.label ?? r.kind} contains “${r.pattern}”`;

export function TriggersPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const {loop, saving} = useLoopState(store);
  const [accounts, setAccounts] = useState<MailAccount[] | null>(null);
  const [rules, setRules] = useState<MailRule[] | null>(null);
  const [hook, setHook] = useState<Hook | null>(null);
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState<MailRule['kind']>('sender');
  const [pattern, setPattern] = useState('');
  const [account, setAccount] = useState<string>('__all__');
  const [busy, setBusy] = useState(false);
  const [checks, setChecks] = useState<Check[] | null>(null);
  const [projectName, setProjectName] = useState('');

  const projectId = loop?.project_id ?? null;
  const loopId = loop?.id;

  const load = useCallback(async () => {
    if (!loopId) return;
    try {
      const [a, r, h] = await Promise.all([loopsApi.mailAccounts(), loopsApi.mailRules(), loopsApi.hook(loopId)]);
      setProjectName(partyData().projects.find(p => p.id === projectId)?.name ?? '');
      setAccounts(a);
      setRules(r.filter(x => x.project_id === projectId));
      setHook(h);
    } catch (e) {
      Alert.alert('Triggers', errorText(e));
    }
  }, [loopId, projectId]);

  useEffect(() => {
    load();
  }, [load]);

  const run = async (f: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await f();
      await load();
    } catch (e) {
      Alert.alert('Triggers', errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const addRule = () =>
    run(async () => {
      if (!projectId || !pattern.trim()) return;
      await loopsApi.addMailRule({
        kind,
        pattern: pattern.trim(),
        project_id: projectId,
        account_id: account === '__all__' ? null : account,
      });
      setAdding(false);
      setPattern('');
    });

  const confirm = (title: string, message: string, go: () => void) =>
    Alert.alert(title, message, [
      {text: 'Cancel', style: 'cancel'},
      {text: title, style: 'destructive', onPress: go},
    ]);

  const watching = (accounts ?? []).filter(a => a.enabled);

  const row = (key: string, icon: React.ReactNode, text: string, onRemove: () => void) => (
    <View key={key} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 10}}>
      {icon}
      <Text style={{flex: 1, marginLeft: 12, color: t.text, fontSize: 15}} numberOfLines={2}>
        {text}
      </Text>
      <Pressable accessibilityLabel={`Remove ${text}`} hitSlop={10} onPress={onRemove} disabled={busy}>
        <X color={t.faint} size={18} />
      </Pressable>
    </View>
  );

  return (
    <SettingPage
      store={store}
      title="Triggers"
      extra={
        <Sheet open={adding} onClose={() => setAdding(false)} title="Start it on an email">
          <View style={{paddingHorizontal: 16}}>
            <Chips options={KINDS.map(k => ({value: k.value, label: k.label}))} value={kind} onChange={setKind} />
            <View style={{marginTop: 12}}>
              <Field
                accessibilityLabel="Match"
                value={pattern}
                onChangeText={setPattern}
                autoCapitalize="none"
                autoCorrect={false}
                autoFocus
                placeholder={KINDS.find(k => k.value === kind)?.hint}
              />
            </View>
            {(accounts ?? []).length > 1 && (
              <View style={{marginTop: 12}}>
                <Select
                  label="Mailbox"
                  title="Mailbox"
                  value={account}
                  options={[
                    {value: '__all__', label: 'Any mailbox'},
                    ...(accounts ?? []).map(a => ({value: a.id, label: a.address || a.name})),
                  ]}
                  onChange={setAccount}
                />
              </View>
            )}
            <Note text="Not case sensitive. Mail already in the mailbox that matches is filed too." />
            <View style={{marginTop: 12}}>
              <Button label="Add rule" busy={busy} disabled={!pattern.trim()} onPress={addRule} />
            </View>
          </View>
        </Sheet>
      }>
      {l => (
        <>
          {/* WHAT STARTS THIS LOOP, by name (2026-11-24: "this seems very non
              specific"): its checks, its mail rules by pattern, its webhook, notes. */}
          <Heading text="What starts this loop" />
          {(() => {
            const lines: string[] = [];
            if (l.hours !== -1) lines.push(`Its schedule: ${hoursLabel(l.hours).toLowerCase()}. Everything below waits for that run.`);
            for (const c of checks ?? []) lines.push(`Check “${c.name}” (${c.schedule}) when it fires or breaks`);
            const mine = (rules ?? []).filter(r => r.enabled);
            if (!l.inbox) lines.push(`Email: ${projectName || "this project"}'s mail goes to another loop`);
            else if (mine.length) for (const r of mine) lines.push(`Email where ${ruleLabel(r).toLowerCase()}`);
            else if (rules) lines.push('Email: nothing, there are no mail rules for this project');
            if (hook?.url) lines.push('A POST to its webhook');
            lines.push('A note you add with the inbox button on its page');
            return lines.map((x, i) => (
              <Text key={i} style={{color: t.text, fontSize: 14, lineHeight: 21}}>
                {'•  '}
                {x}
              </Text>
            ));
          })()}
          {l.hours !== -1 ? (
            <>
              <Note text="This loop runs on a schedule. What these triggers file waits for its next run. Set it to On events only to have them start it." />
              <View style={{marginTop: 8, alignItems: 'flex-start'}}>
                <Button label="Run on events only" kind="outline" disabled={saving} onPress={() => store.save({hours: -1})} />
              </View>
            </>
          ) : (
            <>
              <Heading text="Inbox" />
              {/* THE "NEW INBOX ITEMS" TRIGGER (2026-11-21: "each loop that runs on
                  events should have the option to trigger on new inbox items"). Notes
                  added for this loop and its webhook start it, reader or not; mail rules
                  only when it also reads the project's mail (below). Off, they wait for a
                  run you start; every run still sees them. */}
              <Toggle
                title="Start on new inbox items"
                detail="Off, what arrives waits until you run it." 
                value={startsOnInbox(l)}
                disabled={saving}
                onChange={async v => {
                  if (await store.save({wake_on_inbox: v})) load();
                }}
              />
            </>
          )}

          <ChecksSection loopId={l.id} loopName={l.name} onLoaded={setChecks} />

          <Heading text={projectName ? `Mail rules for ${projectName}` : 'Mail rules'} />
          {/* Mail goes to the project, read by one loop (inbox.loop_id is for notes and
              hooks). Say so where it matters: on the rules. */}
          {!l.inbox && (
            <>
              <Note text="Another loop reads this project's mail, so these rules file to it, not to this loop. Notes and the webhook still reach this loop." />
              <View style={{marginTop: 8, marginBottom: 8, alignItems: 'flex-start'}}>
                <Button
                  label="Read the project's mail here"
                  kind="outline"
                  disabled={saving}
                  onPress={async () => {
                    if (await store.save({inbox: true})) load();
                  }}
                />
              </View>
            </>
          )}
          {accounts === null || rules === null ? (
            <ActivityIndicator color={t.accent} />
          ) : (
            <>
              {rules.length === 0 && (
                <Text style={{color: t.text, fontSize: 14, marginBottom: 4}}>
                  None yet. A rule sends email from a sender, or with words in the subject, to this project.
                </Text>
              )}
              {rules.map(r =>
                row(r.id, <Mail color={t.accent} size={18} />, ruleLabel(r) + (r.enabled ? '' : ' (off)'), () =>
                  confirm('Remove', ruleLabel(r), () => run(() => loopsApi.deleteMailRule(r.id))),
                ),
              )}
              <Text style={{color: t.muted, fontSize: 12, marginTop: 2}}>
                {watching.length
                  ? `Rules read ${watching.map(a => a.address || a.name).join(' and ')}.`
                  : 'No mailbox is being watched, so mail rules have nothing to read yet.'}
              </Text>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Add a mail rule"
                onPress={() => setAdding(true)}
                style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 10}}>
                <Plus color={t.accent} size={18} />
                <Text numberOfLines={1} style={{flex: 1, marginLeft: 12, color: t.accent, fontSize: 15, fontWeight: '600'}}>Add a mail rule</Text>
              </Pressable>
            </>
          )}

          <Heading text="Webhook" />
          {hook === null ? (
            <ActivityIndicator color={t.accent} />
          ) : hook.url ? (
            <>
              <View style={{flexDirection: 'row', alignItems: 'center', padding: 12, borderRadius: 10, backgroundColor: t.surfaceHigh}}>
                <Link2 color={t.accent} size={18} />
                <Text selectable style={{flex: 1, marginLeft: 10, color: t.text, fontFamily: 'monospace', fontSize: 12}}>
                  {hook.url}
                </Text>
              </View>
              <Note
                text={`POST anything to it from your tailnet. JSON's subject or title becomes the item's subject; an id makes a retry one item. Example:\ncurl -d '{"title":"Deploy failed","body":"web-1 exited"}' ${hook.url}`}
              />
              <View style={{flexDirection: 'row', flexWrap: 'wrap', marginTop: 8}}>
                <Button label="Share" kind="text" onPress={() => Share.share({message: hook.url!})} />
                <Button
                  label="New address"
                  kind="text"
                  disabled={busy}
                  onPress={() => confirm('New address', 'The current address stops working.', () => run(() => loopsApi.makeHook(l.id)))}
                />
                <Button
                  label="Remove"
                  kind="text"
                  danger
                  disabled={busy}
                  onPress={() => confirm('Remove', 'The webhook stops working.', () => run(() => loopsApi.removeHook(l.id)))}
                />
              </View>
            </>
          ) : (
            <>
              <Note text="An address your scripts and apps can POST to. Each POST starts this loop with what was sent." />
              <View style={{marginTop: 8, alignItems: 'flex-start'}}>
                <Button label="Make a webhook" busy={busy} onPress={() => run(() => loopsApi.makeHook(l.id))} />
              </View>
            </>
          )}
        </>
      )}
    </SettingPage>
  );
}
