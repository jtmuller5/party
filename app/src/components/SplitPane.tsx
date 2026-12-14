import React, {useEffect, useMemo, useRef, useState} from 'react';
import {Animated, PanResponder, View} from 'react-native';

import {useTheme} from '../theme';

/** Where the list comes to rest when the handle is let go: carried on a little by the flick. */
export const restsOpen = (at: number, vx: number, full: number) => at + vx * 160 > full / 2;

const HANDLE_H = 112;
const HANDLE_W = 22;

/**
 * A list beside a page, with a handle on the line between them (2026-12-13, after the
 * Claude app on the Fold). Dragging it left slides the page over the list and gives the
 * page the room as it goes; let go, it rests open or folded away, whichever is nearer. A
 * tap on it does the other one. Folded, the handle waits at the page's left edge.
 *
 * The list stays mounted while folded, so it comes back where it was scrolled to and is
 * there from the first pixel of a drag. [list] null: the page alone, no handle. [locked]:
 * the list stays open (there is no page to give the room to).
 */
export function SplitPane({
  list,
  listWidth,
  open,
  locked,
  onOpenChange,
  children,
}: {
  list: React.ReactElement | null;
  listWidth: number;
  open: boolean;
  locked?: boolean;
  onOpenChange: (open: boolean) => void;
  children: React.ReactNode;
}) {
  const t = useTheme();
  const shown = !!list && (open || !!locked);
  const target = shown ? listWidth : 0;
  // A width, so the page reflows as it goes: not something the native driver can do.
  const width = useRef(new Animated.Value(target)).current;
  const [dragging, setDragging] = useState(false);

  const rest = (to: number) => Animated.timing(width, {toValue: to, duration: 180, useNativeDriver: false}).start();
  const latest = useRef({open, onOpenChange, rest});
  latest.current = {open, onOpenChange, rest};

  // Folded or opened from elsewhere (the header's button) slides; a list that comes or goes
  // with the destination is just there.
  // Keyed on whether there is a list, not on the element: that is new on every render, and
  // one in the middle of a drag would pull the handle out from under the finger.
  const hasList = !!list;
  const hadList = useRef(hasList);
  useEffect(() => {
    if (hadList.current === hasList) latest.current.rest(target);
    else width.setValue(target);
    hadList.current = hasList;
  }, [target, hasList, width]);

  const pan = useMemo(() => {
    let from = 0;
    let movedAt = 0;
    const at = (dx: number) => Math.max(0, Math.min(listWidth, from + dx));
    const end = (toOpen: boolean) => {
      setDragging(false);
      // Also when it ends where it began: nothing changes then, and it has to slide back.
      latest.current.rest(toOpen ? listWidth : 0);
      if (toOpen !== latest.current.open) latest.current.onOpenChange(toOpen);
    };
    return PanResponder.create({
      onStartShouldSetPanResponder: () => true,
      onMoveShouldSetPanResponder: () => true,
      onPanResponderTerminationRequest: () => false,
      onPanResponderGrant: () => {
        from = latest.current.open ? listWidth : 0;
        width.stopAnimation(v => (from = v));
        setDragging(true);
      },
      onPanResponderMove: (_, g) => {
        movedAt = Date.now();
        width.setValue(at(g.dx));
      },
      onPanResponderRelease: (_, g) => {
        const tap = Math.abs(g.dx) < 6 && Math.abs(g.dy) < 6;
        // The speed is the last move's, however long ago: held still before letting go is no flick.
        const vx = Date.now() - movedAt < 100 ? g.vx : 0;
        end(tap ? !latest.current.open : restsOpen(at(g.dx), vx, listWidth));
      },
      onPanResponderTerminate: () => end(latest.current.open),
    });
  }, [listWidth, width]);

  return (
    <View style={{flex: 1, flexDirection: 'row'}}>
      <Animated.View
        style={{width, overflow: 'hidden'}}
        accessibilityElementsHidden={!shown}
        importantForAccessibility={shown ? 'auto' : 'no-hide-descendants'}>
        <View style={{width: listWidth, flex: 1, borderLeftWidth: 1, borderColor: t.line, backgroundColor: t.surface}}>{list}</View>
      </Animated.View>
      <View style={{flex: 1, borderLeftWidth: 1, borderColor: t.line}}>{children}</View>
      {list && !locked && (
        <Animated.View pointerEvents="box-none" style={{position: 'absolute', top: 0, bottom: 0, left: width, justifyContent: 'center'}}>
          <View
            {...pan.panHandlers}
            accessible
            accessibilityRole="button"
            accessibilityLabel="Resize the list"
            accessibilityHint="Drag or tap to fold the list away or bring it back"
            accessibilityState={{expanded: open}}
            accessibilityActions={[{name: 'activate'}]}
            onAccessibilityAction={() => onOpenChange(!open)}
            hitSlop={{left: 14}}
            style={{width: HANDLE_W, height: HANDLE_H, justifyContent: 'center', paddingLeft: 3}}>
            <View
              style={{
                width: dragging ? 7 : 4,
                height: dragging ? 48 : 40,
                borderRadius: 4,
                backgroundColor: dragging ? t.text : t.muted,
                opacity: dragging ? 1 : 0.6,
              }}
            />
          </View>
        </Animated.View>
      )}
    </View>
  );
}
