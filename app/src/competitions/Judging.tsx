import React from 'react';
import {Pressable, Text, View} from 'react-native';

import {JudgeNow, Judging, batchText, elapsed, progressLine, pulse} from '../api/competitions';
import {useTheme} from '../theme';
import {StepRow} from './CompetitorScreen';

/**
 * THE JUDGING PANEL (2026-12-06: "It's hard to tell that scoring is actively happening"):
 * while a round is being judged, each judge at the top of the board: how long it has been
 * at it, whether its log is moving, how many of each entry's screenshots it has opened, and
 * its latest three steps. A tap opens its whole activity.
 */
export function JudgingPanel({judging, onOpen}: {judging: Judging; onOpen: (j: JudgeNow) => void}) {
  return (
    <View>
      {judging.judges.map(j => (
        <JudgeCard key={j.name} judge={j} what={judging.entries?.length ? batchText(judging.entries) : `round ${judging.round}`} onPress={() => onOpen(j)} />
      ))}
    </View>
  );
}

/** `what`: "round 3", or a rolling batch's entries ("P1 round 4, P3 round 2"). */
function JudgeCard({judge: j, what, onPress}: {judge: JudgeNow; what: string; onPress: () => void}) {
  const t = useTheme();
  const beat = j.exists ? pulse(j.active_at, j.finished) : null;
  const took = elapsed(j.started_at);
  const p = j.progress;
  const pct = p.total ? Math.round((p.seen / p.total) * 100) : 0;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Judge ${j.name}, scoring ${what}`}
      onPress={onPress}
      style={({pressed}) => ({
        backgroundColor: pressed ? t.surfaceHigh : t.accentSoft,
        borderRadius: 12,
        padding: 12,
        marginHorizontal: 4,
        marginBottom: 10,
      })}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        <Text numberOfLines={2} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '700'}}>
          {j.exists ? `${j.name} is scoring ${what}` : `${j.name} is about to score ${what}`}
        </Text>
        {!!beat && (
          <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: beat === 'working…' ? t.accent : t.warn, fontSize: 12, fontWeight: '700'}}>
            {beat}
          </Text>
        )}
      </View>
      <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginTop: 2}}>
        {[took ? `for ${took}` : null, j.exists ? `${j.tool_calls} tool calls` : null].filter(Boolean).join(' · ') || 'starting'}
      </Text>
      {p.total > 0 && (
        <>
          <Text numberOfLines={2} style={{color: t.text, fontSize: 13, marginTop: 8}}>
            {`Screenshots opened: ${p.seen} of ${p.total}`}
          </Text>
          <View style={{height: 4, borderRadius: 2, backgroundColor: t.surfaceHigh, marginTop: 4, overflow: 'hidden'}}>
            <View style={{width: `${pct}%`, height: 4, borderRadius: 2, backgroundColor: t.accent}} />
          </View>
          <Text numberOfLines={2} style={{color: t.muted, fontSize: 12, marginTop: 4}}>
            {progressLine(p)}
          </Text>
        </>
      )}
      {j.steps.length > 0 && (
        <View style={{marginTop: 6}} pointerEvents="none">
          {j.steps.slice(0, 3).map(s => (
            <StepRow key={s.n} step={s} compact />
          ))}
        </View>
      )}
    </Pressable>
  );
}
