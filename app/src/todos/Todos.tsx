import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {ActivityIndicator, Animated, PanResponder, Pressable, Text, TextInput, View} from 'react-native';
import {Bot, Circle, FileKey, HelpCircle} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Drop, Todo} from '../api/types';
import {DropCard} from '../requests/DropCard';
import {Sheet} from '../components/Sheet';
import {toast} from '../components/Toast';
import {useTheme} from '../theme';
import {agoText} from '../units/stats';

/**
 * TODOS (2026-12-05: "the Party app also needs a place to see todos"): what your
 * agent loops left you, from the server's todos server (docs/api.md, Todos). A task closes
 * with its circle; a decision opens, and is answered by picking an option. The pieces here
 * are shared by a project's page and the Todos page.
 *
 * Each project's list is yours to add to as well (2026-12-05, the user: Dodo is retired into
 * this), and every row says who wrote it. Swipe a task right to hand it to an agent: a chat
 * in its project does it, the row shows how that is going, and done closes it.
 */

/** The open todos, all or one project's, read now and every minute. */
export function useTodos(projectId?: string) {
  const [todos, setTodos] = useState<Todo[] | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try {
      const got = await api.todos(projectId);
      setTodos(got.todos ?? []);
      setEnabled(!!got.enabled);
      setError(got.error || '');
    } catch (e) {
      setError(errorText(e));
      setTodos(t => t ?? []);
    }
  }, [projectId]);
  useEffect(() => {
    load();
    const timer = setInterval(load, 60000);
    return () => clearInterval(timer);
  }, [load]);
  // While an agent works on one, look again every few seconds rather than every minute.
  const working = (todos ?? []).some(x => x.agent?.status === 'working');
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [working, load]);
  /** Hand one to an agent: shown working at once, back as it was if refused. */
  const send = useCallback(
    async (todo: Todo) => {
      const was = todo.agent;
      const mark = (agent: Todo['agent']) => setTodos(ts => ts?.map(x => (x.id === todo.id ? {...x, agent} : x)) ?? ts);
      mark({status: 'working', summary: 'Starting…', chat_id: was?.chat_id ?? '', started_at: Date.now() / 1000, ended_at: null});
      try {
        mark(await api.todoAgent(todo.id));
      } catch (e) {
        mark(was);
        toast(`Could not hand it over: ${errorText(e)}`);
      }
    },
    [],
  );
  /** Close one (with an answer, for a decision): off the list at once, back if refused. */
  const close = useCallback(
    async (todo: Todo, answer?: string) => {
      setTodos(ts => ts?.filter(x => x.id !== todo.id) ?? ts);
      try {
        await api.setTodo(todo.id, answer ? {done: true, answer} : {done: true});
      } catch (e) {
        toast(`Could not close it: ${errorText(e)}`);
        load();
      }
    },
    [load],
  );
  return {todos, enabled, error, load, close, send};
}

/** Who wrote it, as the row and the sheet say it. */
export const authorText = (todo: Todo) => (todo.added_by === 'joe' ? 'by you' : 'by an agent');

const AGENT_TEXT: Record<string, string> = {working: 'Agent working', done: 'Agent done', needs_you: 'Agent needs you', failed: 'Agent failed'};

export function TodoRow({
  todo,
  showProject,
  onOpen,
  onDone,
  onSend,
  onLongPress,
  avatar,
}: {
  todo: Todo;
  showProject?: boolean;
  onOpen: () => void;
  onDone: () => void;
  /** Swiping right hands it to an agent; left out, the row does not swipe. */
  onSend?: () => void;
  /** A sheet of everything else it can do (the For you tab). */
  onLongPress?: () => void;
  /** Its project's icon, leading the row (the For you tab); the done circle moves right. */
  avatar?: React.ReactNode;
}) {
  const decision = todo.kind === 'decision';
  const row = <TodoLine todo={todo} showProject={showProject} onOpen={onOpen} onDone={onDone} onLongPress={onLongPress} avatar={avatar} />;
  // A decision is yours to make; one already being worked on has nothing to swipe to.
  if (!onSend || decision || todo.kind === 'drop' || todo.agent?.status === 'working') return row;
  return <SwipeToAgent onSend={onSend}>{row}</SwipeToAgent>;
}

