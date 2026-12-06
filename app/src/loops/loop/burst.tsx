import React, {useEffect, useState} from 'react';
import {View} from 'react-native';

import {LoopDetail, loopsApi} from '../../api/loops';
import {Sheet} from '../../components/Sheet';
import {Button, Chips, Field, Heading, Note} from './form';
import {LoopStore} from './store';

const COUNTS = [2, 3, 5, 10];

/** "Off", or "3 of 5 left": what the settings row says. */
export const burstSummary = (l: LoopDetail) =>
  (l.burst_total ?? 0) > 0 ? `${l.burst_left ?? 0} of ${l.burst_total} runs left` : 'Back to back, then as it was';

/**
 * RUN IT SEVERAL TIMES (POST /loops/{id}/burst, the user 2026-09-10: "for when I want to turn
 * a loop on, but only for a specific amount of time"): N runs back to back, then the loop
 * goes back to its schedule, or off if it was paused. A goal typed here goes into those
 * runs only. While one is going, the sheet stops it.
 */
export function BurstSheet({open, store, onClose}: {open: boolean; store: LoopStore; onClose: () => void}) {
  const l = store.get().loop;
  const max = l?.max_burst ?? 10;
  const going = (l?.burst_total ?? 0) > 0;
  const [runs, setRuns] = useState(3);
  const [goal, setGoal] = useState('');
  useEffect(() => {
    if (open) setGoal(l?.burst_goal ?? '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const go = async (n: number) => {
    onClose();
    await store.apply(() => loopsApi.burst(store.id, n, n ? goal.trim() : undefined));
  };
  return (
    <Sheet open={open} onClose={onClose} title="Run several times" scroll>
      <View style={{paddingHorizontal: 16, paddingTop: 4}}>
        {going && <Note text={`${l?.burst_left ?? 0} of ${l?.burst_total} runs left. Stop lets the run in flight finish.`} />}
        <Heading text="How many runs" first={!going} />
        <Chips options={COUNTS.filter(n => n <= max).map(n => ({value: n, label: `${n} runs`}))} value={runs} onChange={setRuns} />
        <Heading text="Goal for these runs" />
        <Field
          accessibilityLabel="Goal for these runs"
          value={goal}
          onChangeText={setGoal}
          multiline
          autoCapitalize="sentences"
          placeholder="Optional: the one thing to get done"
        />
        <Note text="Each run starts when the last one ends. Afterwards the loop goes back to its schedule, or off if it was paused." />
        <View style={{flexDirection: 'row', justifyContent: 'flex-end', marginTop: 16}}>
          {going && <Button label="Stop" kind="text" onPress={() => go(0)} />}
          <Button label={going ? `Restart with ${runs}` : `Start ${runs} runs`} onPress={() => go(runs)} />
        </View>
      </View>
    </Sheet>
  );
}
