import React, {memo, useMemo, useState} from 'react';
import {Pressable, RefreshControl, ScrollView, Text, useWindowDimensions, View} from 'react-native';
import {ListTodo, Pin, Star} from 'lucide-react-native';

import type {Project} from '../api/types';
import {useTheme} from '../theme';
import {useTodos} from '../todos/Todos';
import {ProjectIcon} from './ProjectIcon';
import {asksOpen, chatsFailed, isWorking, needsYou, unitLevel} from './stats';
import {withTick} from '../haptics';

/**
 * THE PROJECTS AS A HOME SCREEN: each one its own app icon in a rounded square, its name
 * under it. 2026-12-03: the pixel
 * characters this screen had were fun, "but I actually have no idea what each project is
 * just by looking at it". An icon says which project it is at a glance; one without an
 * icon gets its colour and initials. Pinned and default projects come first, above a
 * line; each side keeps the chosen sort.
 *
 * On the icon: the count of what waits on you (top right), its open todos (a teal count,
 * top right, under the first when both show; 2026-12-05), a spinner while something
 * works in it (bottom right), its level (bottom left). A dot before the name: red when a
 * chat's last turn failed and it was not opened since, else blue for new since you looked.
 *
 * A tap opens the project; a long press starts a new chat in it (2026-12-30; its menu is on its
 * page). (Until 2026-12-03 a first tap chose
 * a project and showed a card of its HP, MP and CT: that belonged to the characters.)
 */

const MAX_EXTENT = 100;
const SPACING = 4;
const PAD = 10;
const ICON = 60;
const TILE_H = 104;
const ORANGE = '#f08a24';
const GOLD = '#e8c868';
const TEAL = '#0f9d8f';

/** As many columns as fit at 100 px or less: four on a phone, more on a tablet. */
export const columnsFor = (width: number) => Math.max(1, Math.ceil((width - 2 * PAD + SPACING) / (MAX_EXTENT + SPACING)));

export function UnitsGrid({
  projects,
  defaultProjectId,
  onOpen,
  onNewChat,
  onRefresh,
  seen,
}: {
  projects: Project[];
  defaultProjectId: string;
  onOpen: (p: Project) => void;
  onNewChat: (p: Project) => void;
  onRefresh: () => Promise<void>;
  /** When each project was last opened here, for the new-since-you-looked dot. */
  seen: Record<string, number>;
}) {
  const t = useTheme();
  // The window's size until the grid has measured itself: known on the first frame, so the
  // first frame already has the right columns (the grid spans the window's width).
  const win = useWindowDimensions();
  const [measured, setMeasured] = useState({w: 0, h: 0});
  const size = measured.w > 0 ? measured : {w: win.width, h: win.height};
  const [refreshing, setRefreshing] = useState(false);
  const {todos} = useTodos();
  const todoCount = useMemo(() => {
    const n: Record<string, number> = {};
    for (const x of todos ?? []) if (x.project_id) n[x.project_id] = (n[x.project_id] ?? 0) + 1;
    return n;
  }, [todos]);

  const isTop = (p: Project) => p.pinned || p.id === defaultProjectId;
  const top = projects.filter(isTop);
  const rest = projects.filter(p => !isTop(p));

  const cols = columnsFor(size.w);
  const tileW = size.w ? (size.w - 2 * PAD - SPACING * (cols - 1)) / cols : MAX_EXTENT;

  const grid = (list: Project[], key: string) => {
    const rows: Project[][] = [];
    for (let i = 0; i < list.length; i += cols) rows.push(list.slice(i, i + cols));
    return (
      <View key={key} style={{paddingHorizontal: PAD}}>
        {rows.map((row, i) => (
          <View key={i} style={{flexDirection: 'row', marginBottom: 6}}>
            {row.map((p, j) => (
              <View key={p.id} style={{width: tileW, marginLeft: j ? SPACING : 0}}>
                <UnitTile
                  project={p}
                  isDefault={p.id === defaultProjectId}
                  unread={p.last_active > (seen[p.id] ?? Infinity)}
                  todos={todoCount[p.id] ?? 0}
                  onTap={() => onOpen(p)}
                  onLongPress={withTick(() => onNewChat(p))}
                />
              </View>
            ))}
          </View>
        ))}
      </View>
    );
  };

  return (
    <View
      style={{flex: 1, backgroundColor: t.bg}}
      onLayout={e => {
        const {width, height} = e.nativeEvent.layout;
        // Hidden (display none), it lays out at zero: keep the last real size.
        if (width > 0 && height > 0) setMeasured(m => (m.w === width && m.h === height ? m : {w: width, h: height}));
      }}>
      <ScrollView
        contentContainerStyle={{paddingTop: 12, paddingBottom: 96}}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={async () => {
              setRefreshing(true);
              await onRefresh().catch(() => {});
              setRefreshing(false);
            }}
          />
        }>
        {top.length > 0 && grid(top, 'top')}
        {top.length > 0 && rest.length > 0 && (
          <View testID="pinned-line" style={{height: 1, backgroundColor: t.line, marginHorizontal: 20, marginTop: 2, marginBottom: 10}} />
        )}
        {rest.length > 0 && grid(rest, 'rest')}
      </ScrollView>
    </View>
  );
}

