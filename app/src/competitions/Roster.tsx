import React, {useEffect, useState} from 'react';
import {Alert, Switch, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {Competition, CompetitionOptions, JoinNote, ModelChoice, choiceDetail, choiceId, competitionsApi} from '../api/competitions';
import {Sheet, SheetRow} from '../components/Sheet';
import {HeaderAction} from '../components/ui';
import {useTheme} from '../theme';

const GROUP_ORDER = ['Claude', 'Codex', 'Gemini', 'Local'];

/** The models to pick from, under their provider's heading, as the gateway groups them. */
export function ModelRows({
  options,
  selected,
  onPick,
}: {
  options: ModelChoice[];
  selected?: Pick<ModelChoice, 'kind' | 'model'> | null;
  onPick: (m: ModelChoice) => void;
}) {
  const t = useTheme();
  const groups = [...new Set(options.map(m => m.group ?? 'Other'))].sort(
    (a, b) => (GROUP_ORDER.indexOf(a) + 1 || 99) - (GROUP_ORDER.indexOf(b) + 1 || 99),
  );
  return (
    <>
      {groups.map(g => (
        <View key={g}>
          <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', paddingHorizontal: 16, paddingTop: 10, paddingBottom: 2}}>
            {g}
          </Text>
          {options
            .filter(m => (m.group ?? 'Other') === g)
            .map(m => (
              <SheetRow
                key={`${m.kind}-${m.model}`}
                label={m.label}
                detail={choiceDetail(m)}
                selected={selected?.kind === m.kind && selected?.model === m.model}
                onPress={() => onPick(m)}
              />
            ))}
        </View>
      ))}
    </>
  );
}

/** "Joins next season (season 4)": the server's join line, capitalised (before it says, the next round). */
export const joinLine = (join: JoinNote | null | undefined) =>
  join?.when ? join.when.charAt(0).toUpperCase() + join.when.slice(1) : 'Joins from the next round';

/** A model's context window is small enough that lean mode helps (2026-12-06: 64k or less). */
export const leanByDefault = (m: ModelChoice | null) => !!m && m.kind === 'gateway' && !!m.context && m.context <= 65536;

/**
 * ADD A COMPETITOR to a running (or finished) competition (2026-12-06: "I don't see a way to
 * add more agents once the competition starts"): the same models as a new competition, and
 * lean mode for a small context window. When it plays is the server's `join` line: a
 * bracket takes roster changes at the next season, an arena at the next round boundary,
 * anything else at the next round (2026-12-13: Sonnet and Astra added mid-season never played).
 */
export function AddCompetitorSheet({
  open,
  onClose,
  projectId,
  slug,
  join,
  onAdded,
}: {
  open: boolean;
  onClose: () => void;
  projectId: string;
  slug: string;
  join: JoinNote | null | undefined;
  onAdded: (label: string, fresh?: Competition, joins?: string) => void;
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
        model: choiceId(pick),
        lean: pick.kind === 'gateway' ? lean : undefined,
      });
      onAdded(got.label, got.competition, got.joins_text);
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
        {`${joinLine(join)}, on its own branch, with the brief, the rubric and the board.${join?.wait ? ` ${join.wait}` : ''}`}
      </Text>
      <ModelRows
        options={opts?.competitors ?? []}
        selected={pick}
        onPick={m => {
          setPick(m);
          setLean(leanByDefault(m));
        }}
      />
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
