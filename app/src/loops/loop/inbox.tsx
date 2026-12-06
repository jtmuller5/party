import React, {useCallback, useEffect, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {StickyNote, X} from 'lucide-react-native';

import {errorText} from '../../api/loops';
import {InboxItem, loopsApi} from '../../api/loops';
import {Sheet} from '../../components/Sheet';
import {useTheme} from '../../theme';
import {Button, Field, Heading, Note} from './form';

/** The first line is the subject; the rest (or all of it, if that line was cut) the body. */
export function splitNote(text: string): {subject: string; body: string} {
  const clean = text.trim();
  const [first, ...rest] = clean.split('\n');
  const subject = first.trim().slice(0, 120);
  return {subject, body: subject === first.trim() ? rest.join('\n').trim() : clean};
}

/**
 * DROP SOMETHING IN THE LOOP'S INBOX (2026-11-21: "I do like having an inbox where
 * I can drop stuff for the next loop run to pick up"). The loop page's FAB opens this.
 * A note is filed FOR THIS LOOP (`POST /inbox/note` with `loop_id`): its next run sees
 * it whether or not the loop reads the project's mail ("every loop should see new inbox
 * items on the next run even if it doesn't listen for triggers"), and no other loop
 * does. An "On events only" loop with its switch on is started by it.
 * Below the field: what is waiting for it, each removable.
 */
export function InboxSheet({
  open,
  onClose,
  loopId,
  projectId,
  reads,
  starts,
  onChanged,
}: {
  open: boolean;
  onClose: () => void;
  loopId: string;
  projectId: string;
  /** Whether this loop reads the project's mail too (then that is listed as well). */
  reads: boolean;
  /** A note starts it now ("Start on new inbox items"), rather than waiting for a run. */
  starts: boolean;
  onChanged: () => void;
}) {
  const t = useTheme();
  const [text, setText] = useState('');
  const [items, setItems] = useState<InboxItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    loopsApi
      .inboxItems(projectId)
      // Its own, and the project's unaddressed items if it is their reader.
      .then(all => setItems(all.filter(i => i.loop_id === loopId || (!i.loop_id && reads))))
      .catch(() => {});
  }, [projectId, loopId, reads]);

  useEffect(() => {
    if (open) {
      setError(null);
      load();
    }
  }, [open, load]);

  const run = async (f: () => Promise<unknown>, after?: () => void) => {
    setBusy(true);
    setError(null);
    try {
      await f();
      after?.();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const add = () =>
    run(
      () => loopsApi.addNote({project_id: projectId, loop_id: loopId, ...splitNote(text)}),
      () => {
        setText('');
        onChanged();
        onClose();
      },
    );

  return (
    <Sheet open={open} onClose={onClose} title="Add to the inbox">
      <View style={{paddingHorizontal: 16}}>
        <Field
          accessibilityLabel="Note"
          value={text}
          onChangeText={setText}
          multiline
          autoFocus
          placeholder="A link, a decision, something to look at"
          style={{minHeight: 88, maxHeight: 200, textAlignVertical: 'top'}}
        />
        <Note text={starts ? 'Starts this loop with it now.' : 'The next run picks it up.'} />
        {!!error && <Note text={error} error />}
        <View style={{marginTop: 12}}>
          <Button label="Add" busy={busy} disabled={!text.trim()} onPress={add} />
        </View>
        {items.length > 0 && (
          <>
            <Heading text={`Waiting (${items.length})`} />
            {items.map(i => (
              <View key={i.id} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 8}}>
                <StickyNote color={t.muted} size={18} />
                <View style={{flex: 1, marginLeft: 12}}>
                  <Text numberOfLines={1} style={{color: t.text, fontSize: 15}}>
                    {i.subject}
                  </Text>
                  <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginTop: 1}}>
                    {i.sender_name || i.sender}
                  </Text>
                </View>
                <Pressable
                  accessibilityLabel={`Remove ${i.subject}`}
                  hitSlop={10}
                  disabled={busy}
                  onPress={() => run(() => loopsApi.closeInboxItem(i.id), load)}>
                  <X color={t.faint} size={18} />
                </Pressable>
              </View>
            ))}
          </>
        )}
      </View>
    </Sheet>
  );
}
