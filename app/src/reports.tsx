import React, {useMemo} from 'react';
import {detectionSupported, ReportProvider, useReportConfig} from 'reportkit';

import {call, useConnection} from './api/client';
import {useSafeAreaInsets} from './safeArea';
import {useTheme} from './theme';

/**
 * SCREENSHOT REPORTS: a screenshot of Party opens a sheet asking what should change, and an
 * agent in the project whose .party/project.yaml says `report_client: party` makes the change.
 * How is in the reportkit package. The reports token comes from the server the app is signed
 * in to (`GET /reports/config`); a server without one leaves reports off.
 */
export function Reports({children}: {children: React.ReactNode}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const conn = useConnection();
  const source = useMemo(() => {
    if (!conn || conn.demo || !detectionSupported()) return null;
    return async () => {
      const {token} = await call<{token: string}>('GET', '/reports/config', undefined, conn);
      return {url: conn.url, token};
    };
  }, [conn]);
  const config = useReportConfig(source, {client: 'party', context: () => ({app: 'Party'})});
  return (
    <ReportProvider
      config={config}
      bottomInset={insets.bottom}
      theme={{bg: t.surface, surface: t.surfaceHigh, text: t.text, muted: t.muted, accent: t.accent, onAccent: t.onAccent, error: t.error, line: t.line}}>
      {children}
    </ReportProvider>
  );
}
