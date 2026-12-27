import React from 'react';
import {StyleSheet} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

import App from '../App';
import {saveConnection} from '../src/api/client';
import {resetMock} from '../src/api/mock';
import {resetSession} from '../src/prefs';
import {resetData} from '../src/store';

export type R = ReactTestRenderer.ReactTestRenderer;
type Node = ReactTestRenderer.ReactTestInstance;

/** Let the demo server's 120 ms delay and the promises behind it run. */
export async function settle(rounds = 6) {
  for (let i = 0; i < rounds; i++) {
    await ReactTestRenderer.act(async () => {
      jest.advanceTimersByTime(150);
      await Promise.resolve();
      await Promise.resolve();
    });
  }
}

/** The app, opened. It opens on the parties; most tests are about the projects, so go there. */
export async function startApp(demo = true, tab: string | null = 'Projects'): Promise<R> {
  let r!: R;
  await ReactTestRenderer.act(async () => {
    resetMock();
    resetData();
    resetSession();
    await saveConnection(demo ? {url: '', token: '', demo: true} : null);
  });
  await ReactTestRenderer.act(async () => {
    r = ReactTestRenderer.create(<App />);
  });
  await settle();
  if (demo && tab) await press(r, tab);
  return r;
}

/** Every string drawn, joined: what a person would read. */
export const texts = (r: R | Node) => {
  const root = 'root' in r ? r.root : r;
  return root
    .findAll(n => (n.type as unknown) === 'Text')
    .flatMap(n => n.children.filter(c => typeof c === 'string'))
    .join('|');
};

/** Press the control a screen reader would call [label]: the last one, the top page. */
export async function press(r: R, label: string | RegExp, prop: 'onPress' | 'onLongPress' = 'onPress') {
  const all = r.root.findAll(
    n =>
      (typeof label === 'string' ? n.props.accessibilityLabel === label : label.test(n.props.accessibilityLabel ?? '')) &&
      typeof n.props[prop] === 'function',
  );
  if (!all.length) throw new Error(`nothing labelled ${label}`);
  // Not awaited: a handler that waits on the (fake-timed) server would never finish.
  await ReactTestRenderer.act(async () => {
    all[all.length - 1].props[prop]();
  });
  await settle(3);
}

export async function type(r: R, label: string, value: string) {
  const all = r.root.findAll(n => n.props.accessibilityLabel === label && typeof n.props.onChangeText === 'function');
  if (!all.length) throw new Error(`no field labelled ${label}`);
  await ReactTestRenderer.act(async () => all[all.length - 1].props.onChangeText(value));
}

/** Give every view that measures itself a size, as a phone of [width] would. */
export async function layout(r: R, width: number, height = 760) {
  const all = r.root.findAll(n => typeof n.type === 'string' && typeof n.props.onLayout === 'function');
  await ReactTestRenderer.act(async () => {
    for (const n of all) n.props.onLayout({persist: () => {}, nativeEvent: {layout: {x: 0, y: 0, width, height}}});
  });
}

/**
 * NOTHING OVERFLOWS, as far as a renderer without layout can tell: a Text that sits
 * directly in a row must be told how to end (numberOfLines), or a long name at a large
 * font pushes the row off the screen. Returns the offenders, by their text.
 */
export function unboundedRowTexts(r: R): string[] {
  const bad: string[] = [];
  for (const n of r.root.findAll(x => (x.type as unknown) === 'Text')) {
    let p: Node | null = n.parent;
    while (p && typeof p.type !== 'string') p = p.parent;
    if (!p || (p.type as unknown) === 'Text') continue;
    const style = StyleSheet.flatten(p.props.style) ?? {};
    // A wrapping row (Markdown's paragraphs) wraps its words; a Text given the row's
    // space (flex) wraps inside it.
    if (style.flexDirection !== 'row' || style.flexWrap === 'wrap') continue;
    const own = StyleSheet.flatten(n.props.style) ?? {};
    if ((own.flex ?? 0) > 0 || (own.flexShrink ?? 0) > 0) continue;
    if (n.props.numberOfLines == null) {
      bad.push(n.findAll(() => true).flatMap(x => x.children).filter(c => typeof c === 'string').join('') || '(nested)');
    }
  }
  return bad;
}
