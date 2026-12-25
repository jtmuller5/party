import React, {useEffect, useMemo, useRef, useState} from 'react';
import {AccessibilityInfo, Animated, Easing, Platform, useWindowDimensions, View} from 'react-native';

/**
 * CONFETTI over the whole app (2026-12-25: "when you throw a party lets also show
 * confetti"): two bursts from the lower corners that rise, spread and flutter down. Touches
 * go through it. None where the phone asks for less motion. No library: every piece follows
 * one Animated value, on the native driver.
 */
let burst: (() => void) | null = null;

export const throwConfetti = () => burst?.();

const COLORS = ['#ff5d73', '#ffb52e', '#ffe45c', '#3ddc97', '#4aa8ff', '#a97bff', '#ff8ad8'];
const PIECES = 90;
const LASTS = 3600;

export function ConfettiHost() {
  const [round, setRound] = useState(0);
  useEffect(() => {
    burst = () => {
      AccessibilityInfo.isReduceMotionEnabled()
        .catch(() => false)
        .then(still => {
          if (!still) setRound(Date.now());
        });
    };
    return () => {
      burst = null;
    };
  }, []);
  return round ? <Burst key={round} onEnd={() => setRound(0)} /> : null;
}

const between = (from: number, to: number) => from + Math.random() * (to - from);

function Burst({onEnd}: {onEnd: () => void}) {
  const {width, height} = useWindowDimensions();
  const v = useRef(new Animated.Value(0)).current;
  const end = useRef(onEnd);
  end.current = onEnd;
  useEffect(() => {
    const run = Animated.timing(v, {toValue: 1, duration: LASTS, easing: Easing.linear, useNativeDriver: Platform.OS !== 'macos'});
    run.start(({finished}) => finished && end.current());
    return () => run.stop();
  }, [v]);
  // Once per burst: a fold or a turn of the phone does not deal the pieces again.
  const pieces = useMemo(
    () =>
      Array.from({length: PIECES}, (_, i) => {
        const left = i % 2 === 0;
        const x0 = left ? 0 : width;
        const top = height * between(0.05, 0.5);
        const across = (left ? 1 : -1) * width * between(0.05, 0.85);
        const start = between(0, 0.08);
        const peak = start + between(0.16, 0.26);
        const sway = between(-40, 40);
        const size = between(6, 11);
        // Fast up and slowing, then falling: the curve of a throw in a few straight pieces.
        const up = (part: number) => start + (peak - start) * part;
        return {
          color: COLORS[i % COLORS.length],
          size,
          tall: i % 3 === 0 ? size : size * 1.8,
          round: i % 3 === 0,
          move: {
            opacity: v.interpolate({inputRange: [0, start + 0.001, 0.85, 1], outputRange: [0, 1, 1, 0]}),
            transform: [
              {translateX: v.interpolate({inputRange: [start, up(0.5), peak, (peak + 1) / 2, 1], outputRange: [x0, x0 + across * 0.65, x0 + across * 0.9, x0 + across + sway, x0 + across - sway], extrapolate: 'clamp'})},
              {translateY: v.interpolate({inputRange: [start, up(0.5), peak, peak + 0.12, 1], outputRange: [height * 0.85, height * 0.85 - (height * 0.85 - top) * 0.75, top, top + height * 0.06, top + height * between(0.75, 1.1)], extrapolate: 'clamp'})},
              {rotate: v.interpolate({inputRange: [0, 1], outputRange: ['0deg', `${between(-900, 900)}deg`]})},
              {rotateX: v.interpolate({inputRange: [0, 1], outputRange: ['0deg', `${between(720, 2200)}deg`]})},
            ],
          },
        };
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [v],
  );
  return (
    <View testID="confetti" pointerEvents="none" accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={{position: 'absolute', left: 0, right: 0, top: 0, bottom: 0, overflow: 'hidden', zIndex: 100, elevation: 100}}>
      {pieces.map((p, i) => (
        <Animated.View key={i} style={[{position: 'absolute', left: 0, top: 0, width: p.size, height: p.tall, borderRadius: p.round ? p.size : 2, backgroundColor: p.color}, p.move]} />
      ))}
    </View>
  );
}
