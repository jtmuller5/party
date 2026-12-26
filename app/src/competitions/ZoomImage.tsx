import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {
  Animated,
  FlatList,
  Image,
  PanResponder,
  Platform,
  Text,
  View,
  ViewToken,
  useWindowDimensions,
} from 'react-native';
import {ChevronLeft, ChevronRight, ImageOff} from 'lucide-react-native';

import {useConnection} from '../api/client';
import {evidenceUri} from '../api/competitions';
import {Header, IconAction} from '../components/ui';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';

/**
 * THE FULL-SCREEN IMAGE VIEWER (2026-12-06: "I can't pan or zoom on these images"): pinch
 * to zoom up to 8×, drag to pan while zoomed, double-tap to zoom in and back out, and swipe
 * left and right through the images of the grid it was opened from ("n / total" in the app
 * bar). An image opens fitted, so a wide strip fits the screen's width.
 *
 * Built on React Native's own PanResponder and Animated (the app has no gesture library,
 * and one would need native builds on the phone and the Mac). The arithmetic is below, apart
 * from the views, so it can be tested.
 */

export const MAX_SCALE = 8;
export const DOUBLE_TAP_SCALE = 2.5;
const DOUBLE_TAP_MS = 300;
const TAP_SLOP = 10;

type Size = {width: number; height: number};
type Pt = {x: number; y: number};

/** The image's size on screen at scale 1: contained in the box, aspect kept. */
export function fitted(image: Size | null, box: Size): Size {
  if (!image || !image.width || !image.height) return box;
  const k = Math.min(box.width / image.width, box.height / image.height);
  return {width: image.width * k, height: image.height * k};
}

/** Keep the zoomed image covering what it can: no panning past its edges. */
export function clampPan(t: Pt, scale: number, shown: Size, box: Size): Pt {
  const mx = Math.max(0, (shown.width * scale - box.width) / 2);
  const my = Math.max(0, (shown.height * scale - box.height) / 2);
  // `+ 0` turns -0 into 0.
  return {x: Math.max(-mx, Math.min(mx, t.x)) + 0, y: Math.max(-my, Math.min(my, t.y)) + 0};
}

export const clampScale = (s: number) => Math.max(1, Math.min(MAX_SCALE, s));

/**
 * Zoom about a point: the spot of the image under `from` (at scale s0, pan t0) ends up
 * under `to` at scale s1. Points are relative to the box's centre.
 */
export function zoomAbout(from: Pt, to: Pt, s0: number, t0: Pt, s1: number): Pt {
  const qx = (from.x - t0.x) / s0;
  const qy = (from.y - t0.y) / s0;
  return {x: to.x - qx * s1, y: to.y - qy * s1};
}

/** Where a double tap goes: from fitted, in (enough for a wide strip to fill the height);
 * from zoomed, back out. */
export function doubleTapScale(scale: number, shown: Size, box: Size): number {
  if (scale > 1.01) return 1;
  const fill = shown.height > 0 ? box.height / shown.height : 1;
  return clampScale(Math.max(DOUBLE_TAP_SCALE, Math.min(fill, MAX_SCALE)));
}

const dist = (a: {pageX: number; pageY: number}, b: {pageX: number; pageY: number}) =>
  Math.hypot(a.pageX - b.pageX, a.pageY - b.pageY);

