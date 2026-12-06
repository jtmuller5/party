import React, {useEffect, useState} from 'react';
import {ActivityIndicator, Pressable, Switch, Text, View} from 'react-native';
import {Archive, Image as ImageIcon, MessageSquarePlus, Pin, PinOff, Star} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Project} from '../api/types';
import {Sheet, SheetRow} from '../components/Sheet';
import {toast} from '../components/Toast';
import {partyData, patchLocalProject, patchLocalSettings, refresh} from '../store';
import {useTheme} from '../theme';
import {ProjectIcon} from './ProjectIcon';
import {DEFAULT_FILTER, filterActive, SORTS, UnitFilter} from './stats';

/** A heading inside a sheet. */
export function SheetHeading({text}: {text: string}) {
  const t = useTheme();
  return (
    <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, paddingHorizontal: 16, paddingTop: 14, paddingBottom: 4}}>
      {text.toUpperCase()}
    </Text>
  );
}

/** A switch with its label, as a sheet or settings row. */
export function SwitchRow({label, value, onChange, detail}: {label: string; value: boolean; onChange: (v: boolean) => void; detail?: string}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityState={{checked: value}}
      onPress={() => onChange(!value)}
      style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10}}>
      <View style={{flex: 1}}>
        <Text numberOfLines={2} style={{color: t.text, fontSize: 16}}>
          {label}
        </Text>
        {!!detail && (
          <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
            {detail}
          </Text>
        )}
      </View>
      <Switch value={value} onValueChange={onChange} trackColor={{true: t.accent, false: t.line}} thumbColor={value ? '#ffffff' : t.faint} />
    </Pressable>
  );
}

/**
 * FILTER AND SORT, one sheet behind one button (the app-design rule): what to show and
 * in which order, applied as it changes, with Reset.
 */
export function FilterSheet({
  open,
  onClose,
  filter,
  onChange,
}: {
  open: boolean;
  onClose: () => void;
  filter: UnitFilter;
  onChange: (f: UnitFilter) => void;
}) {
  const t = useTheme();
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Filter and sort"
      action={
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Reset"
          disabled={filterActive(filter) === 0}
          onPress={() => onChange(DEFAULT_FILTER)}
          hitSlop={8}
          style={{paddingHorizontal: 8, paddingVertical: 4, opacity: filterActive(filter) === 0 ? 0.35 : 1}}>
          <Text style={{color: t.accent, fontWeight: '600', fontSize: 15}}>Reset</Text>
        </Pressable>
      }>
      <SheetHeading text="Show" />
      <SwitchRow
        label="Only projects that need you"
        value={filter.needsYouOnly}
        onChange={v => onChange({...filter, needsYouOnly: v})}
      />
      <SwitchRow
        label="Only projects working now"
        value={filter.workingOnly}
        onChange={v => onChange({...filter, workingOnly: v})}
      />
      <SheetHeading text="Sort" />
      {SORTS.map(s => (
        <SheetRow key={s.id} label={s.label} selected={filter.sort === s.id} onPress={() => onChange({...filter, sort: s.id})} />
      ))}
    </Sheet>
  );
}

/** Pin, unpin, make default, archive: each saved at once, the screen updated before. */
export async function setPinned(p: Project, pinned: boolean) {
  patchLocalProject(p.id, {pinned});
  try {
    await api.updateProject(p.id, {pinned});
  } catch (e) {
    patchLocalProject(p.id, {pinned: !pinned});
    toast(`Not saved: ${errorText(e)}`);
  }
  refresh();
}

export async function setDefault(p: Project, on: boolean) {
  const was = partyData().settings.default_project;
  const next = on ? p.id : '';
  patchLocalSettings({default_project: next});
  try {
    await api.updateSettings({default_project: next});
    toast(on ? `New chats now open in ${p.name}` : 'No default project. New chat will ask where.');
  } catch (e) {
    patchLocalSettings({default_project: was});
    toast(`Not saved: ${errorText(e)}`);
  }
}

export async function setArchived(p: Project, archived: boolean) {
  try {
    await api.updateProject(p.id, {archived});
    toast(archived ? `${p.name} archived` : `${p.name} is back`);
  } catch (e) {
    toast(`Not saved: ${errorText(e)}`);
  }
  await refresh();
}

/**
 * A project's long-press menu: New chat, Change icon, Pin, Make default, Archive. A sheet
 * of five, as the app-design rule has a menu over four become.
 */
