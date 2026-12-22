import {NativeModules} from 'react-native';

import type {Connection} from './api/client';
import type {Project} from './api/types';

/**
 * THE HOME SCREEN WIDGET (Android: android/.../widget/). It runs without this JavaScript,
 * so it fetches the projects and sends by itself; the app only tells it which server to
 * use and when the list has changed. Elsewhere there is no module and this does nothing.
 */
type Native = {
  connect: (url: string | null, token: string | null) => void;
  refresh: () => void;
  pin: (which: 'projects' | 'new') => Promise<boolean>;
};
const native = (): Native | undefined => NativeModules.PartyWidget;

export const hasWidget = () => !!native();

/** The server the app is on; the demo has none. */
export function widgetConnection(c: Connection | null) {
  shown = '';
  if (c && !c.demo) native()?.connect(c.url, c.token);
  else native()?.connect(null, null);
}

let shown = '';

/** Called with every poll: only a change in what the widget draws reaches it. */
export function widgetProjects(projects: Project[]) {
  if (!native()) return;
  const now = JSON.stringify(projects.map(p => [p.id, p.name, p.color, p.icon, p.pinned, p.archived, p.missing]));
  if (now === shown) return;
  shown = now;
  native()!.refresh();
}

/** The launcher's "Add to home screen" prompt; false when it cannot show one. */
export const pinWidget = async (which: 'projects' | 'new') => (await native()?.pin(which)) ?? false;
