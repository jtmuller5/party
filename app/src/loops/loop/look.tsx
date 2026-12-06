import React from 'react';
import {Pressable, Text, View} from 'react-native';
import {Check} from 'lucide-react-native';

import {LoopDetail} from '../../api/loops';
import {COLORS, ICONS, LoopAvatar} from '../LoopAvatar';
import {useTheme} from '../../theme';
import {Button, Heading, Note} from './form';
import {SettingPage} from './pages';
import {LoopStore, useLoopState} from './store';

/**
 * THE LOOP'S AVATAR on the loop list (2026-11-21: "set the logo and color for that
 * loop, and then we'll use that in an avatar on the loop list page"). An icon and a
 * colour, each saved as it is tapped. Unset, the loop shows its project's look.
 */
export const lookSummary = (l: LoopDetail) =>
  l.icon_own || l.color_own ? 'Its own icon and colour' : l.icon || l.color ? "The project's" : 'Default';

export function LookPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const {saving} = useLoopState(store);
  return (
    <SettingPage store={store} title="Icon and colour">
      {l => (
        <>
          <View style={{alignItems: 'center', marginVertical: 8}}>
            <LoopAvatar icon={l.icon} color={l.color} size={72} />
            <Text style={{color: t.muted, marginTop: 8}}>{lookSummary(l)}</Text>
          </View>
          <Heading text="Colour" />
          <View style={{flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -4}}>
            {COLORS.map(c => {
              const on = l.color === c.hex;
              return (
                <Pressable
                  key={c.hex}
                  accessibilityRole="button"
                  accessibilityLabel={c.name}
                  accessibilityState={{selected: on}}
                  disabled={saving}
                  onPress={() => store.save({color: c.hex})}
                  style={{
                    width: 40,
                    height: 40,
                    margin: 4,
                    borderRadius: 20,
                    backgroundColor: c.hex,
                    alignItems: 'center',
                    justifyContent: 'center',
                    borderWidth: on ? 3 : 0,
                    borderColor: t.text,
                  }}>
                  {on && <Check color="#ffffff" size={18} strokeWidth={3} />}
                </Pressable>
              );
            })}
          </View>
          <Heading text="Icon" />
          <View style={{flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -4}}>
            {Object.entries(ICONS).map(([name, Icon]) => {
              const on = l.icon === name;
              return (
                <Pressable
                  key={name}
                  accessibilityRole="button"
                  accessibilityLabel={`Icon ${name}`}
                  accessibilityState={{selected: on}}
                  disabled={saving}
                  onPress={() => store.save({icon: name})}
                  style={{
                    width: 48,
                    height: 48,
                    margin: 4,
                    borderRadius: 12,
                    alignItems: 'center',
                    justifyContent: 'center',
                    backgroundColor: on ? (l.color || t.accent) + '2e' : t.surfaceHigh,
                    borderWidth: on ? 2 : 0,
                    borderColor: l.color || t.accent,
                  }}>
                  <Icon color={on ? l.color || t.accent : t.muted} size={22} />
                </Pressable>
              );
            })}
          </View>
          {!!l.project_id && (l.icon_own || l.color_own) ? (
            <View style={{marginTop: 16, alignItems: 'flex-start'}}>
              <Button
                label="Use the project's"
                kind="outline"
                disabled={saving}
                onPress={() => store.save({icon: '', color: ''})}
              />
              <Note text="Goes back to the icon and colour the project has." />
            </View>
          ) : null}
        </>
      )}
    </SettingPage>
  );
}
