import React from 'react';
import {ActivityIndicator, Pressable, Text, View} from 'react-native';
import {Download} from 'lucide-react-native';

import {dismissUpdate, installUpdate, useUpdate} from '../selfUpdate';
import {useTheme} from '../theme';

/**
 * "A new Party is ready": shown when the server has a newer build. It needs the person
 * (an install), so it is a bar rather than a subtitle; Later hides it until a newer one.
 * [bottomInset]: the navigation bar's height, when nothing under the bar keeps clear of it
 * (the wide layout); without it the bar sat behind Android's navigation bar.
 */
export function UpdateBar({bottomInset = 0}: {bottomInset?: number}) {
  const t = useTheme();
  const u = useUpdate();
  const offered = u.latest && (u.status === 'available' || u.status === 'downloading' || u.status === 'installing' || (u.status === 'error' && u.latest));
  if (!offered || !u.latest || u.dismissed === u.latest.build) return null;
  const busy = u.status === 'downloading' || u.status === 'installing';
  const label =
    u.status === 'downloading'
      ? `Downloading${u.progress != null ? ` ${Math.round(u.progress * 100)}%` : '…'}`
      : u.status === 'installing'
      ? 'Installing…'
      : u.status === 'error'
      ? `Update failed: ${u.error}`
      : `A new Party is ready${u.latest.version ? ` (${u.latest.version})` : ''}`;
  return (
    <View style={{borderTopWidth: 1, borderTopColor: t.line, backgroundColor: t.accentSoft, paddingBottom: bottomInset}}>
      <View style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12, paddingVertical: 8}}>
        {busy ? <ActivityIndicator size="small" color={t.accent} /> : <Download color={t.accent} size={18} strokeWidth={2.25} />}
        <Text numberOfLines={2} style={{flex: 1, marginLeft: 8, color: u.status === 'error' ? t.error : t.text, fontSize: 14}}>
          {label}
        </Text>
        {!busy && (
          <Pressable accessibilityRole="button" accessibilityLabel="Later" hitSlop={8} onPress={dismissUpdate} style={{paddingHorizontal: 10, paddingVertical: 4}}>
            <Text style={{color: t.muted, fontWeight: '600'}}>Later</Text>
          </Pressable>
        )}
        {!busy && (
          <Pressable accessibilityRole="button" accessibilityLabel="Update" hitSlop={8} onPress={installUpdate} style={{paddingHorizontal: 10, paddingVertical: 4}}>
            <Text style={{color: t.accent, fontWeight: '700'}}>{u.status === 'error' ? 'Try again' : 'Update'}</Text>
          </Pressable>
        )}
      </View>
      {u.status === 'downloading' && u.progress != null && (
        <View style={{height: 3, backgroundColor: t.line}}>
          <View style={{height: 3, width: `${u.progress * 100}%`, backgroundColor: t.accent}} />
        </View>
      )}
    </View>
  );
}
