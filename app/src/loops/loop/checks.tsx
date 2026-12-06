import React, {useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, AppState, Pressable, ScrollView, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../../safeArea';
import {BellRing, ChevronDown, ChevronRight, CircleAlert, CircleCheck, Clock, FileCode} from 'lucide-react-native';

import {errorText} from '../../api/loops';
import {Check, CheckRun, loopsApi} from '../../api/loops';
import {ErrorNote, Header, HeaderAction, Loading} from '../../components/ui';
import {useNav} from '../../nav';
import {useTheme} from '../../theme';
import {FileScreen} from './folder';
import {Heading, Note} from './form';

/** "5 min ago" or "in 2 h". */
export function when(at: number): string {
  const s = at - Date.now() / 1000;
  const a = Math.abs(s);
  const t = a < 90 ? 'a minute' : a < 5400 ? `${Math.round(a / 60)} min` : a < 129600 ? `${Math.round(a / 3600)} h` : `${Math.round(a / 86400)} d`;
  return s > 0 ? `in ${t}` : `${t} ago`;
}

const runLine = (r: CheckRun) =>
  r.finished_at == null
    ? `running since ${when(r.started_at)}`
    : `${r.verdict} · ${r.reason} · ${when(r.finished_at)}${r.manual ? ' · by hand' : ''}`;

const FIRE: Record<string, string> = {
  exit: 'when it exits 10',
  output: 'when it prints anything',
  match: 'when the output matches',
  change: 'when the output changes',
  always: 'on every run',
};

export const fireLine = (c: Check) => `Fires ${FIRE[c.fire] ?? c.fire}${c.fire === 'match' && c.pattern ? ` /${c.pattern}/` : ''}`;

/** A run's verdict as an icon: alert, failed, running, quiet or never run. */
export function VerdictIcon({run, size = 20}: {run: CheckRun | null | undefined; size?: number}) {
  const t = useTheme();
  if (!run) return <Clock color={t.faint} size={size} />;
  if (run.finished_at == null) return <ActivityIndicator size="small" color={t.accent} />;
  if (run.verdict === 'failed') return <CircleAlert color={t.error} size={size} />;
  if (run.verdict === 'alert') return <BellRing color={t.warn} size={size} />;
  return <CircleCheck color={t.muted} size={size} />;
}

/**
 * A LOOP'S CHECKS on its Triggers page (2026-11-24: "I don't want to have cron jobs in
 * Loopland. They should all be loops"). Scripts in checks/ that Loopland runs on their
 * own schedule with no model; one that fires files an item for this loop and starts it.
 */
export function ChecksSection({loopId, loopName, onLoaded}: {loopId: string; loopName: string; onLoaded?: (c: Check[]) => void}) {
  const t = useTheme();
  const nav = useNav();
  const [checks, setChecks] = useState<Check[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    loopsApi
      .checks(loopId)
      .then(x => {
        setChecks(x);
        setError(null);
        onLoaded?.(x);
      })
      .catch(e => setError(errorText(e)));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loopId]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <>
      <Heading text="Checks" />
      {checks === null ? (
        error ? <Note text={error} error /> : <ActivityIndicator color={t.accent} />
      ) : checks.length === 0 ? (
        <Note text="None. A check is a script in this loop's checks/ folder that Party runs on a schedule, with no model; when it fires, this loop starts on what it printed. Ask the builder chat for one." />
      ) : (
        checks.map(c => (
          <Pressable
            key={c.name}
            accessibilityRole="button"
            accessibilityLabel={`Check ${c.name}`}
            onPress={() => nav.push(`check-${c.name}`, () => <CheckScreen loopId={loopId} loopName={loopName} check={c} onClose={load} />)}
            style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 10}}>
            {c.problem ? <CircleAlert color={t.error} size={20} /> : <VerdictIcon run={c.last_run} />}
            <View style={{flex: 1, marginLeft: 12}}>
              <Text numberOfLines={1} style={{color: t.text, fontSize: 15}}>
                {c.name}
              </Text>
              <Text numberOfLines={2} style={{color: c.problem ? t.error : t.muted, fontSize: 13, marginTop: 1}}>
                {c.problem ||
                  [c.schedule, c.next_run ? `next ${when(c.next_run)}` : '', c.last_run?.finished_at ? `last ${c.last_run.verdict} ${when(c.last_run.finished_at)}` : '']
                    .filter(Boolean)
                    .join(' · ')}
              </Text>
            </View>
            <ChevronRight color={t.faint} size={18} />
          </Pressable>
        ))
      )}
    </>
  );
}

