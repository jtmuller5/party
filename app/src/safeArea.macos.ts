import React from 'react';

/**
 * The Mac's safe area: the window's title bar, which the app is drawn under (AppDelegate
 * .swift: drawn below it, every click landed a title bar's height off). Headers and the
 * rail pad their tops by it. See safeArea.ts. (A .ts file, not .tsx: Metro tries every
 * `.ts` name before any `.tsx`, so safeArea.ts would win over a .macos.tsx.)
 */
const TITLE_BAR = {top: 28, right: 0, bottom: 0, left: 0};

export function SafeAreaProvider({children}: {children: React.ReactNode}) {
  return children as React.ReactElement;
}

export function useSafeAreaInsets() {
  return TITLE_BAR;
}
