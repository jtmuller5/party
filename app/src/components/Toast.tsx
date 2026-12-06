import React, {useEffect, useRef, useState} from 'react';
import {Animated, Platform, Text} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';

/**
 * A one-line note at the bottom of the screen for a few seconds ("Copied", "New chats
 * now open in Party", an error): Android's snackbar, without a library.
 */
let showFn: ((text: string) => void) | null = null;

export function toast(text: string) {
  showFn?.(text);
}

export function ToastHost({bottom = 72}: {bottom?: number}) {
  const insets = useSafeAreaInsets();
  const [text, setText] = useState<string | null>(null);
  const opacity = useRef(new Animated.Value(0)).current;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    showFn = (t: string) => {
      setText(t);
      Animated.timing(opacity, {toValue: 1, duration: 150, useNativeDriver: Platform.OS !== 'macos'}).start();
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        Animated.timing(opacity, {toValue: 0, duration: 200, useNativeDriver: Platform.OS !== 'macos'}).start(() => setText(null));
      }, 3200);
    };
    return () => {
      showFn = null;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [opacity]);

  if (!text) return null;
  return (
    <Animated.View
      pointerEvents="none"
      style={{
        position: 'absolute',
        left: 16,
        right: 16,
        bottom: bottom + insets.bottom,
        opacity,
        backgroundColor: '#2a2d34',
        borderRadius: 10,
        paddingHorizontal: 14,
        paddingVertical: 11,
        elevation: 6,
      }}>
      <Text numberOfLines={3} style={{color: '#f2f3f5', fontSize: 14}}>
        {text}
      </Text>
    </Animated.View>
  );
}
