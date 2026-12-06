import React, {useEffect, useState} from 'react';
import {Alert, View} from 'react-native';
import {
  Archive,
  ArchiveRestore,
  Hammer,
  MessagesSquare,
  Pause,
  Pencil,
  Play,
  Settings,
  Trash2,
  Zap,
} from 'lucide-react-native';

import {errorText, Loop} from '../../api/loops';
import {loopsApi} from '../../api/loops';
import {Sheet, SheetRow} from '../../components/Sheet';
import {useNav} from '../../nav';
import {openLoopChat} from '../openChat';
import {Button, Field} from './form';

/** Rename a loop: what it is for ("Build", "Weekly review"). */
export function RenameSheet({
  open,
  name,
  onClose,
  onSave,
}: {
  open: boolean;
  name: string;
  onClose: () => void;
  onSave: (name: string) => void;
}) {
  const [text, setText] = useState(name);
  useEffect(() => {
    if (open) setText(name);
  }, [open, name]);
  const save = () => {
    const v = text.trim();
    onClose();
    if (v && v !== name) onSave(v);
  };
  return (
    <Sheet open={open} onClose={onClose} title="Rename loop">
      <View style={{paddingHorizontal: 16, paddingTop: 8}}>
        <Field
          label="What is it for"
          value={text}
          onChangeText={setText}
          autoFocus
          autoCapitalize="sentences"
          placeholder="Build, Weekly review, Housekeeping"
          onSubmitEditing={save}
          returnKeyType="done"
        />
        <View style={{marginTop: 16, alignItems: 'flex-end'}}>
          <Button label="Save" onPress={save} disabled={!text.trim()} />
        </View>
      </View>
    </Sheet>
  );
}

/** Asks before deleting; [onYes] runs only on Delete. */
export function confirmDelete(name: string, onYes: () => void) {
  Alert.alert('Delete loop?', `${name}\n\nIts settings go. Its run chats stay as history.`, [
    {text: 'Cancel', style: 'cancel'},
    {text: 'Delete', style: 'destructive', onPress: onYes},
  ]);
}

/** Opens the loop's builder chat: one per loop, reopened if it is already open. */
export async function openBuilder(nav: ReturnType<typeof useNav>, loop: {id: string; name: string}) {
  try {
    const r = await loopsApi.builder(loop.id);
    openLoopChat(nav, r.id, `Build: ${loop.name}`);
  } catch (e) {
    Alert.alert('Could not open the builder chat', errorText(e));
  }
}

/**
 * A loop row's long press (Gus's Loops list had the same sheet): rename, pause or
 * resume, chat with its session, run now, chat about this loop, archive, settings,
 * delete. Eight items is a sheet with rows, not a menu.
 */
export function LoopActionsSheet({
  loop,
  onClose,
  onChanged,
  onPatch,
  openSettings,
}: {
  loop: Loop | null;
  onClose: () => void;
  onChanged: () => void;
  /** Draw a change on the list before the server has answered (pause and resume). */
  onPatch?: (id: string, patch: Partial<Loop>) => void;
  openSettings: (l: Loop) => void;
}) {
  const nav = useNav();
  const [renaming, setRenaming] = useState<Loop | null>(null);

  const act = async (f: () => Promise<unknown>, doing: string) => {
    try {
      await f();
    } catch (e) {
      Alert.alert(doing, errorText(e));
    }
    onChanged();
  };

  const l = loop;
  const pick = (f: (x: Loop) => void) => () => {
    if (!l) return;
    onClose();
    f(l);
  };

  return (
    <>
      <Sheet open={!!l} onClose={onClose} title={l?.name || 'Loop'}>
        {l && (
          <>
            <SheetRow icon={Pencil} label="Rename" onPress={pick(x => setRenaming(x))} />
            <SheetRow
              icon={l.enabled ? Pause : Play}
              label={l.enabled ? 'Pause' : 'Resume'}
              onPress={pick(x => {
                onPatch?.(x.id, {enabled: !x.enabled});
                act(() => loopsApi.set(x.id, {enabled: !x.enabled}), 'Could not change it');
              })}
            />
            {!!l.session_chat_id && (
              <SheetRow
                icon={MessagesSquare}
                label="Chat with it"
                detail="Its running session"
                onPress={pick(x => openLoopChat(nav, x.session_chat_id!, x.name))}
              />
            )}
            <SheetRow
              icon={Zap}
              label="Run now"
              disabled={l.running}
              onPress={pick(x => act(() => loopsApi.run(x.id), 'Could not start the loop'))}
            />
            <SheetRow icon={Hammer} label="Chat about this loop" onPress={pick(x => openBuilder(nav, x))} />
            <SheetRow
              icon={l.archived_at ? ArchiveRestore : Archive}
              label={l.archived_at ? 'Unarchive' : 'Archive'}
              onPress={pick(x => act(() => loopsApi.set(x.id, {archived: !x.archived_at}), 'Could not archive that loop'))}
            />
            <SheetRow icon={Settings} label="Settings" onPress={pick(openSettings)} />
            <SheetRow
              icon={Trash2}
              label="Delete"
              danger
              onPress={pick(x => confirmDelete(x.name, () => act(() => loopsApi.remove(x.id), 'Could not delete the loop')))}
            />
          </>
        )}
      </Sheet>
      <RenameSheet
        open={!!renaming}
        name={renaming?.name ?? ''}
        onClose={() => setRenaming(null)}
        onSave={name => renaming && act(() => loopsApi.set(renaming.id, {name}), 'Could not rename it')}
      />
    </>
  );
}
