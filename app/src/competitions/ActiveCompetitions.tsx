import React, {useCallback, useEffect, useState} from 'react';
import {RefreshControl, ScrollView, Text, View} from 'react-native';

import {competitionsApi, CompetitionSummary} from '../api/competitions';
import {usePartyData} from '../store';
import {useTheme} from '../theme';
import {ProjectIcon} from '../units/ProjectIcon';
import {CompetitionRow} from './CompetitionsSection';

/**
 * THE COMPETITIONS TAB (2026-12-06, replacing Chats: "a competitions tab that will show me
 * all active competitions"): every project's competitions that are still going, being set
 * up, ready, running or judged, newest first, each with its project's icon.
 */

/** The active competitions, read now and every 15 s. */
export function useActiveCompetitions() {
  const [list, setList] = useState<CompetitionSummary[] | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try {
      const got = await competitionsApi.all(true);
      setList(Array.isArray(got) ? got : []);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setList(l => l ?? []);
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, [load]);
  return {list, error, load};
}

export type ActiveCompetitionsData = ReturnType<typeof useActiveCompetitions>;

export function ActiveCompetitions({data, onOpen}: {data: ActiveCompetitionsData; onOpen: (c: CompetitionSummary) => void}) {
  const t = useTheme();
  const {projects} = usePartyData();
  const [refreshing, setRefreshing] = useState(false);
  const list = data.list ?? [];
  return (
    <ScrollView
      contentContainerStyle={{paddingHorizontal: 12, paddingTop: 8, paddingBottom: 24}}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={async () => {
            setRefreshing(true);
            await data.load();
            setRefreshing(false);
          }}
        />
      }>
      {data.list !== null && list.length === 0 && (
        <View style={{padding: 24, alignItems: 'center'}}>
          <Text style={{color: t.muted, textAlign: 'center'}}>
            {data.error || 'No competition is running. Start one from a project’s page.'}
          </Text>
        </View>
      )}
      {list.map(c => {
        const p = projects.find(x => x.id === c.project_id);
        return (
          <CompetitionRow
            key={`${c.project_id}/${c.slug}`}
            competition={c}
            onPress={() => onOpen(c)}
            avatar={p ? <ProjectIcon project={p} size={40} /> : undefined}
          />
        );
      })}
    </ScrollView>
  );
}

/** The tab's subtitle: how many are running, and how many otherwise still going. */
export function activeLine(list: CompetitionSummary[] | null): string | undefined {
  if (!list) return undefined;
  const running = list.filter(c => c.status === 'running' || c.status === 'judging').length;
  const other = list.length - running;
  if (!list.length) return 'None running';
  return [running ? `${running} running` : null, other ? `${other} being set up` : null].filter(Boolean).join(' · ');
}
