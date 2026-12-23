import React, {useEffect, useRef, useState} from 'react';
import {ActivityIndicator, Linking, Pressable, Text, View} from 'react-native';
import Clipboard from '@react-native-clipboard/clipboard';
import {ChevronDown, ChevronRight, Clock, Copy, Eye, EyeOff, HelpCircle, KeyRound, X} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Agent, Card, Question, Request, SecretBody} from '../api/types';
import {SessionLine} from '../components/SessionLine';
import {Sheet, SheetRow} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Md} from '../components/ui';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {AskForm} from './AskForm';
import {withTick} from '../haptics';

/**
 * WHAT A PROJECT'S AGENTS ASK OF YOU, on its page: open requests as forms answered in
 * place, the answered ones folded under one line, secrets to reveal, and the live
 * sessions in the folder for context. [onChanged] reloads the page after an answer.
 */

export async function act(run: () => Promise<unknown>, onChanged: () => void, doing = 'Not saved'): Promise<boolean> {
  try {
    await run();
    onChanged();
    return true;
  } catch (e) {
    toast(`${doing}: ${errorText(e)}`);
    return false;
  }
}

/** The frame a request and a secret share: icon, title and dismiss. */
export function CardFrame({
  icon: Icon,
  title,
  subtitle,
  onDismiss,
  onDefer,
  children,
}: {
  icon: typeof HelpCircle;
  title: string;
  subtitle?: string;
  onDismiss: () => void;
  /** With it, a clock beside the dismiss. */
  onDefer?: () => void;
  children: React.ReactNode;
}) {
  const t = useTheme();
  return (
    <View
      style={{
        marginBottom: 10,
        paddingHorizontal: 12,
        paddingTop: 8,
        paddingBottom: 12,
        borderRadius: 12,
        borderWidth: 1,
        borderColor: t.warn,
        backgroundColor: t.surface,
      }}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Icon size={18} color={t.warn} />
        <View style={{flex: 1, marginLeft: 8}}>
          <Text numberOfLines={2} style={{color: t.text, fontSize: 15, fontWeight: '700'}}>
            {title}
          </Text>
          {!!subtitle && (
            <Text numberOfLines={1} style={{color: t.muted, fontSize: 12}}>
              {subtitle}
            </Text>
          )}
        </View>
        {onDefer && (
          <Pressable accessibilityRole="button" accessibilityLabel={`Defer ${title}`} hitSlop={4} onPress={onDefer} style={{padding: 6, marginRight: 6}}>
            <Clock size={18} color={t.muted} />
          </Pressable>
        )}
        <Pressable accessibilityRole="button" accessibilityLabel={`Dismiss ${title}`} hitSlop={8} onPress={onDismiss} style={{padding: 6}}>
          <X size={18} color={t.muted} />
        </Pressable>
      </View>
      {children}
    </View>
  );
}

const dayText = (d: Date) => d.toLocaleDateString(undefined, {weekday: 'short', month: 'short', day: 'numeric'});
const isoDay = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** The days a request can be put off to. Next week is its Monday and next month its 1st, as
 *  the connector takes them (connector/party_connector.py, spoken_day). */
export function deferDays(now = new Date()): {label: string; day: Date}[] {
  const on = (days: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + days);
  return [
    {label: 'Tomorrow', day: on(1)},
    {label: 'Next week', day: on(((8 - now.getDay()) % 7) || 7)},
    {label: 'Next month', day: new Date(now.getFullYear(), now.getMonth() + 1, 1)},
  ];
}

/** One open request, answerable here. */
export function RequestCard({request: r, onChanged}: {request: Request; onChanged: () => void}) {
  const [deferring, setDeferring] = useState(false);
  return (
    <CardFrame
      icon={HelpCircle}
      title={r.title}
      subtitle={ago(r.created_at) ? `Asked ${ago(r.created_at) === 'now' ? 'just now' : `${ago(r.created_at)} ago`}` : undefined}
      onDismiss={() => act(() => api.dismissRequest(r.project_id, r.id), onChanged)}
      onDefer={() => setDeferring(true)}>
      <AskForm
        intro={r.intro}
        questions={r.questions}
        submit={reply => act(() => api.answerRequest(r.project_id, r.id, reply.answers, reply.note), onChanged)}
      />
      <Sheet open={deferring} onClose={() => setDeferring(false)} title="Defer until">
        {deferDays().map(({label, day}) => (
          <SheetRow
            key={label}
            icon={Clock}
            label={label}
            detail={dayText(day)}
            onPress={() => {
              setDeferring(false);
              act(() => api.deferRequest(r.project_id, r.id, isoDay(day)), onChanged, 'Not deferred');
            }}
          />
        ))}
      </Sheet>
    </CardFrame>
  );
}

