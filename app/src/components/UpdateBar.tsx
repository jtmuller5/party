import React from 'react';
import {View} from 'react-native';
import {Download} from 'lucide-react-native';
import {UpdateBar as Bar} from 'updatekit';

import {updater} from '../selfUpdate';
import {useTheme} from '../theme';

/**
 * "A new Party is ready": shown when the server has a newer build. It needs the person
 * (an install), so it is a bar rather than a subtitle; Later hides it until a newer one.
 * The bar is updatekit's, the same height from ready through downloading to installing.
 * [bottomInset]: the navigation bar's height, when nothing under the bar keeps clear of it
 * (the wide layout); without it the bar sat behind Android's navigation bar.
 */
export function UpdateBar({bottomInset = 0}: {bottomInset?: number}) {
  const t = useTheme();
  if (updater.useUpdate().offered == null) return null;
  return (
    <View style={{borderTopWidth: 1, borderTopColor: t.line}}>
      <Bar
        updater={updater}
        name="Party"
        later
        bottomInset={bottomInset}
        colors={{background: t.accentSoft, text: t.text, accent: t.accent, muted: t.muted, error: t.error}}
        icon={<Download color={t.accent} size={18} strokeWidth={2.25} />}
      />
    </View>
  );
}
