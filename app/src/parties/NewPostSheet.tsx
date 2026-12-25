import React, {useState} from 'react';
import {Alert, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {partiesApi, PartyAgent} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {Button, Field} from '../loops/loop/form';
import {useTheme} from '../theme';
import {MentionBar} from './Mentions';

/** A post of your own: a thread the coordinator, or whoever you tag, answers. */
export function NewPostSheet({open, onClose, partyId, agents, onPosted}: {open: boolean; onClose: () => void; partyId: string; agents: PartyAgent[]; onPosted: () => void}) {
  const t = useTheme();
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const post = async () => {
    setBusy(true);
    try {
      await partiesApi.post(partyId, title.trim(), body.trim());
      setTitle('');
      setBody('');
      onClose();
      onPosted();
    } catch (e) {
      Alert.alert('Could not post it', errorText(e));
    }
    setBusy(false);
  };
  return (
    <Sheet open={open} onClose={onClose} title="New post">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <Field accessibilityLabel="Post title" value={title} onChangeText={setTitle} placeholder="Title (optional)" autoCapitalize="sentences" />
        <View style={{height: 10}} />
        <Field accessibilityLabel="Post message" value={body} onChangeText={setBody} multiline placeholder="What should they know or do?" autoCapitalize="sentences" />
        <MentionBar text={body} onChange={setBody} agents={agents} />
        <Text style={{color: t.muted, fontSize: 13, marginTop: 6, marginBottom: 12}}>The coordinator answers, or whoever you tag with @.</Text>
        <Button label="Post" onPress={post} busy={busy} disabled={!body.trim()} />
      </View>
    </Sheet>
  );
}