/** An answer as a person reads it. */
function answerText(q: Question, v: unknown): string {
  if (v == null || v === '') return '—';
  if (Array.isArray(v)) return v.join(', ');
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  return String(v);
}

/** The requests put off to a later day, folded under one line, each with a way back. */
export function DeferredList({requests, onChanged}: {requests: Request[]; onChanged: () => void}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  if (!requests.length) return null;
  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={open ? 'Hide deferred requests' : 'Show deferred requests'}
        onPress={() => setOpen(o => !o)}
        style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 8, paddingHorizontal: 4}}>
        {open ? <ChevronDown size={18} color={t.muted} /> : <ChevronRight size={18} color={t.muted} />}
        <Text numberOfLines={1} style={{flex: 1, marginLeft: 6, color: t.muted, fontSize: 14}}>
          {`Deferred (${requests.length})`}
        </Text>
      </Pressable>
      {open &&
        requests.map(r => (
          <View key={r.id} style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 8, paddingBottom: 12}}>
            <View style={{flex: 1}}>
              <Text numberOfLines={2} style={{color: t.text, fontSize: 14, fontWeight: '600'}}>
                {r.title}
              </Text>
              <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginTop: 2}}>
                {`Until ${dayText(new Date((r.deferred_until ?? 0) * 1000))}`}
              </Text>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`Bring back ${r.title}`}
              hitSlop={8}
              onPress={() => act(() => api.undeferRequest(r.project_id, r.id), onChanged)}
              style={{paddingVertical: 6, paddingLeft: 10}}>
              <Text numberOfLines={1} style={{color: t.accent, fontSize: 14, fontWeight: '600'}}>Bring back</Text>
            </Pressable>
          </View>
        ))}
    </View>
  );
}

/** The answered and dismissed requests of the last week, folded under one line. */
export function AnsweredList({requests}: {requests: Request[]}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  if (!requests.length) return null;
  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={open ? 'Hide answered requests' : 'Show answered requests'}
        onPress={() => setOpen(o => !o)}
        style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 8, paddingHorizontal: 4}}>
        {open ? <ChevronDown size={18} color={t.muted} /> : <ChevronRight size={18} color={t.muted} />}
        <Text numberOfLines={1} style={{flex: 1, marginLeft: 6, color: t.muted, fontSize: 14}}>
          {`Answered (${requests.length})`}
        </Text>
      </Pressable>
      {open &&
        requests.map(r => (
          <View key={r.id} style={{paddingHorizontal: 8, paddingBottom: 12}}>
            <View style={{flexDirection: 'row', alignItems: 'center'}}>
              <Text numberOfLines={2} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '600'}}>
                {r.title}
              </Text>
              <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginLeft: 6}}>
                {r.status === 'dismissed' ? 'dismissed' : ago(r.answered_at ?? r.updated_at ?? r.created_at)}
              </Text>
            </View>
            {r.status === 'answered' &&
              r.questions.map(q => (
                <Text key={q.id} style={{color: t.muted, fontSize: 13, marginTop: 3}}>
                  {`${q.label} → `}
                  <Text style={{color: t.text}}>{answerText(q, r.answers?.[q.id])}</Text>
                </Text>
              ))}
            {!!r.note && <Text style={{color: t.muted, fontSize: 13, marginTop: 3, fontStyle: 'italic'}}>{`Note: ${r.note}`}</Text>}
          </View>
        ))}
    </View>
  );
}

const SHOW_FOR_MS = 30000;
const CLIPBOARD_FOR_MS = 60000;

/**
 * A secret for you: a new key, a password. The card carries only the field names. A value
 * is fetched on Reveal or Copy, kept in memory only while it shows (30 s), and Copy
 * clears the clipboard again after a minute if it still holds the value.
 */
