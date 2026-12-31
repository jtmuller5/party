import React from 'react';
import {Pressable, Text, View} from 'react-native';
import type {LucideIcon} from 'lucide-react-native';

import {useTheme} from '../theme';

export type Tab<K extends string> = {key: K; label: string; icon: LucideIcon; badge?: number};

/**
 * THE BOTTOM BAR (2026-12-06): the phone's places, Parties, Projects, Agents, Competitions and Settings,
 * one tap each. The wide layout has the same places on its rail instead. The space for
 * the phone's own navigation bar below it is App.tsx's, as under every screen.
 */
export function TabBar<K extends string>({tabs, active, onPick}: {tabs: Tab<K>[]; active: K; onPick: (k: K) => void}) {
  const t = useTheme();
  return (
    <View
      accessibilityRole="tablist"
      style={{flexDirection: 'row', borderTopWidth: 1, borderColor: t.line, backgroundColor: t.surface}}>
      {tabs.map(tab => {
        const on = tab.key === active;
        const Icon = tab.icon;
        return (
          <Pressable
            key={tab.key}
            accessibilityRole="tab"
            accessibilityLabel={tab.label}
            accessibilityState={{selected: on}}
            onPress={() => onPick(tab.key)}
            style={{flex: 1, alignItems: 'center', paddingTop: 8, paddingBottom: 6}}>
            {/* Remade when it is chosen: Android drops the round corners of a view whose background arrives later. */}
            <View key={String(on)} style={{paddingHorizontal: 18, paddingVertical: 4, borderRadius: 16, backgroundColor: on ? t.accentSoft : 'transparent'}}>
              <Icon color={on ? t.accent : t.muted} size={22} strokeWidth={2} />
              {!!tab.badge && (
                <View
                  style={{position: 'absolute', top: 0, right: 8, minWidth: 16, height: 16, borderRadius: 8, paddingHorizontal: 3, alignItems: 'center', justifyContent: 'center', backgroundColor: '#f08a24'}}>
                  <Text numberOfLines={1} style={{color: '#fff', fontSize: 10, fontWeight: '800'}}>
                    {tab.badge > 99 ? '99+' : tab.badge}
                  </Text>
                </View>
              )}
            </View>
            <Text numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75} style={{color: on ? t.text : t.muted, fontSize: 12, fontWeight: on ? '700' : '500', marginTop: 2}}>
              {tab.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}
