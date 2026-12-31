import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {Plus, Trophy} from 'lucide-react-native';

import {
  CompetitionStatus,
  CompetitionSummary,
  competitionsApi,
  competitionWorking,
  fmtScore,
  statusLine,
} from '../api/competitions';
import {Working} from '../components/Working';
import {useNav} from '../nav';
import {Theme, useTheme} from '../theme';
import CompetitionScreen from './CompetitionScreen';
import NewCompetitionScreen from './NewCompetitionScreen';

/**
 * A project's competitions (GET /projects/{id}/competitions), polled while its page is
 * open. Null until the first answer and on any error (an older server, the demo): the
 * page then shows nothing about competitions.
 */
export function useProjectCompetitions(projectId: string) {
  const [competitions, setCompetitions] = useState<CompetitionSummary[] | null>(null);
  const load = useCallback(async () => {
    try {
      const got = await competitionsApi.list(projectId);
      // Anything but a list (an older server's catch-all) means none.
      setCompetitions(Array.isArray(got) ? got : []);
    } catch {
      // Not the page's error: a project page must open whatever this route says.
    }
  }, [projectId]);
  useEffect(() => {
    load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, [load]);
  return {competitions, load};
}

export function statusColor(t: Theme, s: CompetitionStatus): string {
  if (s === 'running' || s === 'judging' || s === 'awaiting_judge') return t.accent;
  if (s === 'done' || s === 'ready') return t.ok;
  if (s === 'failed') return t.error;
  return t.faint;
}

/** "P1 · opus · 8.6 of 9.0": who leads, for a row's second line. */
export function leaderLine(c: CompetitionSummary): string {
  if (!c.top) return c.goal || 'No scores yet';
  if (c.status === 'done' && c.winner) {
    return `Winner: ${[c.winner, c.top.label === c.winner ? c.top.model : null].filter(Boolean).join(' · ')}${c.top.label === c.winner ? ` · ${fmtScore(c.top.score)}` : ''}`;
  }
  const target = c.target ? ` of ${fmtScore(c.target)}` : '';
  return [c.top.label, c.top.model || null, `${fmtScore(c.top.score)}${target}`].filter(Boolean).join(' · ');
}

/**
 * THE COMPETITIONS SECTION of a project page, under its loops: each competition on a row
 * (a tap opens its board), and Add, which opens a new one. A project without any shows one
 * quiet row to add the first, as its loops do.
 */
export function CompetitionsSection({
  projectId,
  state,
  onOpen,
}: {
  projectId: string;
  state: ReturnType<typeof useProjectCompetitions>;
  /** Where a competition opens (the wide layout's page pane); by default it is pushed. */
  onOpen?: (c: CompetitionSummary) => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const {competitions, load} = state;
  if (!competitions) return null;
  const add = () => nav.push('new-competition', () => <NewCompetitionScreen projectId={projectId} onCreated={load} />);
  if (competitions.length === 0) {
    return (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Add a competition"
        onPress={add}
        style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', marginHorizontal: 12, marginTop: 4, paddingHorizontal: 4, paddingVertical: 8, opacity: pressed ? 0.6 : 1})}>
        <Trophy color={t.accent} size={18} />
        <Text numberOfLines={1} style={{flex: 1, color: t.accent, fontWeight: '600', marginLeft: 8}}>
          Add a competition
        </Text>
      </Pressable>
    );
  }
  const open =
    onOpen ??
    ((c: CompetitionSummary) =>
      nav.push(`competition-${c.slug}`, () => <CompetitionScreen projectId={projectId} slug={c.slug} title={c.title} />));
  return (
    <View style={{paddingHorizontal: 12, paddingTop: 12}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '700', paddingHorizontal: 4, paddingBottom: 8}}>
          {`Competitions · ${competitions.length}`}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Add a competition"
          hitSlop={10}
          onPress={add}
          style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingBottom: 8}}>
          <Plus color={t.accent} size={18} />
          <Text numberOfLines={1} style={{color: t.accent, fontWeight: '600', marginLeft: 4}}>
            Add
          </Text>
        </Pressable>
      </View>
      {competitions.map(c => (
        <CompetitionRow key={c.slug} competition={c} onPress={() => open(c)} />
      ))}
    </View>
  );
}

export function CompetitionRow({
  competition: c,
  onPress,
  avatar,
}: {
  competition: CompetitionSummary;
  onPress: () => void;
  /** Its project's icon in place of the trophy, with the project named (the tab across projects). */
  avatar?: React.ReactNode;
}) {
  const t = useTheme();
  const status = statusLine(c);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Competition ${c.title}, ${status}`}
      onPress={onPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 4,
        paddingVertical: 8,
        borderRadius: 10,
        backgroundColor: pressed ? t.surfaceHigh : 'transparent',
      })}>
      {avatar ?? (
      <View
        style={{
          width: 34,
          height: 34,
          borderRadius: 10,
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: t.accentSoft,
        }}>
        <Trophy color={statusColor(t, c.status) === t.faint ? t.muted : statusColor(t, c.status)} size={18} strokeWidth={2.25} />
      </View>
      )}
      <View style={{flex: 1, marginLeft: 10}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '500'}}>
            {c.title}
          </Text>
          {competitionWorking(c) && <Working gap={8} />}
          <Text numberOfLines={1} style={{flexShrink: 0, maxWidth: '45%', marginLeft: competitionWorking(c) ? 6 : 8, fontSize: 12, fontWeight: '600', color: statusColor(t, c.status)}}>
            {status}
          </Text>
        </View>
        <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
          {avatar && c.project_name ? `${c.project_name} · ${leaderLine(c)}` : leaderLine(c)}
        </Text>
      </View>
    </Pressable>
  );
}
