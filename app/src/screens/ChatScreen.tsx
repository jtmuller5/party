import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {
  ActivityIndicator,
  AppState,
  KeyboardAvoidingView,
  Linking,
  Platform,
  Pressable,
  Text,
  View,
} from 'react-native';
import {
  Brain,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FileText,
  Globe,
  ListChecks,
  LucideIcon,
  Network,
  PartyPopper,
  Pencil,
  Search,
  SquareTerminal,
  TriangleAlert,
  Wrench,
} from 'lucide-react-native';

import {answerText, Attachment, ChatEffort, ChatItem, ChatMessage, ChatModel, ChatView, QuestionAnswers, QuestionCard} from 'chatkit';

import {useNav} from '../nav';

import {api, errorText, uploadSource} from '../api/client';
import type {Chat, Message, Step} from '../api/types';
import {toast} from '../components/Toast';
import {ErrorNote, Header, HeaderAction, IconAction, Loading, Md} from '../components/ui';
import {refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {useChoices} from './ModelsScreen';

/**
 * ONE CHAT, which is one Claude Code session on the server. The screen itself (the
 * messages, the composer with its + for pictures and files, its model chip and thinking
 * level, Send and Stop, the long-press menu) is the shared chat, `chatkit`; this file
 * fetches and sends. Sending queues on the server and
 * returns at once; the page polls `GET /chats/{id}?after=` every 2 s while a turn runs
 * and every 10 s otherwise.
 *
 * Opened without an id it is a NEW chat in [projectId]: the first message creates it.
 */
export default function ChatScreen({
  chatId,
  projectId,
  projectName,
  title,
  initialDraft,
  onChatChanged,
}: {
  chatId?: string;
  projectId: string;
  projectName?: string;
  title?: string;
  /** Words in the box when it opens: your message, after a fork cut before it. */
  initialDraft?: string;
  /** A rewind moved the conversation to a new chat. Given, the parent shows that chat
   * (with [draft] in its box); otherwise this screen switches to it in place. */
  onChatChanged?: (chat: Chat, draft?: string) => void;
}) {
  const nav = useNav();
  const t = useTheme();
  const [id, setId] = useState<string | undefined>(chatId);
  const [chat, setPolledChat] = useState<Chat | null>(null);
  // The chat as last polled, to tell a quiet poll from a change. Any change made here
  // forgets it, so the next poll always shows what the server has (a refused change
  // does not stay on screen).
  const chatJson = useRef('');
  const setChat: typeof setPolledChat = v => {
    chatJson.current = '';
    setPolledChat(v);
  };
  const [messages, setMessages] = useState<Message[]>([]);
  const [steps, setSteps] = useState<Step[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(!chatId);
  // A new chat's model and thinking level, until its first message creates it.
  const [newModel, setNewModel] = useState('');
  const [newEffort, setNewEffort] = useState('');
  const party = usePartyData();
  // '' follows the setting; an id the server no longer has shows as it is.
  const model = chat ? chat.model : newModel;
  const {choices, label: labelOf} = useChoices();
  const following = party.settings.chat_model ? labelOf(party.settings.chat_model) : 'Claude Code default';
  const modelName = model ? labelOf(model) : following;

  const pickModel = async (m: string) => {
    if (m === model) return;
    if (!id) {
      setNewModel(m);
      return;
    }
    try {
      setChat(await api.updateChat(id, {model: m}));
      toast(chat?.busy ? `${m ? labelOf(m) : following} from the next message` : 'Model changed');
    } catch (e) {
      toast(`Not changed: ${errorText(e)}`);
    }
  };
  const effort = chat ? chat.effort ?? '' : newEffort;
  const pickEffort = async (e: string) => {
    if (!id) {
      setNewEffort(e);
      return;
    }
    setChat(c => (c ? {...c, effort: e} : c));
    try {
      setChat(await api.updateChat(id, {effort: e}));
    } catch (err) {
      toast(`Not changed: ${errorText(err)}`);
      load(false);
    }
  };
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastId = useRef(0);

  /** [old] with [add] in it. Unchanged when [add] brings nothing new, so a quiet poll
   * re-renders nothing; newer ids are appended, without sorting everything again. */
  const merge = <T extends {id: number}>(old: T[], add: T[]) => {
    const byId = new Map(old.map(x => [x.id, x]));
    const changed = add.filter(x => {
      const was = byId.get(x.id);
      return !was || JSON.stringify(was) !== JSON.stringify(x);
    });
    if (!changed.length) return old;
    const last = old.length ? old[old.length - 1].id : -Infinity;
    if (changed.every((x, i) => !byId.has(x.id) && x.id > (i ? changed[i - 1].id : last))) return [...old, ...changed];
    for (const x of changed) byId.set(x.id, x);
    return [...byId.values()].sort((a, b) => a.id - b.id);
  };

  // Each chat this screen shows has its number: a load still on its way for a chat it
  // has left (after a rewind) changes nothing and polls no more.
  const showing = useRef(0);
  const load = useCallback(
    async (full = false) => {
      if (timer.current) clearTimeout(timer.current);
      if (!id) return;
      const mine = showing.current;
      let busy = false;
      try {
        const d = await api.chat(id, full ? undefined : lastId.current || undefined);
        if (mine !== showing.current) return;
        // The same chat as before keeps its object: nothing re-renders for a quiet poll.
        const json = JSON.stringify(d.chat);
        if (json !== chatJson.current) {
          chatJson.current = json;
          setPolledChat({...d.chat});
        }
        busy = d.chat.busy;
        if (full) {
          // Opening it marks a failed turn seen: the project's red dot goes now, not at the next poll.
          refresh();
          setMessages(d.messages);
          setSteps(d.steps);
        } else {
          setMessages(m => merge(m, d.messages));
          setSteps(s => merge(s, d.steps));
        }
        for (const m of d.messages) lastId.current = Math.max(lastId.current, m.id);
        setError(null);
        setLoaded(true);
      } catch (e) {
        if (mine !== showing.current) return;
        setError(errorText(e));
      }
      timer.current = setTimeout(() => load(false), busy ? 2000 : 10000);
    },
    [id],
  );

  useEffect(() => {
    load(true);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [load]);

  // Back in front, load again: Android holds timers while the app is in the background.
  useEffect(() => {
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') load(false);
    });
    return () => sub.remove();
  }, [load]);

  const send = async ({text, attachments}: {text: string; attachments: Attachment[]}) => {
    // A failure is thrown: the chat puts the words and the pictures back and shows why.
    // Pictures and files go up first, one by one, and the message names them.
    const sent: string[] = [];
    for (const a of attachments) sent.push((await api.upload(a)).id);
    if (!id) {
      const c = await api.createChat(projectId, text, newModel, {effort: newEffort, attachments: sent});
      setChat(c);
      setId(c.id);
    } else {
      const m = await api.send(id, text, sent);
      if (m && typeof m.id === 'number') setMessages(ms => merge(ms, [m]));
      await load(false);
    }
    setError(null);
    refresh();
  };

  /**
   * A reply's questions answered on its card: the answers go as the next message, and are
   * kept on the reply so the card shows them. Shown as answered at once; a failure undoes it.
   */
  const [answering, setAnswering] = useState<Record<number, QuestionAnswers>>({});
  const answer = async (m: Message, answers: QuestionAnswers) => {
    if (!id || !m.questions) return;
    setAnswering(a => ({...a, [m.id]: answers}));
    try {
      const sent = await api.send(id, answerText(m.questions, answers), [], {answer_to: m.id, answers});
      if (sent && typeof sent.id === 'number') setMessages(ms => merge(ms, [sent]));
      await load(false);
      refresh();
    } catch (e) {
      setAnswering(({[m.id]: _, ...rest}) => rest);
      toast(errorText(e));
    }
  };

  /**
   * Hand the chat to the Claude app: the server resumes it as a live Remote Control
   * session and answers its link, which opens the Claude app on it. Bring back ends that
   * session and copies what was said there into this chat.
   */
  const [handing, setHanding] = useState(false);
  const openInClaude = async () => {
    if (!id) return;
    if (chat?.claude_open && chat.claude_url) {
      Linking.openURL(chat.claude_url).catch(() => toast('Could not open the Claude app'));
      return;
    }
    setHanding(true);
    try {
      const r = await api.openInClaude(id);
      setChat(r.chat);
      if (r.url) Linking.openURL(r.url).catch(() => toast('Could not open the Claude app'));
      else toast('Open in the Claude app, under Code');
    } catch (e) {
      toast(errorText(e));
    } finally {
      setHanding(false);
    }
  };
  const bringBack = async () => {
    if (!id) return;
    setHanding(true);
    try {
      const r = await api.closeClaude(id);
      setChat(r.chat);
      toast(r.imported ? `Back in Party, with ${r.imported} new ${r.imported === 1 ? 'message' : 'messages'}` : 'Back in Party');
      await load(true);
    } catch (e) {
      toast(errorText(e));
    } finally {
      setHanding(false);
    }
  };

  /**
   * REWIND AND FORK (2026-12-20), from the long-press menu. The server makes a new chat
   * with the conversation up to the message, and a Claude Code session cut at the same
   * place (branch.py). A rewind carries on in that chat here, the old one archived; a
   * fork opens it over this one, so Back comes back here.
   */
  const branchable = !!id && !!chat && (chat.source ?? 'user') === 'user' && !chat.loop_id;
  const rewind = async (m: ChatMessage) => {
    const r = await api.rewind(id!, Number(m.id));
    refresh();
    toast('Rewound. The chat before it is archived.');
    if (onChatChanged) {
      onChatChanged(r.chat, r.draft ?? undefined);
      return {draft: undefined};
    }
    showing.current++;
    if (timer.current) clearTimeout(timer.current);
    lastId.current = 0;
    chatJson.current = '';
    setAnswering({});
    setError(null);
    // The old chat's messages go now, so none of them shows under the new chat's id.
    setMessages([]);
    setSteps([]);
    setChat(r.chat);
    setId(r.chat.id);
    return r.draft != null ? {draft: r.draft} : undefined;
  };
  const fork = async (m: ChatMessage) => {
    const r = await api.fork(id!, Number(m.id));
    refresh();
    nav.push(`chat-${r.chat.id}`, () => (
      <ChatScreen chatId={r.chat.id} projectId={r.chat.project_id} projectName={projectName} title={r.chat.title} initialDraft={r.draft ?? undefined} />
    ));
    // The words go in the new chat's box, not this one's.
    return {draft: undefined};
  };

  const stop = async () => {
    if (!id) return;
    try {
      setChat(await api.stop(id));
    } catch (e) {
      setError(errorText(e));
    }
    load(false);
  };

  /**
   * Messages and steps as one list, by time: the steps between two messages are one
   * group, and steps after the last message while a turn runs are the live group, which
   * the chat shows as its working line.
   */
  // The newest answer() for the question cards, so the list below need not change with it.
  const answerNow = useRef(answer);
  answerNow.current = answer;
  const busyNow = !!chat?.busy;
  const {items, rest} = useMemo(() => {
    const items: ChatItem[] = [];
    const msgs = [...messages].sort((a, b) => a.created_at - b.created_at || a.id - b.id);
    let si = 0;
    for (const m of msgs) {
      const group: Step[] = [];
      while (si < steps.length && steps[si].created_at < m.created_at) group.push(steps[si++]);
      if (group.length) items.push({kind: 'custom', key: `g-${group[0].id}`, render: () => <StepGroup steps={group} live={false} />});
      if (m.kind === 'party') {
        items.push({kind: 'custom', key: `p-${m.id}`, render: () => <PartyNote text={m.text} />});
        continue;
      }
      const got = m.attachments ?? [];
      const images = got.filter(a => a.kind === 'image').flatMap(a => uploadSource(a.id) ?? []);
      const files = got.filter(a => a.kind !== 'image' || !uploadSource(a.id)).map(a => ({name: a.name}));
      if (m.text.trim() || got.length || !m.questions)
        items.push({
          kind: 'message',
          message: {id: String(m.id), role: m.role === 'user' ? 'user' : 'assistant', text: m.text, ...(images.length ? {images} : {}), ...(files.length ? {files} : {})},
        });
      if (m.questions?.length) {
        const asked = m;
        const done = asked.answers ?? answering[asked.id];
        items.push({
          kind: 'custom',
          key: `q-${asked.id}`,
          render: () => <QuestionCard questions={asked.questions!} answered={done} onAnswer={a => answerNow.current(asked, a)} />,
        });
      }
    }
    const rest = steps.slice(si);
    if (rest.length && !busyNow) items.push({kind: 'custom', key: `g-${rest[0].id}`, render: () => <StepGroup steps={rest} live={false} />});
    return {items, rest};
  }, [messages, steps, answering, busyNow]);
  const working = useMemo(() => <StepGroup steps={rest} live />, [rest]);

  // Every model the server has: Claude Code's own, the gateway's, and any added here.
  // '' follows the setting.
  // The shared list (every app's, from the gateway) and the ones added here.
  const models: ChatModel[] = [{id: '', label: `Default (${following})`, short: following, group: 'This chat'}, ...choices];
  // An id the server no longer has shows as it is.
  if (model && !models.some(m => m.id === model)) models.push({id: model, label: modelName, group: 'This chat'});

  return (
    <KeyboardAvoidingView style={{flex: 1, backgroundColor: t.bg}} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <Header
        title={chat?.title || title || 'New chat'}
        subtitle={[projectName, chat?.claude_open ? 'open in the Claude app' : chat?.busy ? 'working' : null].filter(Boolean).join(' · ')}
        actions={
          !chat?.session_id ? null : handing ? (
            <ActivityIndicator color={t.accent} style={{marginHorizontal: 10}} />
          ) : chat.claude_open ? (
            <>
              <IconAction icon={ExternalLink} label="Go to the Claude app" onPress={openInClaude} />
              <HeaderAction label="Bring back" onPress={bringBack} />
            </>
          ) : (
            <IconAction icon={ExternalLink} label="Open in the Claude app" onPress={openInClaude} />
          )
        }
      />
      {!loaded ? (
        error ? <ErrorNote text={error} onRetry={() => load(true)} /> : <Loading />
      ) : (
        <ChatView
          items={items}
          busy={!!chat?.busy}
          working={working}
          onSend={send}
          onStop={stop}
          models={models}
          model={model}
          onModel={pickModel}
          efforts={EFFORTS}
          effort={effort}
          onEffort={pickEffort}
          onRewind={branchable ? rewind : undefined}
          onFork={branchable ? fork : undefined}
          canBranch={m => /^\d+$/.test(m.id)}
          initialDraft={initialDraft}
          notice={
            error ??
            (chat?.claude_open
              ? 'Open in the Claude app. Bring it back to keep going here.'
              : chat?.error && !chat.busy
                ? `The last turn failed: ${chat.error}`
                : null)
          }
          empty={
            <Text style={{color: t.muted, textAlign: 'center'}}>
              {`A new Claude Code session in ${projectName ?? 'this project'}. Say what to do.`}
            </Text>
          }
        />
      )}
    </KeyboardAvoidingView>
  );
}

/** How hard Claude Code thinks: its own `--effort` levels. The first leaves it to Claude Code. */
const EFFORTS: ChatEffort[] = [
  {id: '', label: 'Default', short: ''},
  {id: 'low', label: 'Low'},
  {id: 'medium', label: 'Medium'},
  {id: 'high', label: 'High'},
  {id: 'xhigh', label: 'Extra high', short: 'X-high'},
  {id: 'max', label: 'Max'},
];

const ICONS: Record<string, LucideIcon> = {
  Bash: SquareTerminal,
  Read: FileText,
  Write: Pencil,
  Edit: Pencil,
  MultiEdit: Pencil,
  NotebookEdit: Pencil,
  Grep: Search,
  Glob: Search,
  WebFetch: Globe,
  WebSearch: Globe,
  Task: Network,
  Agent: Network,
  TodoWrite: ListChecks,
};

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

function StepLine({step}: {step: Step}) {
  const t = useTheme();
  if (step.kind === 'tool' || step.kind === 'error') {
    const Icon = step.kind === 'error' ? TriangleAlert : ICONS[step.name] ?? Wrench;
    return (
      <View style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 3}}>
        <Icon color={step.kind === 'error' ? t.error : t.muted} size={15} />
        <Text numberOfLines={1} style={{flex: 1, marginLeft: 8, fontSize: 13, color: t.muted}}>
          <Text style={{color: step.kind === 'error' ? t.error : t.text, fontWeight: '600'}}>{step.name || 'Error'}</Text>
          {step.summary ? ` · ${step.summary}` : ''}
        </Text>
      </View>
    );
  }
  const thinking = step.kind === 'thinking';
  return (
    <View style={{flexDirection: 'row', paddingVertical: 3}}>
      {thinking ? <Brain color={t.faint} size={15} style={{marginTop: 2}} /> : <View style={{width: 15}} />}
      <View style={{flex: 1, marginLeft: 8}}>
        <Md text={step.summary} small muted={thinking} />
      </View>
    </View>
  );
}

