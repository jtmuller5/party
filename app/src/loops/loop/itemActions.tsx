import React, {useEffect, useState} from 'react';
import {ActivityIndicator, Alert, Pressable, Text, View} from 'react-native';
import {ChevronRight, Play, Zap} from 'lucide-react-native';

import {ago, errorText} from '../../api/loops';
import {ActionRun, ItemAction, LoopDb, loopsApi} from '../../api/loops';
import {useNav} from '../../nav';
import {useTheme} from '../../theme';
import {openLoopChat} from '../openChat';

/** What names an item to the server: its key fields, or every field with no key. */
export const itemMatch = (db: LoopDb, item: Record<string, unknown>) =>
  Object.fromEntries((db.key.length ? db.key : db.fields.map(f => f.name)).map(n => [n, item[n] ?? null]));

/**
 * ITEM ACTIONS in an item's sheet (2026-11-22: "Each action will be a self
 * contained set of files and instructions and the user will have the option to initiate
 * the action on any item in their database"). The loop's actions for this database, each
 * a button; starting one opens its chat (server/core/loop_actions.py). Below, what has
 * been run on this item, newest first, each opening its chat.
 */
export function ItemActions({
  loopId,
  db,
  item,
  title,
  actions,
  onStarted,
}: {
  loopId: string;
  db: LoopDb;
  item: Record<string, unknown>;
  title: string;
  actions: ItemAction[] | null;
  onStarted: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const [runs, setRuns] = useState<ActionRun[] | null>(null);
  const [starting, setStarting] = useState<string | null>(null);
  const match = itemMatch(db, item);
  const matchKey = JSON.stringify(match);

  useEffect(() => {
    loopsApi
      .actionRuns(loopId, db.name, JSON.parse(matchKey))
      .then(setRuns)
      .catch(() => setRuns([]));
  }, [loopId, db.name, matchKey]);

  const openChat = (chatId: string, chatTitle: string) =>
    openLoopChat(nav, chatId, chatTitle);

  const start = (a: ItemAction) =>
    Alert.alert(a.label, `Start "${a.label}" on ${title}?${a.description ? `\n\n${a.description}` : ''}`, [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Start',
        onPress: async () => {
          setStarting(a.name);
          try {
            const r = await loopsApi.runAction(loopId, a.name, db.name, match);
            onStarted();
            openChat(r.chat_id, `${a.label}: ${title}`);
          } catch (e) {
            Alert.alert(`Could not start ${a.label}`, errorText(e));
          } finally {
            setStarting(null);
          }
        },
      },
    ]);

  if (actions === null) return <ActivityIndicator color={t.accent} style={{margin: 12}} />;
  if (!actions.length && !runs?.length) {
    return (
      <Text style={{color: t.muted, fontSize: 13, paddingHorizontal: 16, paddingVertical: 8}}>
        No actions for this database yet. Ask the builder chat to make one (an action is a
        folder in the loop's actions/).
      </Text>
    );
  }
  return (
    <View style={{paddingHorizontal: 16, paddingTop: 8}}>
      {actions.map(a => (
        <Pressable
          key={a.name}
          accessibilityRole="button"
          accessibilityLabel={`Action ${a.label}`}
          disabled={!!starting}
          onPress={() => start(a)}
          style={({pressed}) => ({
            flexDirection: 'row',
            alignItems: 'center',
            padding: 12,
            marginBottom: 8,
            borderRadius: 12,
            backgroundColor: pressed ? t.surfaceHigh : t.surface,
            borderWidth: 1,
            borderColor: t.line,
          })}>
          {starting === a.name ? <ActivityIndicator color={t.accent} /> : <Zap color={t.accent} size={18} />}
          <View style={{flex: 1, marginLeft: 12}}>
            <Text style={{color: t.text, fontSize: 15, fontWeight: '600'}}>{a.label}</Text>
            {!!a.description && (
              <Text style={{color: t.muted, fontSize: 13, marginTop: 2}} numberOfLines={2}>
                {a.description}
              </Text>
            )}
          </View>
          <Play color={t.faint} size={16} />
        </Pressable>
      ))}
      {!!runs?.length && (
        <>
          <Text style={{color: t.muted, fontSize: 12, marginTop: 8, marginBottom: 2}}>Run on this item</Text>
          {runs.map(r => (
            <Pressable
              key={r.id}
              accessibilityRole="button"
              accessibilityLabel={`${r.label} run ${ago(r.created_at)}`}
              onPress={() => openChat(r.chat_id, `${r.label}: ${r.title}`)}
              style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 8}}>
              {r.busy ? <ActivityIndicator size="small" color={t.accent} /> : <Zap color={t.muted} size={15} />}
              <Text style={{flex: 1, marginLeft: 10, color: t.text, fontSize: 14}}>
                {r.label}
                <Text style={{color: t.muted}}>{` · ${r.busy ? 'working' : ago(r.created_at) || 'just now'}`}</Text>
              </Text>
              <ChevronRight color={t.faint} size={16} />
            </Pressable>
          ))}
        </>
      )}
    </View>
  );
}