function TodoLine({
  todo,
  showProject,
  onOpen,
  onDone,
  onLongPress,
  avatar,
}: {
  todo: Todo;
  showProject?: boolean;
  onOpen: () => void;
  onDone: () => void;
  onLongPress?: () => void;
  avatar?: React.ReactNode;
}) {
  const t = useTheme();
  const decision = todo.kind === 'decision';
  const drop = todo.kind === 'drop';
  const agent = todo.agent;
  // A decision needs an answer and a drop a value, so their icon opens them rather than closing them.
  const check = (right: number, left = 0) => (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={decision ? `Answer: ${todo.text}` : drop ? `Fill in: ${todo.text}` : `Done: ${todo.text}`}
      hitSlop={10}
      onPress={decision || drop ? onOpen : onDone}
      style={{paddingTop: avatar ? 10 : 1, marginRight: right, marginLeft: left}}>
      {drop ? <FileKey color={t.accent} size={21} /> : decision ? <HelpCircle color={t.accent} size={21} /> : <Circle color={t.faint} size={21} />}
    </Pressable>
  );
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={todo.text}
      onPress={onOpen}
      onLongPress={onLongPress}
      style={({pressed}) => ({flexDirection: 'row', alignItems: 'flex-start', paddingHorizontal: 4, paddingVertical: 9, borderRadius: 8, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      {avatar ? <View style={{marginRight: 12}}>{avatar}</View> : check(10)}
      <View style={{flex: 1}}>
        <Text numberOfLines={3} style={{color: t.text, fontSize: 15, lineHeight: 20}}>
          {todo.text}
        </Text>
        <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginTop: 2}}>
          {[showProject ? todo.project_name || 'No project' : '', decision ? 'decision' : drop ? (todo.drop?.kind === 'file' ? 'a file for the server' : 'a secret for the server') : '', drop ? '' : authorText(todo), agoText(todo.created_at)]
            .filter(Boolean)
            .join(' · ')}
        </Text>
        {!!agent && <AgentLine agent={agent} />}
      </View>
      {!!avatar && check(0, 10)}
    </Pressable>
  );
}

/** How the agent it was handed to is getting on: a spinner and its latest step, or the outcome. */
function AgentLine({agent}: {agent: NonNullable<Todo['agent']>}) {
  const t = useTheme();
  const color = agent.status === 'failed' ? t.error : agent.status === 'needs_you' ? t.warn : t.accent;
  return (
    <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 4}}>
      {agent.status === 'working' ? (
        <ActivityIndicator size="small" color={color} style={{width: 14, height: 14, marginRight: 6, transform: [{scale: 0.7}]}} />
      ) : (
        <Bot color={color} size={14} style={{marginRight: 6}} />
      )}
      <Text numberOfLines={2} style={{flex: 1, color, fontSize: 12.5, fontWeight: '600'}}>
        {[AGENT_TEXT[agent.status], agent.summary].filter(Boolean).join(': ')}
      </Text>
    </View>
  );
}

/** How far right a row must be pulled before letting go hands it to an agent. */
const SEND_AT = 96;

/**
 * SWIPE RIGHT TO HAND IT TO AN AGENT (Dodo's, 2026-12-03). The row springs back at once;
 * its agent line shows what happens next. Only a mostly sideways drag, so the page still
 * scrolls. Plain React Native, as Gus's swipe-to-archive is: no gesture library to build in.
 */
