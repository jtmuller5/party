import React from 'react';
import {Pressable, ScrollView, Text} from 'react-native';

import type {PartyAgent} from '../api/parties';
import {useTheme} from '../theme';
import {lookOf, RoleFace} from './pieces';

/** What is being typed after the last @, or null when no name is. */
export function mentionAt(text: string): string | null {
  return /(?:^|[\s(])@([\p{L}\d'’ -]{0,24})$/u.exec(text)?.[1] ?? null;
}

type Person = Pick<PartyAgent, 'name' | 'roster_id' | 'look'> & {role: PartyAgent['role'] | 'coordinator'};

/** Whom the words typed so far could be tagging. */
export function mentioned(text: string, agents: PartyAgent[]): Person[] {
  const typed = mentionAt(text)?.toLowerCase();
  if (typed === undefined) return [];
  const people: Person[] = [...agents.filter(a => a.roster_id), ...agents.filter(a => !a.roster_id), {name: 'Coordinator', role: 'coordinator'}];
  return people.filter(p => p.name.toLowerCase().startsWith(typed));
}

/** Names to tag, shown over the keyboard while one is being typed. */
export function MentionBar({text, onChange, agents}: {text: string; onChange: (text: string) => void; agents: PartyAgent[]}) {
  const t = useTheme();
  const people = mentioned(text, agents);
  if (!people.length) return null;
  const pick = (name: string) => onChange(`${text.slice(0, text.length - (mentionAt(text)?.length ?? 0))}${name} `);
  return (
    <ScrollView horizontal keyboardShouldPersistTaps="always" showsHorizontalScrollIndicator={false} style={{flexGrow: 0}} contentContainerStyle={{gap: 8, paddingVertical: 8}}>
      {people.map(p => (
        <Pressable
          key={p.name}
          accessibilityRole="button"
          accessibilityLabel={`Tag ${p.name}`}
          onPress={() => pick(p.name)}
          style={{flexDirection: 'row', alignItems: 'center', gap: 6, maxWidth: 200, paddingLeft: 6, paddingRight: 12, paddingVertical: 5, borderRadius: 18, backgroundColor: t.surfaceHigh}}>
          <RoleFace role={p.role} look={lookOf(p)} size={24} />
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.text, fontSize: 14, fontWeight: '600'}}>
            {p.name}
          </Text>
        </Pressable>
      ))}
    </ScrollView>
  );
}
