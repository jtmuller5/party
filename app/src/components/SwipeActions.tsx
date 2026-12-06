import React, {useMemo, useRef, useState} from 'react';
import {Animated, PanResponder, Platform, Pressable, Text, View} from 'react-native';
import type {LucideIcon} from 'lucide-react-native';

import {useTheme} from '../theme';

export type SwipeAction = {
  label: string;
  icon: LucideIcon;
  onPress: () => void;
  /** Red, and asks once more: the first tap turns it into "Sure?". */
  danger?: boolean;
};

const BUTTON_W = 72;
const native = Platform.OS !== 'macos'; // the native driver leaves the Mac's views stale

/**
 * SWIPE LEFT FOR ACTIONS (2026-12-06: "swiping left should show two icons to archive
 * and delete a chat"). The row slides over to uncover its buttons and stays open until a
 * button is tapped or the row is swiped back or tapped. Only a mostly sideways drag, so
 * the list still scrolls. Plain React Native, like the todos' swipe right.
 */
export function SwipeActions({actions, children}: {actions: SwipeAction[]; children: React.ReactNode}) {
  const t = useTheme();
  const width = BUTTON_W * actions.length;
  const x = useRef(new Animated.Value(0)).current;
  const at = useRef(0);
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState<string | null>(null);
  const to = (v: number) => {
    at.current = v;
    setOpen(v !== 0);
    if (v === 0) setSure(null);
    Animated.spring(x, {
      toValue: v,
      useNativeDriver: native,
      bounciness: 0,
    }).start();
  };
  const pan = useMemo(
    () =>
      PanResponder.create({
        // Leftward only while closed, so a swipe RIGHT on the same row reaches whatever
        // inside it uses one (For you's todos: hand to an agent). Open, either way closes.
        onMoveShouldSetPanResponderCapture: (_, g) =>
          (at.current === 0 ? g.dx < -12 : Math.abs(g.dx) > 12) && Math.abs(g.dx) > Math.abs(g.dy) * 1.5,
        onPanResponderTerminationRequest: () => false,
        onPanResponderMove: (_, g) => x.setValue(Math.max(-width * 1.2, Math.min(0, at.current + g.dx))),
        onPanResponderRelease: (_, g) => to(at.current + g.dx < -width / 2 || g.vx < -0.8 ? -width : 0),
        onPanResponderTerminate: () => to(at.current),
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [width],
  );
  return (
    <View
      accessibilityActions={actions.map(a => ({
        name: a.label,
        label: a.label,
      }))}
      onAccessibilityAction={e => actions.find(a => a.label === e.nativeEvent.actionName)?.onPress()}>
      <View
        style={{
          position: 'absolute',
          right: 0,
          top: 0,
          bottom: 0,
          width,
          flexDirection: 'row',
        }}>
        {actions.map(a => {
          const asking = sure === a.label;
          const Icon = a.icon;
          return (
            <Pressable
              key={a.label}
              accessibilityRole="button"
              accessibilityLabel={asking ? `${a.label}: tap again` : a.label}
              disabled={!open}
              onPress={() => {
                if (a.danger && !asking) {
                  setSure(a.label);
                  return;
                }
                to(0);
                a.onPress();
              }}
              style={{
                width: BUTTON_W,
                alignItems: 'center',
                justifyContent: 'center',
                backgroundColor: a.danger ? t.error : t.surfaceHigh,
              }}>
              <Icon color={a.danger ? '#fff' : t.text} size={20} />
              <Text
                numberOfLines={1}
                style={{
                  color: a.danger ? '#fff' : t.text,
                  fontSize: 11,
                  marginTop: 4,
                }}>
                {asking ? 'Sure?' : a.label}
              </Text>
            </Pressable>
          );
        })}
      </View>
      <Animated.View {...pan.panHandlers} style={{transform: [{translateX: x}], backgroundColor: t.bg}}>
        {children}
        {open && (
          <Pressable
            accessibilityLabel="Close actions"
            onPress={() => to(0)}
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              top: 0,
              bottom: 0,
            }}
          />
        )}
      </Animated.View>
    </View>
  );
}
