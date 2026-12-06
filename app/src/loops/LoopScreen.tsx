import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  ActivityIndicator,
  Alert,
  AppState,
  ScrollView,
  useWindowDimensions,
  FlatList,
  Pressable,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from '../safeArea';
import {
  ArrowDown,
  ChevronDown,
  ChevronRight,
  Inbox,
  Settings,
  Workflow,
} from 'lucide-react-native';

import {api} from '../api/client';
import {
  errorText,
  hoursLabel,
  Loop,
  loopsApi,
  Timeline,
  TimelineMessage,
  Segment,
  until,
} from '../api/loops';
import {
  Bubble,
  ErrorNote,
  Header,
  HeaderAction,
  IconAction,
  Loading,
} from '../components/ui';
import { useNav } from '../nav';
import { useTheme } from '../theme';
import {openLoopChat} from './openChat';
import { PipelinePage, PipelineView } from './loop/pipeline';
import { createLoopStore } from './loop/store';
import { usePref } from '../prefs';
import LoopSettingsScreen from './LoopSettingsScreen';
import { InboxSheet } from './loop/inbox';

/** One row of the timeline: a session or run's break, or one of its messages. */
type Row =
  | { kind: 'break'; seg: Segment }
  | { kind: 'prompt'; seg: Segment; msg: TimelineMessage }
  | { kind: 'msg'; msg: TimelineMessage }
  | { kind: 'busy'; seg: Segment };

const when = (s: number) =>
  new Date(s * 1000).toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });

/**
 * A LOOP AS ONE CONVERSATION (Gus's timeline, 2026-11-20): its runs or sessions oldest
 * first, a full-width break where each began, Gus's own prompt for a run folded to a
 * line. A persistent loop keeps a composer to its current session.
 */
