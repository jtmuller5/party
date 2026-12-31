import React from 'react';
import {Pressable, Text, View} from 'react-native';
import {PartyPopper} from 'lucide-react-native';

import {Party, partyState, partyWorking} from '../api/parties';
import {Working} from '../components/Working';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {partyColor} from './pieces';

/** One party in a list: its title, its state, and what it has come to. */
export function PartyRow({party: p, onPress, avatar}: {party: Party; onPress: () => void; avatar?: React.ReactNode}) {
  const t = useTheme();
  const state = partyState(p);
  const line = [
    avatar ? p.project_name : null,
    `${p.agents} ${p.agents === 1 ? 'agent' : 'agents'}`,
    p.flags ? `${p.flags} flagged` : null,
    ago(p.updated_at),
  ];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Party ${p.title}, ${state}`}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingVertical: 8, borderRadius: 10, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      {avatar ?? (
        <View style={{width: 34, height: 34, borderRadius: 10, alignItems: 'center', justifyContent: 'center', backgroundColor: t.accentSoft}}>
          <PartyPopper color={p.status === 'stopped' ? t.muted : partyColor(t, p)} size={18} strokeWidth={2.25} />
        </View>
      )}
      <View style={{flex: 1, marginLeft: 10}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '500'}}>
            {p.title}
          </Text>
          {partyWorking(p) && <Working gap={8} />}
          <Text numberOfLines={1} style={{flexShrink: 0, maxWidth: '45%', marginLeft: partyWorking(p) ? 6 : 8, fontSize: 12, fontWeight: '600', color: partyColor(t, p)}}>
            {state}
          </Text>
        </View>
        {!!p.headline && (
          <Text numberOfLines={2} style={{color: t.text, fontSize: 14, lineHeight: 19, marginTop: 2}}>
            {p.headline}
          </Text>
        )}
        <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
          {line.filter(Boolean).join(' · ')}
        </Text>
      </View>
    </Pressable>
  );
}