/** One check: its schedule and rule, Run now, the script, and its runs with their output. */
export function CheckScreen({loopId, loopName, check, onClose}: {loopId: string; loopName: string; check: Check; onClose?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [runs, setRuns] = useState<CheckRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    try {
      setRuns(await loopsApi.checkRuns(loopId, check.name));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [loopId, check.name]);

  useEffect(() => {
    load();
    const sub = AppState.addEventListener('change', s => {
      if (s === 'active') load();
    });
    return () => {
      sub.remove();
      onClose?.();
    };
  }, [load, onClose]);

  const going = !!runs?.some(r => r.finished_at == null);
  useEffect(() => {
    if (!going) return;
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [going, load]);

  const runNow = async () => {
    try {
      await loopsApi.runCheck(loopId, check.name);
      setTimeout(load, 800);
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={check.name}
        subtitle={`${loopName} · ${check.schedule}`}
        actions={!going && !check.problem ? <HeaderAction label="Run now" onPress={runNow} /> : undefined}
      />
      <ScrollView contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 48}}>
        {check.problem ? <Note text={check.problem} error /> : null}
        <Text style={{color: t.muted, fontSize: 13}}>
          {fireLine(check)}, or when it breaks. Times out after {check.timeout_s} s.
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Open ${check.file}`}
          onPress={() => nav.push(`file-checks/${check.file}`, () => <FileScreen loopId={loopId} loopName={loopName} path={`checks/${check.file}`} />)}
          style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 12}}>
          <FileCode color={t.accent} size={18} />
          <Text style={{flex: 1, marginLeft: 10, color: t.text, fontSize: 15}}>checks/{check.file}</Text>
          <ChevronRight color={t.faint} size={18} />
        </Pressable>
        <Heading text="Runs" />
        {runs === null ? (
          error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
        ) : runs.length === 0 ? (
          <Text style={{color: t.muted}}>Not run yet.</Text>
        ) : (
          runs.map(r => {
            const isOpen = open.has(r.id);
            return (
              <View key={r.id} style={{paddingVertical: 8}}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={runLine(r)}
                  onPress={() =>
                    setOpen(prev => {
                      const next = new Set(prev);
                      next.has(r.id) ? next.delete(r.id) : next.add(r.id);
                      return next;
                    })
                  }
                  style={{flexDirection: 'row', alignItems: 'center'}}>
                  <VerdictIcon run={r} />
                  <View style={{flex: 1, marginLeft: 12}}>
                    <Text style={{color: t.text, fontSize: 15}}>{runLine(r)}</Text>
                    {!!r.item_id && <Text style={{color: t.muted, fontSize: 13, marginTop: 2}}>Started the loop</Text>}
                  </View>
                  {isOpen ? <ChevronDown color={t.faint} size={18} /> : <ChevronRight color={t.faint} size={18} />}
                </Pressable>
                {isOpen && (
                  <ScrollView horizontal style={{marginTop: 8, borderRadius: 8, backgroundColor: t.surfaceHigh}} contentContainerStyle={{padding: 10}}>
                    <Text selectable style={{color: t.text, fontFamily: 'monospace', fontSize: 11}}>
                      {r.output?.trim() || '(no output)'}
                    </Text>
                  </ScrollView>
                )}
              </View>
            );
          })
        )}
      </ScrollView>
    </View>
  );
}
