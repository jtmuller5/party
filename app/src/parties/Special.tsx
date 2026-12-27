import React, {useEffect, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {Cpu, Crown, OctagonX, RotateCcw} from 'lucide-react-native';

import {errorText} from '../api/client';
import {ModelChange, partiesApi, Party, PartyUpdate} from '../api/parties';
import {Sheet} from '../components/Sheet';
import {Loading} from '../components/ui';
import {Note} from '../loops/loop/form';
import {useTheme} from '../theme';
import {ago} from '../units/stats';

const ICONS = {crash: OctagonX, review: RotateCcw, fire: Crown, model: Cpu};

/**
 * A MOMENT IN THE PARTY that is nobody's post: it crashed, the critics are done, it has a new
 * coordinator or its coordinator runs on another model. A card with a colour of its own, over
 * the coordinator's last word until it has spoken again.
 */
export function SpecialPost({update: u, party, onModels}: {update: PartyUpdate; party: Party; onModels: () => void}) {
  const t = useTheme();
  const kind = u.kind && u.kind in ICONS ? u.kind : 'model';
  const Icon = ICONS[kind];
  const color = {crash: t.error, review: t.ok, fire: t.warn, model: t.accent}[kind];
  // Only of the crash it is still in.
  const critics = kind === 'crash' && party.crashing ? party.critics : null;
  return (
    <View accessible={kind !== 'fire' && kind !== 'model'} accessibilityLabel={u.headline} style={{marginHorizontal: 16, marginVertical: 12, padding: 14, borderRadius: 14, borderWidth: 2, borderColor: color, backgroundColor: t.surface}}>
      <View style={{flexDirection: 'row'}}>
        <Icon color={color} size={20} style={{marginTop: 1}} />
        <Text style={{flex: 1, color: t.text, fontSize: 16, lineHeight: 22, fontWeight: '700', marginLeft: 10}}>{u.headline}</Text>
      </View>
      {!!u.body && <Text style={{color: t.text, fontSize: 15, lineHeight: 21, marginTop: 8}}>{u.body}</Text>}
      {!!critics && critics.of > 0 && (
        <View style={{marginTop: 12}}>
          <View style={{flexDirection: 'row', gap: 4}}>
            {Array.from({length: critics.of}, (_, i) => (
              <View key={i} style={{flex: 1, height: 6, borderRadius: 3, backgroundColor: i < critics.done ? color : t.line}} />
            ))}
          </View>
          <Text style={{color: t.muted, fontSize: 13, marginTop: 6}}>{`${critics.done} of ${critics.of} critics done`}</Text>
        </View>
      )}
      <View style={{flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', marginTop: 8}}>
        <Text style={{color: t.muted, fontSize: 13}}>{ago(u.created_at)}</Text>
        {(kind === 'fire' || kind === 'model') && (
          <Pressable accessibilityRole="button" accessibilityLabel="Model history" hitSlop={10} onPress={onModels}>
            <Text style={{color: t.accent, fontSize: 14, fontWeight: '600'}}>Model history</Text>
          </Pressable>
        )}
      </View>
    </View>
  );
}

const WHY: Record<ModelChange['reason'], (c: ModelChange) => string> = {
  start: c => (c.own_model !== c.to_model ? `Its own model was off${c.why ? `: ${c.why}` : ''}` : 'Started'),
  fired: () => 'New coordinator',
  picked: () => 'The setting was changed',
  off: c => `Its model was off${c.why ? `: ${c.why}` : ''}`,
  back: () => 'Its own model is on again',
};

/** EVERY CHANGE OF MODEL in a party, the newest first: who, from what to what, why, and for how many turns. */
export function ModelHistorySheet({open, onClose, party}: {open: boolean; onClose: () => void; party: Party}) {
  return (
    <Sheet open={open} onClose={onClose} title="Model history">
      {open && <History id={party.id} />}
    </Sheet>
  );
}

function History({id}: {id: string}) {
  const t = useTheme();
  const [rows, setRows] = useState<ModelChange[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    partiesApi.models(id).then(setRows, e => setError(errorText(e)));
  }, [id]);
  if (!rows && !error) return <Loading />;
  return (
    <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
      {!!error && <Note text={error} error />}
      {rows?.length === 0 && <Text style={{color: t.muted, fontSize: 15, lineHeight: 21}}>Nothing on record yet. It is kept from December 26, 2026 on, as agents start and change model.</Text>}
      {rows?.map(c => (
        <View key={c.id} style={{paddingVertical: 10}}>
          <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, fontWeight: '700'}}>
            {c.who}
          </Text>
          <Text style={{color: t.text, fontSize: 15, lineHeight: 21, marginTop: 2}}>{c.from_name && c.from_model !== c.to_model ? `${c.from_name} → ${c.to_name}` : c.to_name}</Text>
          <Text style={{color: t.faint, fontSize: 13, lineHeight: 18, marginTop: 2}}>
            {[WHY[c.reason]?.(c), `${c.turns} ${c.turns === 1 ? 'turn' : 'turns'} on it`, ago(c.created_at)].filter(Boolean).join(' · ')}
          </Text>
        </View>
      ))}
    </View>
  );
}