export function UnitMenuSheet({
  project,
  isDefault,
  onClose,
  onNewChat,
  onEdit,
  onArchived,
  hideNewChat,
}: {
  project: Project | null;
  isDefault: boolean;
  /** On the project page, whose FAB is New chat. */
  hideNewChat?: boolean;
  onClose: () => void;
  onNewChat: (p: Project) => void;
  onEdit: (p: Project) => void;
  onArchived?: () => void;
}) {
  const [shown, setShown] = useState<Project | null>(project);
  useEffect(() => {
    if (project) setShown(project);
  }, [project]);
  const p = project ?? shown;
  return (
    <Sheet open={!!project} onClose={onClose} title={p?.name}>
      {p && (
        <>
          {!hideNewChat && <SheetRow icon={MessageSquarePlus} label="New chat" onPress={() => (onClose(), onNewChat(p))} />}
          <SheetRow icon={ImageIcon} label="Change icon" onPress={() => (onClose(), onEdit(p))} />
          <SheetRow
            icon={p.pinned ? PinOff : Pin}
            label={p.pinned ? 'Unpin' : 'Pin'}
            detail="Pinned projects come first, above the line"
            onPress={() => (onClose(), setPinned(p, !p.pinned))}
          />
          <SheetRow
            icon={Star}
            label={isDefault ? 'Default for new chats ✓' : 'Make default'}
            detail={isDefault ? 'Tap to stop' : 'New chat opens here without asking'}
            onPress={() => (onClose(), setDefault(p, !isDefault))}
          />
          <SheetRow
            icon={Archive}
            label="Archive"
            detail="Hidden from Party, with its loops paused"
            onPress={() => {
              onClose();
              setArchived(p, true).then(() => onArchived?.());
            }}
          />
        </>
      )}
    </Sheet>
  );
}

/**
 * WHICH ICON A PROJECT SHOWS. The server lists the icons it found in the project's
 * folder, best first; this picks one, or goes back to the best one, or to the letter
 * tile. Saved as it is chosen. Nothing is uploaded: an icon is a file in the project.
 */
export function IconSheet({project, onClose}: {project: Project | null; onClose: () => void}) {
  const t = useTheme();
  const [shown, setShown] = useState<Project | null>(project);
  const [found, setFound] = useState<{icons: {path: string}[]; icon_path: string; shown: string | null} | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!project) return;
    setShown(project);
    setFound(null);
    setError(null);
    let live = true;
    api
      .icons(project.id)
      .then(r => live && setFound(r))
      .catch(e => live && setError(errorText(e)));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.id]);
  const p = project ?? shown;

  const choose = async (icon_path: string) => {
    if (!p) return;
    setFound(f => (f ? {...f, icon_path} : f));
    try {
      const next = await api.updateProject(p.id, {icon_path});
      patchLocalProject(p.id, {icon: next.icon, icon_path: next.icon_path});
      refresh();
    } catch (e) {
      toast(`Not saved: ${errorText(e)}`);
    }
  };

  const choice = found?.icon_path ?? '';
  return (
    <Sheet open={!!project} onClose={onClose} title={p ? `Icon for ${p.name}` : 'Icon'}>
      {p && (
        <>
          <SheetRow
            label="Automatic"
            detail={found?.icons.length ? 'The best icon found in the folder' : 'Its colour and initials, until the folder has an icon'}
            selected={choice === ''}
            onPress={() => choose('')}
          />
          <SheetRow label="Letters" detail="Its colour and initials" selected={choice === 'none'} onPress={() => choose('none')} />
          {!found && !error && <ActivityIndicator color={t.accent} style={{paddingVertical: 16}} />}
          {!!error && <Text style={{color: t.error, paddingHorizontal: 16, paddingVertical: 8}}>{error}</Text>}
          {!!found?.icons.length && (
            <>
              <SheetHeading text="Found in the folder" />
              <View style={{flexDirection: 'row', flexWrap: 'wrap', paddingHorizontal: 12}}>
                {found.icons.map(i => {
                  const on = choice === i.path;
                  return (
                    <Pressable
                      key={i.path}
                      accessibilityRole="radio"
                      accessibilityState={{selected: on}}
                      accessibilityLabel={`Icon ${i.path}`}
                      onPress={() => choose(i.path)}
                      style={{padding: 5, margin: 3, borderRadius: 18, borderWidth: 2, borderColor: on ? t.accent : 'transparent'}}>
                      <ProjectIcon project={p} size={56} path={i.path} />
                    </Pressable>
                  );
                })}
              </View>
            </>
          )}
          <View style={{height: 12}} />
        </>
      )}
    </Sheet>
  );
}