function SwipeToAgent({onSend, children}: {onSend: () => void; children: React.ReactNode}) {
  const t = useTheme();
  const x = useRef(new Animated.Value(0)).current;
  const send = useRef(onSend);
  send.current = onSend;
  const back = () => Animated.spring(x, {toValue: 0, useNativeDriver: true, bounciness: 0}).start();
  const pan = useMemo(
    () =>
      PanResponder.create({
        // In the capture phase: the row inside presses and long-presses, and would keep a
        // sideways drag for itself otherwise.
        onMoveShouldSetPanResponderCapture: (_, g) => g.dx > 12 && Math.abs(g.dx) > Math.abs(g.dy) * 1.5,
        onPanResponderTerminationRequest: () => false,
        onPanResponderMove: (_, g) => x.setValue(Math.max(0, Math.min(g.dx, SEND_AT * 1.6))),
        onPanResponderRelease: (_, g) => {
          if (g.dx > SEND_AT || g.vx > 0.8) send.current();
          back();
        },
        onPanResponderTerminate: back,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const shown = x.interpolate({inputRange: [0, 24, SEND_AT], outputRange: [0, 0.6, 1], extrapolate: 'clamp'});
  return (
    <View accessibilityActions={[{name: 'activate', label: 'Hand to an agent'}]} onAccessibilityAction={() => send.current()}>
      <Animated.View
        pointerEvents="none"
        style={{position: 'absolute', left: 0, top: 0, bottom: 0, width: SEND_AT + 24, borderRadius: 8, backgroundColor: t.accent, opacity: shown, flexDirection: 'row', alignItems: 'center', paddingLeft: 16}}>
        <Bot color={t.onAccent} size={20} />
        <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', marginLeft: 6}}>Agent</Text>
      </Animated.View>
      <Animated.View {...pan.panHandlers} style={{transform: [{translateX: x}], backgroundColor: t.bg, borderRadius: 8}}>
        {children}
      </Animated.View>
    </View>
  );
}

/** One of your own, on a project: a line, then Add. */
export function AddTodoSheet({open, onClose, onAdd}: {open: boolean; onClose: () => void; onAdd: (text: string) => Promise<void>}) {
  const t = useTheme();
  const [text, setText] = useState('');
  const [saving, setSaving] = useState(false);
  const input = useRef<TextInput>(null);
  useEffect(() => {
    if (!open) return;
    setText('');
    // Focused once the sheet is in: focused on mount, Android shows no keyboard.
    const timer = setTimeout(() => input.current?.focus(), 300);
    return () => clearTimeout(timer);
  }, [open]);
  const add = async () => {
    const v = text.trim();
    if (!v || saving) return;
    setSaving(true);
    try {
      await onAdd(v);
      onClose();
    } catch (e) {
      toast(`Could not add it: ${errorText(e)}`);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Sheet open={open} onClose={onClose} title="New todo">
      <View style={{paddingHorizontal: 16, paddingBottom: 12}}>
        <TextInput
          ref={input}
          accessibilityLabel="Todo"
          value={text}
          onChangeText={setText}
          maxLength={120}
          placeholder="What needs doing"
          placeholderTextColor={t.faint}
          autoCapitalize="sentences"
          returnKeyType="done"
          onSubmitEditing={add}
          style={{borderWidth: 1, borderColor: t.line, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, color: t.text, fontSize: 16}}
        />
        <Text style={{color: t.faint, fontSize: 12, marginTop: 6}}>Swipe it right later to hand it to an agent.</Text>
        <View style={{flexDirection: 'row', justifyContent: 'flex-end', marginTop: 12}}>
          <Pill label={saving ? 'Adding…' : 'Add'} strong onPress={add} />
        </View>
      </View>
    </Sheet>
  );
}

/** One todo in full: why, the detail, and its answers or Mark done. */
export function TodoSheet({
  todo,
  onClose,
  onDone,
  onSend,
  onOpenChat,
  onChanged,
}: {
  todo: Todo | null;
  onClose: () => void;
  onDone: (todo: Todo, answer?: string) => void;
  onSend?: (todo: Todo) => void;
  onOpenChat?: (chatId: string) => void;
  /** A drop was filled or closed: the list reloads. */
  onChanged?: () => void;
}) {
  const t = useTheme();
  const decision = todo?.kind === 'decision' && todo.options.length > 0;
  if (todo?.kind === 'drop' && todo.drop) {
    return (
      <Sheet open onClose={onClose} title={todo.project_name || 'Drop'}>
        <View style={{paddingHorizontal: 12, paddingBottom: 12}}>
          <DropCard
            drop={dropOf(todo)}
            onChanged={() => {
              onClose();
              onChanged?.();
            }}
          />
        </View>
      </Sheet>
    );
  }
  return (
    <Sheet open={!!todo} onClose={onClose} title={todo?.project_name || 'Todo'}>
      {todo && (
        <View style={{paddingHorizontal: 16, paddingBottom: 12}}>
          <Text selectable style={{color: t.text, fontSize: 16, lineHeight: 22}}>
            {todo.text}
          </Text>
          {!!todo.why && <Text style={{color: t.muted, fontSize: 13, marginTop: 6}}>{todo.why}</Text>}
          {!!todo.detail && (
            <Text selectable style={{color: t.muted, fontSize: 14, lineHeight: 20, marginTop: 10}}>
              {todo.detail}
            </Text>
          )}
          <Text style={{color: t.faint, fontSize: 12, marginTop: 10}}>{`Added ${authorText(todo)} ${agoText(todo.created_at)}`}</Text>
          {!!todo.agent && <AgentLine agent={todo.agent} />}
          {decision && (
            <View style={{marginTop: 16}}>
              <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, marginBottom: 8}}>YOUR ANSWER</Text>
              <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8}}>
                {todo.options.map(o => (
                  <Pill key={o} label={o === todo.recommend ? `${o} (suggested)` : o} strong={o === todo.recommend} onPress={() => onDone(todo, o)} />
                ))}
              </View>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 8}}>The loop reads your answer on its next run.</Text>
            </View>
          )}
          <View style={{flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 8, marginTop: 18}}>
            {!!todo.agent?.chat_id && onOpenChat && <Pill label="Open the chat" onPress={() => onOpenChat(todo.agent!.chat_id)} />}
            {!decision && onSend && todo.agent?.status !== 'working' && (
              <Pill label={todo.agent ? 'Hand back to the agent' : 'Hand to an agent'} onPress={() => onSend(todo)} />
            )}
            <Pill label={decision ? 'Close without answering' : 'Mark done'} strong={!decision} onPress={() => onDone(todo)} />
          </View>
        </View>
      )}
    </Sheet>
  );
}

/** A drop todo as the drop card reads it: only what to ask for, never a value. */
function dropOf(todo: Todo): Drop {
  const d = todo.drop!;
  return {id: d.id, project_id: todo.project_id, session_id: '', label: todo.text, kind: d.kind, dest: d.dest,
          note: todo.detail, hint: d.hint, overwrite: !!d.overwrite, status: 'waiting', created_at: todo.created_at,
          expires_at: d.expires_at, delivered_at: null};
}

function Pill({label, strong, onPress}: {label: string; strong?: boolean; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({pressed}) => ({
        paddingHorizontal: 14,
        paddingVertical: 8,
        borderRadius: 18,
        borderWidth: strong ? 0 : 1,
        borderColor: t.line,
        backgroundColor: strong ? (pressed ? t.accentSoft : t.accent) : pressed ? t.surfaceHigh : 'transparent',
      })}>
      <Text style={{color: strong ? t.onAccent : t.text, fontWeight: '600'}}>{label}</Text>
    </Pressable>
  );
}
