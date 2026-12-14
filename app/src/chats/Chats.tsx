import React, {useCallback, useEffect, useState} from 'react';
import {AppState, FlatList, RefreshControl, Text, View} from 'react-native';

import {api, errorText} from '../api/client';
import type {Chat, Project} from '../api/types';
import {ChatRow} from '../components/ChatRow';
import {ErrorNote, Loading} from '../components/ui';
import {usePartyData} from '../store';
import {useTheme} from '../theme';

const POLL_MS = 6000;

/** Every project's chats that are not archived, newest first; read again while [active]. */
export function useChats(active: boolean) {
  const [chats, setChats] = useState<Chat[] | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try {
      const got = await api.chats();
      setChats(got.filter(c => !c.archived).sort((a, b) => b.updated_at - a.updated_at));
      setError('');
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    if (!active) return;
    load();
    const timer = setInterval(() => {
      if (AppState.currentState === 'active' || AppState.currentState == null) load();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [active, load]);
  return {chats, error, load};
}

export type ChatsData = ReturnType<typeof useChats>;

/** "17 chats · 3 working": the tab's subtitle. */
export function chatsLine({chats}: ChatsData): string | undefined {
  if (!chats) return undefined;
  const busy = chats.filter(c => c.busy).length;
  return [`${chats.length} ${chats.length === 1 ? 'chat' : 'chats'}`, busy ? `${busy} working` : null].filter(Boolean).join(' · ');
}

/**
 * CHATS (2026-12-13, in place of the For you tab: "just see all of the active chats in a
 * basic list, with the project icons as the avatars"). Archiving one takes it off the list.
 */
export function Chats({data, selected, onOpen}: {data: ChatsData; selected?: string; onOpen: (p: Project, chat: Chat) => void}) {
  const t = useTheme();
  const {projects} = usePartyData();
  const [refreshing, setRefreshing] = useState(false);
  const {chats, error, load} = data;
  if (!chats) return error ? <ErrorNote text={error} onRetry={load} /> : <Loading />;
  const open = async (chat: Chat) => {
    // An archived project is not in the shared list, but its chats still open.
    const p = projects.find(x => x.id === chat.project_id) ?? (await api.project(chat.project_id).catch(() => null))?.project;
    if (p) onOpen(p, chat);
  };
  return (
    <FlatList
      data={chats}
      keyExtractor={c => c.id}
      contentContainerStyle={{paddingTop: 4, paddingBottom: 24}}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={async () => {
            setRefreshing(true);
            await load();
            setRefreshing(false);
          }}
        />
      }
      ListHeaderComponent={error ? <ErrorNote text={error} onRetry={load} /> : null}
      ListEmptyComponent={
        <View style={{padding: 24}}>
          <Text style={{color: t.muted, textAlign: 'center'}}>No chats yet. Start one from a project’s page.</Text>
        </View>
      }
      renderItem={({item}) => (
        <ChatRow
          chat={item}
          project={projects.find(p => p.id === item.project_id)}
          showProject
          selected={item.id === selected}
          onPress={() => open(item)}
          onChanged={load}
        />
      )}
    />
  );
}
