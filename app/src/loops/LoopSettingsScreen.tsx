import React, {useEffect, useMemo, useState} from 'react';
import {Alert, RefreshControl, ScrollView, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {
  Archive,
  Bell,
  BellOff,
  ArchiveRestore,
  ClipboardCheck,
  Clock,
  Cpu,
  FileText,
  Folder,
  Hammer,
  HeartPulse,
  ListChecks,
  Paperclip,
  Pencil,
  Repeat,
  Table,
  Palette,
  FileCode,
  FolderOpen,
  Trash2,
  TriangleAlert,
  Zap,
  FastForward,
} from 'lucide-react-native';

import {errorText} from '../api/loops';
import {firstLine, LoopDetail, loopsApi, modelLabel} from '../api/loops';
import {ErrorNote, Header, Loading} from '../components/ui';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {FilesPage, PromptsPage, promptsSummary} from './loop/content';
import {DatabasesPage} from './loop/databases';
import {FolderScreen, folderSummary} from './loop/folder';
import {LookPage, lookSummary} from './loop/look';
import {SetupScriptsPage} from './loop/setup';
import {Heading, MenuRow, Toggle} from './loop/form';
import {TriggersPage, triggersSummary} from './loop/triggers';
import {confirmDelete, openBuilder, RenameSheet} from './loop/LoopActions';
import {
  HealthPage,
  healthSummary,
  InstructionsPage,
  ModelPage,
  needsAttention,
  NotificationsPage,
  notifySummary,
  PlacePage,
  placeSummary,
  ReviewPage,
  reviewSummary,
  SchedulePage,
  runDetail,
  scheduleSummary,
  SessionPage,
  sessionSummary,
} from './loop/pages';
import {createLoopStore, LoopStore, useLoopState, useModels} from './loop/store';
import {BurstSheet, burstSummary} from './loop/burst';

/**
 * ONE LOOP'S SETTINGS, AS A MENU (Gus's loop_settings_page.dart, 2026-11-20, the user: "The
 * config page is super heterogeneous. Can we make it a menu page and give each setting
 * its own dedicated page"). "Chat about this loop" first, then a row per setting with
 * what it is set to now, grouped by what they are about, each opening its own page.
 * Archive and Delete sit at the bottom, set apart; Delete asks first.
 */
export default function LoopSettingsScreen({
  id,
  name,
  onChanged,
  onDeleted,
}: {
  id: string;
  name?: string;
  /** Called when leaving, so the page underneath reloads. */
  onChanged?: () => void;
  /** Called after a delete, before this page closes. */
  onDeleted?: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const models = useModels();
  const store = useMemo<LoopStore>(() => createLoopStore(id), [id]);
  const {loop, error, saving} = useLoopState(store);
  const [renaming, setRenaming] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [bursting, setBursting] = useState(false);

  useEffect(() => {
    store.load();
    return () => onChanged?.();
  }, [store, onChanged]);

  // Poll only while something is happening (a run in flight): an idle page asking every
  // ten seconds is a phone radio kept awake for nothing.
  const moving = !!loop && (loop.running || loop.refreshing);
  useEffect(() => {
    if (!moving) return;
    const timer = setInterval(store.load, 10000);
    return () => clearInterval(timer);
  }, [moving, store]);

  const open = (key: string, page: (s: LoopStore) => React.ReactElement) => nav.push(`loop-${key}`, () => page(store));

  const remove = (l: LoopDetail) =>
    confirmDelete(l.name, async () => {
      try {
        await loopsApi.remove(l.id);
        onDeleted?.();
        nav.pop();
      } catch (e) {
        Alert.alert('Could not delete the loop', errorText(e));
      }
    });

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={loop?.name || name || 'Loop'}
        subtitle={saving ? 'Saving…' : loop ? `Settings · ${scheduleSummary(loop)}` : 'Settings'}
      />
      {!loop ? (
        error ? <ErrorNote text={error} onRetry={store.load} /> : <Loading />
      ) : (
        <ScrollView
          contentContainerStyle={{paddingTop: 4, paddingBottom: insets.bottom + 96}}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                await store.load();
                setRefreshing(false);
              }}
            />
          }>
          {/* Chat about this loop, first (2026-11-20: "I would expect to see [it] on the loop settings page"). */}
          <MenuRow
            icon={Hammer}
            tone={t.accent}
            title="Chat about this loop"
            value="Change any of this by talking it through"
            onPress={() => openBuilder(nav, loop)}
          />
          <Section title="How it runs" />
          <MenuRow icon={Pencil} title="Name" value={loop.name} onPress={() => setRenaming(true)} />
          <MenuRow
            icon={Palette}
            title="Icon and colour"
            value={lookSummary(loop)}
            onPress={() => open('look', s => <LookPage store={s} />)}
          />
          <MenuRow icon={Clock} title="Schedule" value={scheduleSummary(loop)} onPress={() => open('schedule', s => <SchedulePage store={s} />)} />
          <MenuRow icon={FastForward} title="Run several times" value={burstSummary(loop)} onPress={() => setBursting(true)} />
          <MenuRow icon={Zap} title="Triggers" value={triggersSummary(loop)} onPress={() => open('triggers', s => <TriggersPage store={s} />)} />
          <MenuRow icon={Cpu} title="Model" value={modelLabel(models ?? [], loop.model)} onPress={() => open('model', s => <ModelPage store={s} />)} />
          <MenuRow icon={Repeat} title="Session" value={sessionSummary(loop)} onPress={() => open('session', s => <SessionPage store={s} />)} />
          <MenuRow
            icon={loop.notify_after ? Bell : BellOff}
            title="Notifications"
            value={notifySummary(loop)}
            onPress={() => open('notify', s => <NotificationsPage store={s} />)}
          />
          <MenuRow icon={Folder} title="Where it runs" value={placeSummary(loop)} onPress={() => open('place', s => <PlacePage store={s} />)} />
          <Section title="What it is told" />
          <MenuRow icon={FileText} title="Instructions" value={firstLine(loop.prompt)} onPress={() => open('instructions', s => <InstructionsPage store={s} />)} />
          <MenuRow
            icon={FileCode}
            title="Setup scripts"
            value="Run before every run; their output goes in"
            onPress={() => open('setup', s => <SetupScriptsPage store={s} />)}
          />
          <MenuRow icon={ListChecks} title="Prompts" value={promptsSummary(loop)} onPress={() => open('prompts', s => <PromptsPage store={s} />)} />
          <MenuRow icon={Paperclip} title="Files" value="Documents every run can read" onPress={() => open('files', s => <FilesPage store={s} />)} />
          <MenuRow icon={ClipboardCheck} title="Review runs" value={reviewSummary(loop)} onPress={() => open('review', s => <ReviewPage store={s} />)} />
          <Section title="What it keeps" />
          <MenuRow
            icon={FolderOpen}
            title="Folder"
            value={folderSummary}
            onPress={() => nav.push('loop-folder', () => <FolderScreen loopId={loop.id} loopName={loop.name} />)}
          />
          <MenuRow icon={Table} title="Databases" value="What it collects" onPress={() => open('dbs', s => <DatabasesPage store={s} />)} />
          <Section title="History" />
          <MenuRow
            icon={needsAttention(loop) ? TriangleAlert : HeartPulse}
            tone={needsAttention(loop) ? t.warn : undefined}
            title="Health and runs"
            value={healthSummary(loop)}
            onPress={() => open('health', s => <HealthPage store={s} />)}
          />
          <View style={{height: 28}} />
          <View style={{borderTopWidth: 1, borderTopColor: t.line, paddingTop: 8}}>
            {/* On or off, at the foot with Archive (2026-11-21), not inside Schedule. */}
            <View style={{paddingHorizontal: 16}}>
              <Toggle
                title="Run this loop"
                detail={runDetail(loop)}
                value={loop.enabled}
                disabled={saving}
                onChange={v => store.save({enabled: v})}
              />
            </View>
            <MenuRow
              icon={loop.archived_at ? ArchiveRestore : Archive}
              title={loop.archived_at ? 'Unarchive' : 'Archive'}
              value={loop.archived_at ? 'Back in the main list' : 'Pauses it and hides it from the main list'}
              onPress={() => store.save({archived: !loop.archived_at})}
            />
            <MenuRow icon={Trash2} title="Delete loop" danger onPress={() => remove(loop)} />
          </View>
        </ScrollView>
      )}
      <BurstSheet open={bursting} store={store} onClose={() => setBursting(false)} />
      <RenameSheet open={renaming} name={loop?.name ?? ''} onClose={() => setRenaming(false)} onSave={n => store.save({name: n})} />
    </View>
  );
}

function Section({title}: {title: string}) {
  return (
    <View style={{paddingHorizontal: 16}}>
      <Heading text={title} />
    </View>
  );
}

