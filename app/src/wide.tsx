import {createContext, useContext} from 'react';
import {useWindowDimensions} from 'react-native';

/**
 * TWO LAYOUTS (2026-12-04, after the Claude app on the Fold): a phone-width window
 * shows one page at a time; a wide one (the Fold open, a tablet) shows a rail of
 * destinations, a list beside it that can be folded away, and the page on the right
 * (screens/WideShell.tsx). The switch follows the window's width, so folding the phone
 * goes back to the one-page layout.
 */
export const WIDE_MIN = 600;

export function useIsWide(): boolean {
  return useWindowDimensions().width >= WIDE_MIN;
}

/** The page pane of the wide layout: whether the list beside it shows, and a way to fold it. */
export type Pane = {listOpen: boolean; toggleList: () => void};

export const PaneContext = createContext<Pane | null>(null);

/** The page pane this screen is in, or null (the one-page layout, or the list pane). */
export const usePane = () => useContext(PaneContext);