export function SecretCard({card, onChanged}: {card: Card; onChanged: () => void}) {
  const t = useTheme();
  const body = card.body as SecretBody;
  const fields = body.names ?? body.fields ?? Object.keys(body.values ?? {});
  const [values, setValues] = useState<Record<string, string>>({});
  const [shown, setShown] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const hide = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (hide.current) clearTimeout(hide.current);
    },
    [],
  );

  const fetchValues = async (): Promise<Record<string, string> | null> => {
    if (Object.keys(values).length) return values;
    try {
      const r = await api.secret(card.id);
      setError(null);
      return r.values ?? {};
    } catch (e) {
      setError(errorText(e));
      return null;
    }
  };

  const hideAll = () => {
    if (hide.current) clearTimeout(hide.current);
    setShown(new Set());
    setValues({});
  };

  const reveal = async (name: string) => {
    const v = await fetchValues();
    if (!v) return;
    setValues(v);
    setShown(new Set([...shown, name]));
    if (hide.current) clearTimeout(hide.current);
    hide.current = setTimeout(hideAll, SHOW_FOR_MS);
  };

  const copy = async (name: string) => {
    const v = await fetchValues();
    const value = v?.[name];
    if (value == null) return;
    Clipboard.setString(value);
    if (!shown.size) setValues({});
    setTimeout(async () => {
      try {
        if ((await Clipboard.getString()) === value) Clipboard.setString('');
      } catch {}
    }, CLIPBOARD_FOR_MS);
    toast(`Copied ${name}. Cleared in a minute`);
  };

  const left = body.expires_at ? (body.expires_at - Date.now() / 1000) / 60 : null;
  return (
    <CardFrame icon={KeyRound} title={card.title} onDismiss={() => act(() => api.dismiss(card.id), onChanged)}>
      {!!body.note && <Md text={body.note} small />}
      {fields.map(f => (
        <View key={f} style={{marginTop: 6}}>
          <Text numberOfLines={1} style={{color: t.muted, fontSize: 12}}>
            {f}
          </Text>
          <View style={{flexDirection: 'row', alignItems: 'center'}}>
            <View style={{flex: 1, backgroundColor: t.surfaceHigh, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 6}}>
              <Text selectable={shown.has(f)} numberOfLines={3} style={{fontFamily: 'monospace', fontSize: 13, color: t.text}}>
                {shown.has(f) ? values[f] ?? '' : '••••••••••••••'}
              </Text>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={shown.has(f) ? `Hide ${f}` : `Reveal ${f}`}
              onPress={() => (shown.has(f) ? hideAll() : reveal(f))}
              style={{padding: 8}}>
              {shown.has(f) ? <EyeOff size={20} color={t.muted} /> : <Eye size={20} color={t.muted} />}
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel={`Copy ${f}`} onPress={() => copy(f)} style={{padding: 8}}>
              <Copy size={20} color={t.muted} />
            </Pressable>
          </View>
        </View>
      ))}
      {!!error && <Text style={{color: t.error, fontSize: 12, marginTop: 4}}>{error}</Text>}
      <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 8}}>
        <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 12}}>
          {left == null ? '' : left <= 0 ? 'Expired' : left >= 120 ? `Deleted in ${Math.floor(left / 60)} h` : `Deleted in ${Math.ceil(left)} min`}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Done"
          onPress={() => act(() => api.done(card.id), onChanged)}
          style={{backgroundColor: t.accentSoft, borderRadius: 16, paddingHorizontal: 16, paddingVertical: 7}}>
          <Text style={{color: t.accent, fontWeight: '700'}}>Done</Text>
        </Pressable>
      </View>
    </CardFrame>
  );
}

/**
 * A Claude Code session started outside Party (a terminal, Remote Control), in the
 * project's one list of sessions. A tap opens its Remote Control link; a long press
 * offers Copy session id.
 */
export function SessionRow({agent}: {agent: Agent}) {
  const t = useTheme();
  const [menu, setMenu] = useState(false);
  const branch = agent.branch && agent.branch !== 'main' && agent.branch !== 'HEAD' ? agent.branch : '';
  const sub = [agent.status_text, agent.machine, branch].filter(Boolean).join(' · ');
  return (
    <>
      <SessionLine
        label={`Session ${agent.title || agent.session_id}`}
        title={agent.title || 'Untitled session'}
        sub={sub}
        state={agent.status === 'working' || agent.status === 'needs_you' ? agent.status : 'idle'}
        at={agent.seen_at}
        opens={agent.url ? 'link' : 'none'}
        onPress={() =>
          agent.url
            ? Linking.openURL(agent.url).catch(() => toast('Could not open the link'))
            : toast('Started in a terminal with no Remote Control link: it can only be answered there.')
        }
        onLongPress={withTick(() => setMenu(true))}
      />
      <Sheet open={menu} onClose={() => setMenu(false)} title={agent.title || 'Session'}>
        <SheetRow
          icon={Copy}
          label="Copy session id"
          onPress={() => {
            setMenu(false);
            Clipboard.setString(agent.session_id);
            toast('Session id copied');
          }}
        />
      </Sheet>
    </>
  );
}
