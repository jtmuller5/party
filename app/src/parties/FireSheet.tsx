import React, {useEffect, useState} from 'react';
import {Alert, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {partiesApi, Party} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {Button, Field, Select} from '../loops/loop/form';
import {useTheme} from '../theme';
import {useModelChoices, useTooSmall} from './pieces';

/** FIRE THE COORDINATOR: what happens, the model of the new one, a word on why if you like, and the button. */
export function FireSheet({open, onClose, party, onFired}: {open: boolean; onClose: () => void; party: Party; onFired: () => void}) {
  const t = useTheme();
  const choices = useModelChoices();
  const small = useTooSmall();
  const now = party.models.coordinator ?? '';
  const [model, setModel] = useState(now);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  // Each time it opens it starts from the model the party has then.
  useEffect(() => {
    if (open) setModel(now);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const fire = async () => {
    setBusy(true);
    try {
      await partiesApi.fire(party.id, model === now ? undefined : model, text.trim());
      setText('');
      onClose();
      onFired();
    } catch (e) {
      Alert.alert('Could not replace it', errorText(e));
    }
    setBusy(false);
  };
  const over = party.status === 'done' || party.status === 'stopped';
  const wrong = small(model);
  return (
    <Sheet open={open} onClose={onClose} title="Fire the coordinator?">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <Text style={{color: t.text, fontSize: 15, lineHeight: 21, marginBottom: 12}}>
          {`It stops at once, and a new one takes over with a clean head. It reads the forum, makes its own plan and tells you what it changes. ${over ? 'It starts when you resume the party.' : 'The agents carry on meanwhile.'}`}
        </Text>
        <Select label="Model" title="Model for the new coordinator" value={model} options={choices([now])} onChange={setModel} />
        {!!wrong && <Text style={{color: t.warn, fontSize: 13, lineHeight: 18, marginTop: 4}}>{`${wrong}. Pick another.`}</Text>}
        <View style={{height: 12}} />
        <Field accessibilityLabel="What went wrong" value={text} onChangeText={setText} multiline autoCapitalize="sentences" placeholder="What went wrong? The new one is told. (optional)" />
        <View style={{height: 12}} />
        <Button danger label="Fire it" onPress={fire} busy={busy} disabled={!!wrong} />
      </View>
    </Sheet>
  );
}