/** What a party told its agent ("Engineer 1 finished …"): one line, all of it after a tap. */
function PartyNote({text}: {text: string}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={open ? 'Hide the party update' : 'Show the party update'}
      onPress={() => setOpen(o => !o)}
      style={{flexDirection: 'row', alignItems: 'flex-start', paddingVertical: 6, paddingHorizontal: 4}}>
      <PartyPopper color={t.faint} size={15} style={{marginTop: 2}} />
      <Text numberOfLines={open ? undefined : 1} style={{flex: 1, marginLeft: 8, color: t.muted, fontSize: 13, lineHeight: 18}}>
        {open ? text : text.split('\n')[0]}
      </Text>
    </Pressable>
  );
}

/**
 * A turn's steps as one block: how many, and the newest; a tap shows them all. Live, it
 * spins and the newest step changes as the turn goes.
 */
// Drawn again only when its steps change: the page polls every 2 s and hands over new
// arrays each time (2026-12-20).
const StepGroup = React.memo(StepGroupRow, (a, b) =>
  a.live === b.live && a.steps.length === b.steps.length && a.steps.every((s, i) => s === b.steps[i] || (s.id === b.steps[i].id && s.summary === b.steps[i].summary)),
);

function StepGroupRow({steps, live}: {steps: Step[]; live: boolean}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const tools = steps.filter(s => s.kind === 'tool').length;
  const label = plural(tools, 'tool call') + (steps.length > tools ? ` · ${plural(steps.length - tools, 'thought')}` : '');
  const latest = steps[steps.length - 1];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Steps: ${label}`}
      onPress={() => setOpen(o => !o)}
      style={{marginVertical: 6, padding: 10, borderRadius: 12, borderWidth: 1, borderColor: t.line, backgroundColor: t.surface}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        {live && <ActivityIndicator size="small" color={t.accent} style={{transform: [{scale: 0.75}], marginRight: 6}} />}
        <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 12}}>
          {live ? (steps.length ? `Working · ${label}` : 'Working…') : label}
        </Text>
        {open ? <ChevronDown color={t.faint} size={16} /> : <ChevronRight color={t.faint} size={16} />}
      </View>
      {open ? steps.map(s => <StepLine key={s.id} step={s} />) : latest ? <StepLine step={latest} /> : null}
    </Pressable>
  );
}