/** One project: its icon with what it has to say on the corners, and its name underneath. */
export const UnitTile = memo(function UnitTile({
  project: p,
  isDefault,
  unread,
  todos = 0,
  onTap,
  onLongPress,
}: {
  project: Project;
  isDefault: boolean;
  unread?: boolean;
  /** Its open todos, from the agent loops. */
  todos?: number;
  onTap: () => void;
  onLongPress: () => void;
}) {
  const t = useTheme();
  const asks = asksOpen(p);
  const waits = asks > 0 || needsYou(p);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Level ${unitLevel(p)} ${p.name}${p.missing ? ', folder missing' : ''}`}
      onPress={onTap}
      onLongPress={onLongPress}
      style={({pressed}) => ({height: TILE_H, alignItems: 'center', paddingTop: 6, borderRadius: 16, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      {/* No pointer on the icon and its badges: the whole tile is the button. On the Mac
          the picture took the click for itself and the tile never opened. */}
      <View pointerEvents="none" style={{width: ICON, height: ICON}}>
        <ProjectIcon project={p} size={ICON} working={isWorking(p)} />
        {/* An agent waits on you: the loudest thing a project can say. */}
        {waits && (
          <View style={{position: 'absolute', top: -6, right: -8}}>
            <NeedsYouBadge count={asks} />
          </View>
        )}
        {todos > 0 && (
          <View style={{position: 'absolute', top: waits ? 17 : -6, right: -8}}>
            <TodosBadge count={todos} />
          </View>
        )}
        <View style={{position: 'absolute', left: -6, bottom: -5, maxWidth: ICON}}>
          <LevelBadge level={unitLevel(p)} />
        </View>
        {(p.pinned || isDefault) && (
          <View
            accessibilityLabel={isDefault ? 'Default' : 'Pinned'}
            style={{position: 'absolute', top: -6, left: -6, width: 20, height: 20, borderRadius: 10, backgroundColor: '#11141b', alignItems: 'center', justifyContent: 'center'}}>
            {isDefault ? <Star size={12} color={GOLD} fill={GOLD} strokeWidth={2} /> : <Pin size={12} color={GOLD} fill={GOLD} strokeWidth={2} />}
          </View>
        )}
      </View>
      <View style={{flexDirection: 'row', alignItems: 'center', justifyContent: 'center', marginTop: 9, paddingHorizontal: 3, maxWidth: '100%'}}>
        {chatsFailed(p) > 0 ? (
          <View accessibilityLabel="A chat failed" style={{width: 8, height: 8, borderRadius: 4, backgroundColor: t.error, marginRight: 4}} />
        ) : (
          unread && <View accessibilityLabel="New since you looked" style={{width: 7, height: 7, borderRadius: 4, backgroundColor: t.accent, marginRight: 4}} />
        )}
        <Text maxFontSizeMultiplier={1.15} numberOfLines={1} style={{flexShrink: 1, textAlign: 'center', color: t.text, fontSize: 12, fontWeight: '500'}}>
          {p.name}
        </Text>
      </View>
    </Pressable>
  );
});

/** "Lv 31" on a dark plate at the icon's corner. */
function LevelBadge({level}: {level: number}) {
  return (
    <View
      testID="level-badge"
      importantForAccessibility="no-hide-descendants"
      style={{flexDirection: 'row', alignItems: 'baseline', paddingHorizontal: 5, paddingVertical: 1, borderRadius: 8, backgroundColor: 'rgba(17,20,27,0.92)'}}>
      <Text maxFontSizeMultiplier={1.15} numberOfLines={1} style={{color: GOLD, fontSize: 9, fontWeight: '700'}}>
        Lv
      </Text>
      <Text maxFontSizeMultiplier={1.15} numberOfLines={1} style={{color: '#fff', fontSize: 11, fontWeight: '700', marginLeft: 2, flexShrink: 1}}>
        {level}
      </Text>
    </View>
  );
}

/** The teal count of open todos: what the agent loops left you to do or decide. */
function TodosBadge({count}: {count: number}) {
  const t = useTheme();
  return (
    <View
      accessibilityLabel={`${count} open ${count === 1 ? 'todo' : 'todos'}`}
      style={{flexDirection: 'row', minWidth: 22, height: 22, paddingHorizontal: 5, borderRadius: 11, backgroundColor: TEAL, borderWidth: 2, borderColor: t.bg, alignItems: 'center', justifyContent: 'center'}}>
      <ListTodo size={11} color="#fff" strokeWidth={2.5} />
      <Text numberOfLines={1} maxFontSizeMultiplier={1.1} style={{color: '#fff', fontSize: 12, fontWeight: '800', lineHeight: 14, marginLeft: 2}}>
        {count > 99 ? '99+' : count}
      </Text>
    </View>
  );
}

/** The orange count of open requests: what this project's agents wait on you for. */
function NeedsYouBadge({count}: {count: number}) {
  const t = useTheme();
  return (
    <View
      accessibilityLabel={count ? `${count} ${count === 1 ? 'request' : 'requests'} for you` : 'A session is waiting on you'}
      style={{minWidth: 22, height: 22, paddingHorizontal: 5, borderRadius: 11, backgroundColor: ORANGE, borderWidth: 2, borderColor: t.bg, alignItems: 'center', justifyContent: 'center'}}>
      <Text maxFontSizeMultiplier={1.1} style={{color: '#fff', fontSize: 12, fontWeight: '800', lineHeight: 14}}>
        {count || '!'}
      </Text>
    </View>
  );
}
