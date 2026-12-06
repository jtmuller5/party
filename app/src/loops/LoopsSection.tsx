import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {Plus, Repeat} from 'lucide-react-native';

import {ago, Loop, loopsApi, scheduleShort, until} from '../api/loops';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {LoopActionsSheet} from './loop/LoopActions';
import {LoopAvatar} from './LoopAvatar';
import LoopScreen from './LoopScreen';
import LoopSettingsScreen from './LoopSettingsScreen';
import NewLoopScreen from './NewLoopScreen';
import {withTick} from '../haptics';

/**
 * A project's loops (GET /projects/{id}/loops), polled while its page is open. `loops` is
 * null until the first answer, and stays null when the server has no loops at all (an
 * older server, the demo): then the page shows nothing about loops.
 */
export function useProjectLoops(projectId: string) {
  const [loops, setLoops] = useState<Loop[] | null>(null);
  const load = useCallback(async () => {
    try {
      const all = await loopsApi.projectLoops(projectId);
      // Archived last, still listed: its long press is the way back (Unarchive).
      setLoops([...all].sort((a, b) => (a.archived_at ? 1 : 0) - (b.archived_at ? 1 : 0)));
    } catch {
      // Not the page's error: a project page must open whatever the loop routes say.
    }
  }, [projectId]);
  useEffect(() => {
    load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, [load]);
  return {loops, load, patch: (id: string, p: Partial<Loop>) => setLoops(ls => ls && ls.map(l => (l.id === id ? {...l, ...p} : l)))};
}

/** "every 24 h · last run 3h ago · next in 2h": the second line of a loop's row. */
export function loopLine(l: Loop): string {
  const burst = (l.burst_total ?? 0) > 0 ? `run ${(l.burst_total ?? 0) - (l.burst_left ?? 0)} of ${l.burst_total}` : null;
  return [
    burst ?? scheduleShort(l.hours),
    l.last_run ? `last run ${ago(l.last_run)}${ago(l.last_run) === 'now' ? '' : ' ago'}` : 'never run',
    l.enabled && !l.running && l.hours >= 0 && until(l.next_run) ? `next ${until(l.next_run)}` : null,
  ]
    .filter(Boolean)
    .join(' · ');
}

/** Running (a run in flight), paused, on, or archived: the word at a row's right. */
const stateOf = (l: Loop) => (l.archived_at ? 'archived' : l.running ? 'running' : l.enabled ? 'on' : 'paused');

/**
 * THE LOOPS SECTION of a project page (docs/loops.md, step 5): each loop on a row (a tap
 * opens it, a long press is its sheet: rename, pause, run now, settings...), and Add. A
 * project without loops shows only one quiet row to add the first.
 */
export function LoopsSection({
  projectId,
  projectName,
  state,
  onOpenLoop,
}: {
  projectId: string;
  projectName: string;
  state: ReturnType<typeof useProjectLoops>;
  /** Where a loop opens (the wide layout's page pane); by default it is pushed. */
  onOpenLoop?: (l: Loop) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const [menu, setMenu] = useState<Loop | null>(null);
  const {loops, load, patch} = state;
  if (loops === null) return null;

  const open = onOpenLoop ?? ((l: Loop) => nav.push(`loop-${l.id}`, () => <LoopScreen id={l.id} name={l.name} onClose={load} />));
  const add = () =>
    nav.push('new-loop', () => <NewLoopScreen projectId={projectId} projectName={projectName} onCreated={load} />);

  if (loops.length === 0) {
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Add a loop"
        onPress={add}
        style={({pressed}) => ({
          flexDirection: 'row',
          alignItems: 'center',
          marginHorizontal: 12,
          marginTop: 12,
          paddingHorizontal: 4,
          paddingVertical: 8,
          opacity: pressed ? 0.6 : 1,
        })}>
        <Repeat color={t.accent} size={18} />
        <Text numberOfLines={1} style={{flex: 1, color: t.accent, fontWeight: '600', marginLeft: 8}}>
          Add a loop
        </Text>
      </Pressable>
    );
  }

  return (
    <View style={{paddingHorizontal: 12, paddingTop: 12}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '700', paddingHorizontal: 4, paddingBottom: 8}}>
          {`Loops · ${loops.length}`}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Add a loop"
          hitSlop={10}
          onPress={add}
          style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingBottom: 8}}>
          <Plus color={t.accent} size={18} />
          <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', marginLeft: 4}}>
            Add
          </Text>
        </Pressable>
      </View>
      {loops.map(l => (
        <LoopRow key={l.id} loop={l} onPress={() => open(l)} onLongPress={withTick(() => setMenu(l))} />
      ))}
      <LoopActionsSheet
        loop={menu}
        onClose={() => setMenu(null)}
        onChanged={load}
        onPatch={patch}
        openSettings={l =>
          nav.push(`loop-settings-${l.id}`, () => <LoopSettingsScreen id={l.id} name={l.name} onChanged={load} onDeleted={load} />)
        }
      />
    </View>
  );
}

export function LoopRow({loop: l, onPress, onLongPress}: {loop: Loop; onPress: () => void; onLongPress?: () => void}) {
  const t = useTheme();
  const state = stateOf(l);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Loop ${l.name}, ${state}`}
      onPress={onPress}
      onLongPress={onLongPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 4,
        paddingVertical: 8,
        borderRadius: 10,
        backgroundColor: pressed ? t.surfaceHigh : 'transparent',
      })}>
      <LoopAvatar icon={l.icon} color={l.color} size={34} muted={!l.enabled || !!l.archived_at} />
      <View style={{flex: 1, marginLeft: 10}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '500'}}>
            {l.name}
          </Text>
          <Text
            numberOfLines={1}
            style={{
              marginLeft: 8,
              fontSize: 12,
              fontWeight: '600',
              color: state === 'running' ? t.accent : state === 'on' ? t.ok : t.faint,
            }}>
            {state}
          </Text>
        </View>
        <Text numberOfLines={1} style={{color: (l.health?.fail_streak ?? 0) > 0 ? t.warn : t.muted, fontSize: 13, marginTop: 2}}>
          {(l.health?.fail_streak ?? 0) > 0 ? `${l.health!.fail_streak} failed in a row · ${loopLine(l)}` : loopLine(l)}
        </Text>
      </View>
    </Pressable>
  );
}