export default function LoopScreen({
  id,
  name,
  onClose,
}: {
  id: string;
  name: string;
  onClose?: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [loop, setLoop] = useState<Loop | null>(null);
  const [tl, setTl] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Set<number>>(new Set());
  // Scrolled up from the newest run: offer the way back down, as a chat does (2026-12-03).
  const [away, setAway] = useState(false);
  const list = useRef<FlatList>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // THE PIPELINE beside the timeline on a wide window (the Mac), its own page on a phone
  // (2026-12-03: "a right-hand sidebar rather than burying it in the settings").
  const { width } = useWindowDimensions();
  const wide = width >= 900;
  const [side, setSide] = usePref('loop-pipeline-sidebar', { open: true });
  const store = useMemo(() => createLoopStore(id), [id]);
  const showSide = wide && side.open;
  const showSideRef = useRef(showSide);
  showSideRef.current = showSide;
  useEffect(() => {
    if (showSide) store.load();
  }, [showSide, store]);

  const load = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    let working = false;
    try {
      const [l, x] = await Promise.all([loopsApi.get(id), loopsApi.timeline(id)]);
      setLoop(l);
      if (showSideRef.current) store.load();
      setTl(prev => {
        if (!prev) return x;
        // Keep older pages already loaded; replace the newest.
        const first = x.segments[0]?.started_at ?? Infinity;
        const kept = prev.segments.filter(
          s =>
            s.started_at < first &&
            !x.segments.some(n => n.chat_id === s.chat_id),
        );
        return {
          ...x,
          more: kept.length ? prev.more : x.more,
          segments: [...kept, ...x.segments],
        };
      });
      working = l.running || x.segments.some(s => s.busy);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
    timer.current = setTimeout(load, working ? 4000 : 30000);
  }, [id, store]);

  useEffect(() => {
    load();
    return () => {
      if (timer.current) clearTimeout(timer.current);
      onClose?.();
    };
  }, [load, onClose]);

  // BACK IN FRONT, LOAD AGAIN (2026-11-23: a run "going for 2 hours" that had ended
  // at once). Android holds JS timers while the app is in the background, so a page left
  // open showed whatever it last saw until the next tick. Coming forward reloads it.
  useEffect(() => {
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') load();
    });
    return () => sub.remove();
  }, [load]);

  const older = async () => {
    const first = tl?.segments[0];
    if (!first) return;
    const x = await loopsApi.timeline(id, first.started_at);
    setTl(prev =>
      prev
        ? { ...prev, more: x.more, segments: [...x.segments, ...prev.segments] }
        : x,
    );
  };

  /**
   * Do something to the loop and show it AT ONCE (2026-11-21: "tapping pause inside
   * a loop is very slow to take effect"). The server answers in ~15 ms; what took the
   * time was awaiting a full reload, timeline included (up to ~0.5 MB on a busy loop),
   * before the button changed. Now [optimistic] is drawn before the request, the loop
   * the server sends back replaces it, and the timeline refreshes behind that.
   */
  const act = async (f: () => Promise<unknown>, optimistic?: Partial<Loop>) => {
    const before = loop;
    if (optimistic && loop) setLoop({ ...loop, ...optimistic });
    try {
      const got = await f();
      if (got && typeof got === 'object' && 'enabled' in got)
        setLoop(got as Loop);
      load();
    } catch (e) {
      if (optimistic) setLoop(before);
      Alert.alert('Party', errorText(e));
    }
  };

  const openChat = (chatId: string, title: string) =>
    openLoopChat(nav, chatId, title);

  const rows: Row[] = [];
  for (const seg of tl?.segments ?? []) {
    rows.push({ kind: 'break', seg });
    for (const msg of seg.messages) {
      rows.push(
        msg.gus_prompt ? { kind: 'prompt', seg, msg } : { kind: 'msg', msg },
      );
    }
    // A run's steps are on its chat (tap its band): Party's chat page shows them.
    if (seg.busy) rows.push({ kind: 'busy', seg });
  }

  const subtitle = loop
    ? [
        hoursLabel(loop.hours),
        loop.session === 'persistent' ? 'one session' : 'fresh each run',
        (loop.burst_total ?? 0) > 0
          ? `run ${(loop.burst_total ?? 0) - (loop.burst_left ?? 0)} of ${loop.burst_total}`
          : loop.running
          ? 'running'
          : !loop.enabled
          ? 'paused'
          : until(loop.next_run) && `next ${until(loop.next_run)}`,
      ]
        .filter(Boolean)
        .join(' · ')
    : undefined;

  const renderRow = ({ item }: { item: Row }) => {
    if (item.kind === 'break') {
      const s = item.seg;
      const label =
        s.kind === 'session'
          ? `Session ${s.number} started`
          : `${s.review ? 'Review run' : 'Run'} ${s.number}`;
      return (
        // A full-width band: the list has no side padding, the messages do.
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Open ${label}`}
          onPress={() => openChat(s.chat_id, label)}
          style={{
            marginVertical: 12,
            flexDirection: 'row',
            alignItems: 'center',
            paddingHorizontal: 16,
            paddingVertical: 10,
            backgroundColor: t.surfaceHigh,
            borderTopWidth: 1,
            borderBottomWidth: 1,
            borderColor: t.line,
          }}
        >
          <View style={{ flex: 1 }}>
            <Text
              numberOfLines={1}
              style={{
                color: s.review ? t.review : t.accent,
                fontWeight: '600',
                fontSize: 14,
              }}
            >
              {label}
            </Text>
            <Text numberOfLines={1} style={{ color: t.muted, fontSize: 12, marginTop: 1 }}>
              {when(s.started_at)}
              {s.busy ? ' · running' : ''}
            </Text>
          </View>
          <ChevronRight color={t.faint} size={20} />
        </Pressable>
      );
    }
    if (item.kind === 'busy') {
      return <ActivityIndicator color={t.accent} style={{ margin: 12 }} />;
    }
    if (item.kind === 'prompt') {
      const m = item.msg;
      const isOpen = open.has(m.id);
      const label =
        m.kind === 'wrapup'
          ? 'Asked for a wrap-up and hand-off'
          : m.kind === 'review'
          ? `Review check-in${m.tick ? ` after run ${m.tick}` : ''}`
          : item.seg.kind === 'session' && m.tick
          ? `Check-in for run ${m.tick}`
          : "The loop's prompt for this run";
      return (
        <View style={{ paddingHorizontal: 12, marginVertical: 4 }}>
          <Pressable
            onPress={() =>
              setOpen(prev => {
                const next = new Set(prev);
                next.has(m.id) ? next.delete(m.id) : next.add(m.id);
                return next;
              })
            }
          >
            <View style={{ flexDirection: 'row', alignItems: 'center' }}>
              {isOpen ? (
                <ChevronDown color={t.muted} size={15} />
              ) : (
                <ChevronRight color={t.muted} size={15} />
              )}
              <Text numberOfLines={1} style={{ flex: 1, color: t.muted, fontSize: 13, marginLeft: 4 }}>
                {label}
              </Text>
            </View>
          </Pressable>
          {isOpen && (
            <Text
              selectable
              style={{ color: t.muted, fontSize: 13, marginTop: 6 }}
            >
              {m.content}
              {m.truncated ? '…' : ''}
            </Text>
          )}
        </View>
      );
    }
    return (
      <View style={{ paddingHorizontal: 12 }}>
        <Bubble
          mine={item.msg.role === 'user'}
          text={
            item.msg.role === 'user'
              ? item.msg.caption || item.msg.content
              : item.msg.content
          }
          failed={!!item.msg.error}
        />
      </View>
    );
  };

  const canTalk = tl?.persistent && tl.current_chat_id;

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Header
        title={loop?.name || name}
        subtitle={subtitle}
        actions={
          loop && (
            <>
              {/* No Pause here (2026-11-21): on and off is "Run this loop" at the foot of Settings. */}
              {!loop.running && (
                <HeaderAction
                  label="Run"
                  onPress={() => act(() => loopsApi.run(id), { running: true })}
                />
              )}
              <IconAction
                icon={Workflow}
                label="Pipeline"
                onPress={() => {
                  if (wide) return setSide({ open: !side.open });
                  store.load();
                  nav.push('loop-pipeline', () => (
                    <PipelinePage store={store} />
                  ));
                }}
              />
              {/* At most three actions: "Chat about this loop" is the settings menu's first row. */}
              <IconAction
                icon={Settings}
                label="Settings"
                onPress={() =>
                  nav.push('loop-settings', () => (
                    <LoopSettingsScreen
                      id={id}
                      name={loop.name}
                      onChanged={load}
                      onDeleted={nav.pop}
                    />
                  ))
                }
              />
            </>
          )
        }
      />
      <View style={{ flex: 1, flexDirection: 'row' }}>
        <View style={{ flex: 1 }}>
          {tl === null ? (
            error ? (
              <ErrorNote text={error} onRetry={load} />
            ) : (
              <Loading />
            )
          ) : rows.length === 0 ? (
            // Not the list's own empty message: an inverted list draws it upside down.
            <Text
              style={{
                color: t.muted,
                padding: 24,
                textAlign: 'center',
                flex: 1,
              }}
            >
              No runs yet
            </Text>
          ) : (
            <FlatList
              ref={list}
              inverted
              data={[...rows].reverse()}
              // Inverted: the newest message is at offset 0.
              onScroll={e => setAway(e.nativeEvent.contentOffset.y > 320)}
              scrollEventThrottle={64}
              keyExtractor={(r, i) =>
                r.kind === 'break'
                  ? `b-${r.seg.chat_id}`
                  : r.kind === 'busy'
                  ? `x-${r.seg.chat_id}`
                  : `m-${r.msg.id}-${i}`
              }
              renderItem={renderRow}
              // Inverted: paddingTop is the visual bottom, where the FAB sits.
              contentContainerStyle={{
                paddingBottom: 8,
                paddingTop: loop?.project_id ? 84 : 8,
              }}
              ListFooterComponent={
                tl.more ? (
                  <Pressable
                    onPress={older}
                    style={{ padding: 12, alignItems: 'center' }}
                  >
                    <Text style={{ color: t.accent }}>Show earlier</Text>
                  </Pressable>
                ) : null
              }
            />
          )}
          {away && rows.length > 0 && (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Newest message"
              hitSlop={6}
              onPress={() =>
                list.current?.scrollToOffset({ offset: 0, animated: true })
              }
              style={{
                position: 'absolute',
                right: 25,
                bottom: loop?.project_id ? 84 : 16,
                width: 38,
                height: 38,
                borderRadius: 19,
                alignItems: 'center',
                justifyContent: 'center',
                backgroundColor: t.surface,
                borderWidth: 1,
                borderColor: t.line,
                elevation: 3,
              }}
            >
              <ArrowDown color={t.text} size={19} strokeWidth={2.25} />
            </Pressable>
          )}
          {/* Add to the inbox: the page's main action, above the composer when there is one. */}
          {loop?.project_id && (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Add to the inbox"
              onPress={() => setAdding(true)}
              style={({ pressed }) => ({
                position: 'absolute',
                right: 16,
                bottom: 16,
                width: 56,
                height: 56,
                borderRadius: 16,
                backgroundColor: t.accent,
                alignItems: 'center',
                justifyContent: 'center',
                opacity: pressed ? 0.85 : 1,
                elevation: 4,
                shadowColor: '#000',
                shadowOpacity: 0.2,
                shadowRadius: 6,
                shadowOffset: { width: 0, height: 3 },
              })}
            >
              <Inbox color={t.onAccent} size={24} strokeWidth={2.25} />
            </Pressable>
          )}
        </View>
        {showSide && (
          <ScrollView
            style={{
              width: 360,
              flexGrow: 0,
              borderLeftWidth: 1,
              borderLeftColor: t.line,
              backgroundColor: t.bg,
            }}
            contentContainerStyle={{
              padding: 16,
              paddingBottom: insets.bottom + 24,
            }}
          >
            <PipelineView store={store} />
          </ScrollView>
        )}
      </View>
      {loop?.project_id && (
        <InboxSheet
          open={adding}
          onClose={() => setAdding(false)}
          loopId={id}
          projectId={loop.project_id}
          reads={!!(loop as { inbox?: boolean }).inbox}
          starts={
            loop.hours === -1 &&
            (loop as { wake_on_inbox?: boolean }).wake_on_inbox !== false
          }
          onChanged={load}
        />
      )}
      {canTalk ? (
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'flex-end',
            padding: 8,
            paddingBottom: insets.bottom + 8,
            borderTopWidth: 1,
            borderTopColor: t.line,
            backgroundColor: t.surface,
          }}
        >
          <TextInput
            value={draft}
            onChangeText={setDraft}
            placeholder="Message this session"
            placeholderTextColor={t.faint}
            multiline
            style={{
              flex: 1,
              maxHeight: 140,
              color: t.text,
              backgroundColor: t.surfaceHigh,
              borderRadius: 18,
              paddingHorizontal: 14,
              paddingVertical: 9,
              fontSize: 15,
            }}
          />
          <HeaderAction
            label="Send"
            disabled={!draft.trim()}
            onPress={() =>
              act(async () => {
                await api.send(tl!.current_chat_id!, draft.trim());
                setDraft('');
              })
            }
          />
        </View>
      ) : (
        <View style={{ height: insets.bottom }} />
      )}
    </View>
  );
}
