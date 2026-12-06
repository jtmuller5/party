import {Platform, Vibration} from 'react-native';

/**
 * A short tick when a long press opens something (2026-12-06), so the hand knows it
 * worked before the sheet slides up. Android only: the Mac has nothing to vibrate.
 */
export function longPressTick() {
  if (Platform.OS === 'android') Vibration.vibrate(18);
}

/** [fn], with the tick first: for an onLongPress. */
export const withTick =
  <A extends unknown[]>(fn: (...args: A) => void) =>
  (...args: A) => {
    longPressTick();
    fn(...args);
  };
