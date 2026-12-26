import React from 'react';
import {Pressable, Text, View} from 'react-native';
import {Check, Pin} from 'lucide-react-native';

import {RosterAgent, roleLabel} from '../api/roster';
import {useTheme} from '../theme';
import {lookFrom} from './look';
import {RoleFace} from './pieces';

/** One of your own agents on a row: to tap, or with [picked] given, to tick. */
export function RosterRow({agent: a, onPress, picked, disabled, pinned}: {agent: RosterAgent; /** To the project it is picked for. */ pinned?: boolean; onPress: () => void; picked?: boolean; disabled?: boolean}) {
  const t = useTheme();
  const ticks = picked !== undefined;
  return (
    <Pressable
      accessibilityRole={ticks ? 'checkbox' : 'button'}
      accessibilityState={ticks ? {checked: picked, disabled} : {disabled}}
      accessibilityLabel={`${a.name}, ${roleLabel(a.role)}, level ${a.level}${pinned ? ', pinned' : ''}`}
      disabled={disabled}
      onPress={onPress}
      style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingHorizontal: 4, paddingVertical: 8, borderRadius: 10, opacity: disabled ? 0.5 : 1, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      <RoleFace role={a.role} look={lookFrom(a.id, a.look)} size={44} model={a.model || undefined} />
      <View style={{flex: 1, marginLeft: 12}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 16, fontWeight: '600'}}>
            {a.name}
          </Text>
          {pinned && <Pin color={t.muted} size={14} />}
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.accent, fontSize: 12, fontWeight: '700'}}>
            {`Lv ${a.level}`}
          </Text>
        </View>
        <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
          {[roleLabel(a.role), a.working ? 'working' : null, a.tags?.length ? a.tags.join(', ') : null, a.proposes ? 'proposes a change' : null, a.tags?.length ? null : a.prompt.replace(/\s+/g, ' ')].filter(Boolean).join(' · ')}
        </Text>
      </View>
      {ticks && (
        <View style={{width: 24, height: 24, marginLeft: 12, borderRadius: 7, borderWidth: picked ? 0 : 2, borderColor: t.line, backgroundColor: picked ? t.accent : 'transparent', alignItems: 'center', justifyContent: 'center'}}>
          {picked && <Check color={t.onAccent} size={17} strokeWidth={3} />}
        </View>
      )}
    </Pressable>
  );
}
