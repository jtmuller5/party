import React from 'react';
import {ActivityIndicator, Pressable, Text, View} from 'react-native';
import {ExternalLink, MessageSquare, Terminal} from 'lucide-react-native';

import {useTheme} from '../theme';
import {ago} from '../units/stats';

/** Where a tap on a session takes you: a chat in Party, its Remote Control page, or nowhere. */
export type Opens = 'here' | 'link' | 'none';

const OPENS = {
  here: {icon: MessageSquare, label: 'Reply here'},
  link: {icon: ExternalLink, label: 'Opens in Remote Control'},
  none: {icon: Terminal, label: 'In a terminal only'},
};

/**
 * ONE CLAUDE CODE SESSION IN A PROJECT, whoever started it: a chat begun in Party or a
 * session begun in a terminal or Remote Control. Its state (working, waiting on you, an
 * error, idle), its name, the last thing said, when, and an icon for where a tap goes.
 */
export function SessionLine({
  label,
  title,
  sub,
  state,
  at,
  opens,
  onPress,
  onLongPress,
  selected,
}: {
  label: string;
  title: string;
  sub?: string;
  state: 'working' | 'needs_you' | 'error' | 'idle';
  at: number;
  opens: Opens;
  onPress: () => void;
  onLongPress?: () => void;
  /** The one the page beside the list shows (the wide layout). */
  selected?: boolean;
}) {
  const t = useTheme();
  const Icon = OPENS[opens].icon;
  const tint = state === 'needs_you' ? t.warn : state === 'error' ? t.error : t.faint;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      onLongPress={onLongPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 4,
        paddingVertical: 8,
        borderRadius: 8,
        backgroundColor: pressed || selected ? t.surfaceHigh : 'transparent',
      })}>
      {state === 'working' ? (
        <ActivityIndicator accessibilityLabel="Working" size={12} color={t.accent} style={{width: 12}} />
      ) : (
        <View
          accessibilityLabel={state === 'needs_you' ? 'Waiting on you' : state}
          style={{width: 10, height: 10, marginHorizontal: 1, borderRadius: 5, backgroundColor: tint}}
        />
      )}
      <View style={{flex: 1, marginLeft: 10}}>
        <Text numberOfLines={1} style={{color: t.text, fontSize: 14, fontWeight: '600'}}>
          {title}
        </Text>
        {!!sub && (
          <Text numberOfLines={1} style={{color: state === 'idle' || state === 'working' ? t.muted : tint, fontSize: 12, marginTop: 1}}>
            {sub}
          </Text>
        )}
      </View>
      <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginLeft: 6}}>
        {ago(at)}
      </Text>
      <View accessibilityLabel={OPENS[opens].label} style={{marginLeft: 8}}>
        <Icon color={opens === 'none' ? t.faint : t.muted} size={15} strokeWidth={2} />
      </View>
    </Pressable>
  );
}