/** One image that zooms and pans in a box of `box` size. */
export function ZoomImage({
  source,
  box,
  onZoomed,
  label,
}: {
  source: {uri: string; headers?: Record<string, string>} | null;
  box: Size;
  /** Told when it leaves or comes back to scale 1, so the pager can stop or start swiping. */
  onZoomed?: (zoomed: boolean) => void;
  label?: string;
}) {
  const t = useTheme();
  const [natural, setNatural] = useState<Size | null>(null);
  const [failed, setFailed] = useState(false);
  const shown = fitted(natural, box);
  const scale = useRef(new Animated.Value(1)).current;
  const tx = useRef(new Animated.Value(0)).current;
  const ty = useRef(new Animated.Value(0)).current;
  // The numbers behind the animated values, and where the current gesture started.
  const now = useRef({s: 1, t: {x: 0, y: 0}});
  const start = useRef({s: 1, t: {x: 0, y: 0}, d: 0, mid: {x: 0, y: 0}, n: 0, origin: {x: 0, y: 0}});
  const tap = useRef({at: 0, x: 0, y: 0, downAt: 0, downX: 0, downY: 0, moved: false});
  const zoomed = useRef(false);
  const geo = useRef({shown, box});
  geo.current = {shown, box};
  // By reference: a zoom draws the page anew with a new callback, and `set` must stay the same
  // through that, or the effect below takes the picture back to fitted in the middle of a pinch.
  const tell = useRef(onZoomed);
  tell.current = onZoomed;

  const set = useCallback(
    (s: number, p: Pt, animate = false) => {
      const c = clampPan(p, s, geo.current.shown, geo.current.box);
      now.current = {s, t: c};
      if (animate) {
        Animated.parallel([
          Animated.timing(scale, {toValue: s, duration: 200, useNativeDriver: true}),
          Animated.timing(tx, {toValue: c.x, duration: 200, useNativeDriver: true}),
          Animated.timing(ty, {toValue: c.y, duration: 200, useNativeDriver: true}),
        ]).start();
      } else {
        scale.setValue(s);
        tx.setValue(c.x);
        ty.setValue(c.y);
      }
      const z = s > 1.01;
      if (z !== zoomed.current) {
        zoomed.current = z;
        tell.current?.(z);
      }
    },
    [scale, tx, ty],
  );

  // A new image, or a new box (a turned phone): back to fitted.
  useEffect(() => set(1, {x: 0, y: 0}), [box.width, box.height, set]);

  const centre = (pageX: number, pageY: number, layout: {x: number; y: number}) => ({
    x: pageX - layout.x - geo.current.box.width / 2,
    y: pageY - layout.y - geo.current.box.height / 2,
  });
  // Where the view is on the page. A gesture keeps the one it began with: a later measurement would make the picture jump.
  const origin = useRef({x: 0, y: 0});
  const viewRef = useRef<View>(null);
  const measure = () => viewRef.current?.measure?.((_x, _y, _w, _h, px, py) => (origin.current = {x: px ?? 0, y: py ?? 0}));

  const begin = (touches: readonly {pageX: number; pageY: number}[]) => {
    const n = touches.length;
    const mid =
      n >= 2
        ? centre((touches[0].pageX + touches[1].pageX) / 2, (touches[0].pageY + touches[1].pageY) / 2, origin.current)
        : centre(touches[0]?.pageX ?? 0, touches[0]?.pageY ?? 0, origin.current);
    start.current = {s: now.current.s, t: {...now.current.t}, d: n >= 2 ? dist(touches[0], touches[1]) : 0, mid, n, origin: origin.current};
  };

  const responder = useMemo(
    () =>
      PanResponder.create({
        // Two fingers are always ours; one finger only when zoomed (else the pager swipes).
        onStartShouldSetPanResponderCapture: e => e.nativeEvent.touches.length >= 2,
        onMoveShouldSetPanResponderCapture: (e, g) =>
          e.nativeEvent.touches.length >= 2 || (zoomed.current && Math.hypot(g.dx, g.dy) > 2),
        onPanResponderGrant: e => begin(e.nativeEvent.touches),
        onPanResponderMove: e => {
          const touches = e.nativeEvent.touches;
          if (touches.length !== start.current.n) begin(touches);   // a finger came or went
          const st = start.current;
          if (touches.length >= 2 && st.d > 0) {
            const mid = centre((touches[0].pageX + touches[1].pageX) / 2, (touches[0].pageY + touches[1].pageY) / 2, st.origin);
            const s = clampScale((st.s * dist(touches[0], touches[1])) / st.d);
            set(s, zoomAbout(st.mid, mid, st.s, st.t, s));
          } else if (touches.length === 1) {
            const p = centre(touches[0].pageX, touches[0].pageY, st.origin);
            set(now.current.s, {x: st.t.x + p.x - st.mid.x, y: st.t.y + p.y - st.mid.y});
          }
        },
        onPanResponderRelease: () => {
          if (now.current.s < 1.01) set(1, {x: 0, y: 0}, true);
        },
        onPanResponderTerminationRequest: () => false,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [set],
  );

  // Taps are read from the raw touches, which every view sees whoever has the gesture.
  const onTouchStart = (e: any) => {
    const n = e.nativeEvent;
    measure();
    tap.current = {...tap.current, downAt: Date.now(), downX: n.pageX, downY: n.pageY, moved: (n.touches?.length ?? 1) > 1};
  };
  const onTouchMove = (e: any) => {
    const n = e.nativeEvent;
    if (Math.hypot(n.pageX - tap.current.downX, n.pageY - tap.current.downY) > TAP_SLOP || (n.touches?.length ?? 1) > 1) {
      tap.current.moved = true;
    }
  };
  const onTouchEnd = (e: any) => {
    const n = e.nativeEvent;
    const at = Date.now();
    const tp = tap.current;
    if (tp.moved || at - tp.downAt > 250 || (n.touches?.length ?? 0) > 0) return;
    if (at - tp.at < DOUBLE_TAP_MS && Math.hypot(n.pageX - tp.x, n.pageY - tp.y) < 40) {
      tap.current.at = 0;
      const s1 = doubleTapScale(now.current.s, geo.current.shown, geo.current.box);
      const p = centre(n.pageX, n.pageY, origin.current);
      set(s1, s1 === 1 ? {x: 0, y: 0} : zoomAbout(p, {x: 0, y: 0}, now.current.s, now.current.t, s1), true);
      return;
    }
    tap.current = {...tp, at, x: n.pageX, y: n.pageY};
  };

  return (
    <View
      ref={viewRef}
      accessibilityLabel={label}
      style={{width: box.width, height: box.height, overflow: 'hidden', alignItems: 'center', justifyContent: 'center'}}
      onLayout={measure}
      onTouchStart={onTouchStart}
      onTouchMove={onTouchMove}
      onTouchEnd={onTouchEnd}
      {...responder.panHandlers}>
      {source && !failed ? (
        <Animated.View style={{width: shown.width, height: shown.height, transform: [{translateX: tx}, {translateY: ty}, {scale}]}}>
          <Image
            accessibilityIgnoresInvertColors
            source={source}
            onLoad={e => {
              const s = e.nativeEvent?.source;
              if (s?.width && s?.height) setNatural({width: s.width, height: s.height});
            }}
            onError={() => setFailed(true)}
            resizeMode="contain"
            style={{width: shown.width, height: shown.height}}
          />
        </Animated.View>
      ) : (
        <ImageOff color={t.faint} size={28} />
      )}
    </View>
  );
}

const fileName = (path: string) => path.split('/').pop() || path;

/** The viewer for a competition's images, by their paths in its folder. */
export function ImageViewerScreen({projectId, slug, paths, index, title}: {projectId: string; slug: string; paths: string[]; index: number; title: string}) {
  const conn = useConnection();
  const source = (p: string) =>
    conn && !conn.demo ? {uri: evidenceUri(conn.url, projectId, slug, p), headers: {Authorization: `Bearer ${conn.token}`}} : null;
  return <PicturesScreen pictures={paths.map(p => ({key: p, name: fileName(p), source: source(p)}))} index={index} title={title} />;
}

export type Picture = {key: string; name: string; source: {uri: string; headers?: Record<string, string>} | null};

/** The viewer page: the pictures side by side, one screen each. */
export function PicturesScreen({pictures: paths, index: first, title}: {pictures: Picture[]; index: number; title?: string}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const window = useWindowDimensions();
  const [box, setBox] = useState<Size>({width: window.width, height: Math.max(1, window.height - 120)});
  const [index, setIndex] = useState(Math.max(0, Math.min(first, paths.length - 1)));
  const [zoomed, setZoomed] = useState(false);
  const list = useRef<FlatList<Picture>>(null);
  const many = paths.length > 1;
  // The Mac (and any wide window) gets arrows too: a trackpad swipe is not a phone's.
  const arrows = many && (Platform.OS === 'macos' || window.width >= 700);

  const go = (i: number) => {
    const j = Math.max(0, Math.min(paths.length - 1, i));
    setIndex(j);
    list.current?.scrollToIndex({index: j, animated: true});
  };
  const onViewable = useRef(({viewableItems}: {viewableItems: ViewToken[]}) => {
    const v = viewableItems[0];
    if (v && typeof v.index === 'number') setIndex(v.index);
  }).current;

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={paths[index]?.name || 'Picture'}
        subtitle={[many ? `${index + 1} / ${paths.length}` : null, title].filter(Boolean).join(' · ')}
        actions={
          arrows ? (
            <>
              <IconAction icon={ChevronLeft} label="Previous image" onPress={() => go(index - 1)} />
              <IconAction icon={ChevronRight} label="Next image" onPress={() => go(index + 1)} />
            </>
          ) : undefined
        }
      />
      <View
        style={{flex: 1, paddingBottom: insets.bottom}}
        onLayout={e => {
          const {width, height} = e.nativeEvent.layout;
          if (width > 0 && height > 0) setBox({width, height: height - insets.bottom});
        }}>
        <FlatList
          ref={list}
          data={paths}
          horizontal
          pagingEnabled
          scrollEnabled={many && !zoomed}
          showsHorizontalScrollIndicator={false}
          keyExtractor={p => p.key}
          initialScrollIndex={index}
          getItemLayout={(_d, i) => ({length: box.width, offset: box.width * i, index: i})}
          onViewableItemsChanged={onViewable}
          viewabilityConfig={{itemVisiblePercentThreshold: 60}}
          renderItem={({item, index: i}) => (
            <ZoomImage
              key={`${item.key}-${box.width}x${box.height}`}
              source={item.source}
              box={box}
              label={`Image ${i + 1} of ${paths.length}`}
              onZoomed={z => i === index && setZoomed(z)}
            />
          )}
        />
        {zoomed && (
          <Text numberOfLines={1} style={{position: 'absolute', bottom: insets.bottom + 10, alignSelf: 'center', color: t.faint, fontSize: 12}}>
            Double-tap to fit
          </Text>
        )}
      </View>
    </View>
  );
}
