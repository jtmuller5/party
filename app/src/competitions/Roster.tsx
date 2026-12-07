import React, {useEffect, useState} from 'react';
import {Alert, Switch, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {Competition, CompetitionOptions, ModelChoice, competitionsApi} from '../api/competitions';
import {Sheet, SheetRow} from '../components/Sheet';
import {HeaderAction} from '../components/ui';
import {useTheme} from '../theme';

/** A model's context window is small enough that lean mode helps (2026-12-06: 64k or less). */
export const leanByDefault = (m: ModelChoice | null) => !!m && m.kind === 'gateway' && !!m.context && m.context <= 65536;

/**
 * ADD A COMPETITOR to a running (or finished) competition (2026-12-06: "I don't see a way to
 * add more agents once the competition starts"): the same models as a new competition, and
 * lean mode for a small context window. The runner reads the roster when a round starts,
 * so it joins from the next round.
 */
export function AddCompetitorSheet({
  open,
  onClose,
  projectId,
  slug,
  joinsFrom,
  onAdded,
}: {
  open: boolean;
  onClose: () => void;
  projectId: string;
  slug: string;
  joinsFrom: number;
  onAdded: (label: string, fresh?: Competition) => void;
}) {
  const t = useTheme();
  const [opts, setOpts] = useState<CompetitionOptions | null>(null);
  const [pick, setPick] = useState<ModelChoice | null>(null);
  const [lean, setLean] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open || opts) return;
    competitionsApi
      .options(projectId)
      .then(setOpts)
      .catch(e => Alert.alert('Party', errorText(e)));
  }, [open, opts, projectId]);
  useEffect(() => {
    if (open) setPick(null);
  }, [open]);

  const add = async () => {
    if (!pick) return;
    setBusy(true);
    try {
      const got = await competitionsApi.addCompetitor(projectId, slug, {
        model: pick.model,
        lean,
      });
      onAdded(got.label, got.competition);
      onClose();
    } catch (e) {
      Alert.alert('Party', errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Add a competitor"
      action={<HeaderAction label={busy ? 'Adding…' : 'Add'} disabled={!pick || busy} onPress={add} />}>
      <Text style={{color: t.muted, fontSize: 13, paddingHorizontal: 16, paddingBottom: 6}}>
        {`Joins from round ${joinsFrom}, on its own branch, with the brief, the rubric and the board.`}
      </Text>
      {(opts?.competitors ?? []).map(m => (
        <SheetRow
          key={`${m.kind}-${m.model}`}
          label={m.label}
          detail={m.kind === 'claude' ? 'Claude, through its CLI' : `${m.model}, through the gateway${m.context ? ` · ${Math.round(m.context / 1024)}k context` : ''}`}
          selected={pick?.kind === m.kind && pick?.model === m.model}
          onPress={() => {
            setPick(m);
            setLean(leanByDefault(m));
          }}
        />
      ))}
      <View style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 12}}>
        <View style={{flex: 1}}>
          <Text style={{color: t.text, fontSize: 15}}>Lean mode</Text>
          <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>For small context windows: a shorter prompt and careful reading.</Text>
        </View>
        <Switch accessibilityLabel="Lean mode (for small context windows)" value={lean} onValueChange={setLean} />
      </View>
    </Sheet>
  );
}
