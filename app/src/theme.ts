import {useColorScheme} from 'react-native';

/**
 * Party's colours, light and dark, for every page but the Units screen (which is always
 * the stone floor, see units/). One accent: the blue of a squire's tunic.
 */
export type Theme = {
  dark: boolean;
  bg: string;
  surface: string;
  surfaceHigh: string;
  text: string;
  muted: string;
  faint: string;
  line: string;
  accent: string;
  accentSoft: string;
  onAccent: string;
  warn: string;
  warnSoft: string;
  error: string;
  ok: string;
  /** A loop's review runs (Loopland's purple), apart from its ordinary runs. */
  review: string;
  bubbleMine: string;
};

const light: Theme = {
  dark: false,
  bg: '#f6f6f4',
  surface: '#ffffff',
  surfaceHigh: '#eeeeea',
  text: '#18191c',
  muted: '#5c6068',
  faint: '#8d9099',
  line: '#dfe0dc',
  accent: '#2f5fae',
  accentSoft: '#dde6f6',
  onAccent: '#ffffff',
  warn: '#d9721b',
  warnSoft: '#fbe8d6',
  error: '#c4383d',
  ok: '#3a9a4a',
  review: '#7b5cc4',
  bubbleMine: '#dde6f6',
};

const dark: Theme = {
  dark: true,
  bg: '#111317',
  surface: '#181b21',
  surfaceHigh: '#232731',
  text: '#e9eaee',
  muted: '#a5aab5',
  faint: '#6f7480',
  line: '#2c303a',
  accent: '#7ea4ea',
  accentSoft: '#1f2b44',
  onAccent: '#0c1424',
  warn: '#f08a24',
  warnSoft: '#3a2614',
  error: '#ef6a6e',
  ok: '#5cc45c',
  review: '#a990e6',
  bubbleMine: '#1f2b44',
};

export function useTheme(): Theme {
  return useColorScheme() === 'dark' ? dark : light;
}
