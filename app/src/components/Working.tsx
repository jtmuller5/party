import React from 'react';
import {ActivityIndicator} from 'react-native';

import {useTheme} from '../theme';

/** THE SPINNER OF A ROW with agents at work now: a chat, a party or a competition. */
export function Working({gap = 0}: {/** Space before it. */ gap?: number}) {
  const t = useTheme();
  return <ActivityIndicator accessibilityLabel="Working" size={12} color={t.accent} style={{width: 12, marginLeft: gap}} />;
}
