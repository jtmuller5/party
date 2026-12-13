import React, {useEffect, useState} from 'react';
import {Alert, Pressable, ScrollView, Switch, Text, TextInput, View} from 'react-native';
import {ChevronDown, Plus, X} from 'lucide-react-native';

import {errorText} from '../api/client';
import {CompetitionOptions, Game, ModelChoice, competitionsApi} from '../api/competitions';
import {ModelRows} from './Roster';
import {Sheet, SheetRow} from '../components/Sheet';
import {ErrorNote, Header, HeaderAction, Loading} from '../components/ui';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import CompetitionScreen, {useLast} from './CompetitionScreen';

/** At most this many competitors (the roster's own limit). */
const MAX = 12;

const FALLBACK: CompetitionOptions = {
  competitors: ['opus', 'sonnet', 'fable', 'haiku'].map(m => ({kind: 'claude', model: m, label: `Claude ${m[0].toUpperCase()}${m.slice(1)}`})),
  judges: [
    ...['opus', 'sonnet', 'fable', 'haiku'].map(m => ({model: m, label: `Claude ${m[0].toUpperCase()}${m.slice(1)}`})),
    {model: 'human', label: "Me (I'll rank them)"},
  ],
  defaults: {judge: 'fable', rounds: 3, target: 9, minutes: 60},
};

/**
 * A NEW COMPETITION (2026-12-06: "I don't see a way to create a new competition"): what to
 * build and how to judge it in your own words, 2 to 4 competitors, a judge, and how long it
 * runs. Create scaffolds it and starts a chat that finishes the setup (a full brief, a
 * weighted rubric, a harness); the board shows that chat until it is ready to start.
 */
export default function NewCompetitionScreen({projectId, onCreated}: {projectId: string; onCreated?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [opts, setOpts] = useState<CompetitionOptions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [build, setBuild] = useState('');
  const [judgeBy, setJudgeBy] = useState('');
  const [roster, setRoster] = useState<ModelChoice[]>([]);
  const [judge, setJudge] = useState('fable');
  const [rounds, setRounds] = useState('3');
  const [target, setTarget] = useState('9.0');
  const [minutes, setMinutes] = useState('60');
  const [picking, setPicking] = useState<number | 'judge' | 'research' | 'format' | 'game' | null>(null);
  // Bracket: the competitors write bots for one of the project's 1v1 games (games/<name>/), and
  // the bots play a knockout bracket, best of N, with a review window between levels. No judge.
  const [format, setFormat] = useState<'standard' | 'bracket'>('standard');
  const [game, setGame] = useState<Game | null>(null);
  const [bestOf, setBestOf] = useState('3');
  const [review, setReview] = useState('30');
  const [busy, setBusy] = useState(false);
  const [bestBall, setBestBall] = useState(false);
  const [rolling, setRolling] = useState(false);
  const [research, setResearch] = useState(false);
  // The researcher: any model on the gateway's list, as for a competitor (Claude Opus until picked).
  const [researcher, setResearcher] = useState<ModelChoice | null>(null);
  const [autoStart, setAutoStart] = useState(true);
  // What the picker shows while it slides away: the one that was open, not the other.
  const shownPick = useLast(picking);

  useEffect(() => {
    (async () => {
      let o = FALLBACK;
      try {
        const got = await competitionsApi.options(projectId);
        if (got?.competitors?.length) o = got;
      } catch (e) {
        setError(errorText(e));
      }
      setOpts(o);
      setJudge(o.defaults.judge);
      setRounds(String(o.defaults.rounds));
      setTarget(o.defaults.target.toFixed(1));
      setMinutes(String(o.defaults.minutes));
      // Claude against the first local model, when there is one; else two Claudes.
      const first = o.competitors.find(c => c.kind === 'claude' && c.model === 'opus') ?? o.competitors[0];
      const second = o.competitors.find(c => c.kind === 'gateway') ?? o.competitors.find(c => c !== first) ?? first;
      setRoster([first, second]);
    })();
  }, [projectId]);

  const bracket = format === 'bracket';
  const create = async () => {
    setBusy(true);
    try {
      const got = await competitionsApi.create(projectId, bracket ? {
        title: title.trim(),
        build: '',
        judge_by: '',
        competitors: roster.map(c => ({kind: c.kind, model: c.model})),
        judge: 'fable',
        rounds: 1,
        target: 10,
        minutes: parseInt(minutes, 10) || 60,
        format: 'bracket',
        game: game?.name ?? '',
        best_of: parseInt(bestOf, 10) || 3,
        review_minutes: parseInt(review, 10) || 30,
        auto_start: autoStart,
      } : {
        title: title.trim(),
        build: build.trim(),
        judge_by: judgeBy.trim(),
        competitors: roster.map(c => ({kind: c.kind, model: c.model})),
        judge,
        rounds: parseInt(rounds, 10) || 3,
        target: parseFloat(target) || 9,
        minutes: parseInt(minutes, 10) || 60,
        best_ball: bestBall,
        // A person judges a whole round at once: rolling rounds do not apply.
        rolling: judge === 'human' ? false : rolling,
        research,
        ...(research && shownResearcher ? {research_model: shownResearcher.model, research_kind: shownResearcher.kind} : {}),
        auto_start: autoStart,
      });
      onCreated?.();
      nav.pop();
      nav.push(`competition-${got.slug}`, () => <CompetitionScreen projectId={projectId} slug={got.slug} title={title.trim()} />);
    } catch (e) {
      Alert.alert('Party', errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const field = {
    color: t.text,
    backgroundColor: t.surfaceHigh,
    borderRadius: 12,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 15,
  } as const;
  const label = (text: string, hint?: string) => (
    <View style={{marginTop: 16, marginBottom: 6}}>
      <Text style={{color: t.text, fontSize: 14, fontWeight: '700'}}>{text}</Text>
      {!!hint && <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>{hint}</Text>}
    </View>
  );
  const ready = !!title.trim() && roster.length >= 2 && (bracket ? !!game : !!build.trim());
  const games = opts?.games ?? [];
  const judgeName = opts?.judges.find(j => j.model === judge)?.label ?? judge;
  const shownResearcher = researcher ?? opts?.competitors.find(c => c.kind === 'claude' && c.model === 'opus') ?? opts?.competitors[0] ?? null;
  const researcherName = shownResearcher?.label ?? 'Claude Opus';

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="New competition"
        actions={<HeaderAction label={busy ? 'Creating…' : 'Create'} disabled={!ready || busy} onPress={create} />}
      />
      {!opts ? (
        error ? <ErrorNote text={error} /> : <Loading />
      ) : (
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding: 16, paddingTop: 0, paddingBottom: insets.bottom + 96}}>
          {label('Title')}
          <TextInput accessibilityLabel="Title" value={title} onChangeText={setTitle} placeholder="Most accurate human model" placeholderTextColor={t.faint} style={field} />

          {label('Format')}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Format: ${bracket ? 'Bracket' : 'Standard'}`}
            onPress={() => setPicking('format')}
            style={[field, {flexDirection: 'row', alignItems: 'center'}]}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15}}>
              {bracket ? 'Bracket: bots play a 1v1 game' : 'Standard: judged rounds'}
            </Text>
            <ChevronDown color={t.muted} size={18} />
          </Pressable>

          {bracket && (
            <>
              {label('Game', 'A folder in games/ with its engine, rules and baseline bots.')}
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Game: ${game?.title ?? 'pick one'}`}
                onPress={() => setPicking('game')}
                style={[field, {flexDirection: 'row', alignItems: 'center'}]}>
                <Text numberOfLines={1} style={{flex: 1, color: game ? t.text : t.faint, fontSize: 15}}>
                  {game?.title ?? 'Pick a game'}
                </Text>
                <ChevronDown color={t.muted} size={18} />
              </Pressable>
            </>
          )}

          {!bracket && (<>
          {label('What to build', 'The task, in your words. The setup chat turns it into the full brief.')}
          <TextInput
            accessibilityLabel="What to build"
            value={build}
            onChangeText={setBuild}
            multiline
            placeholder="The body the exercise viewer draws from its joints: accurate and readable"
            placeholderTextColor={t.faint}
            style={[field, {minHeight: 96, textAlignVertical: 'top'}]}
          />

          {label('How to judge it', 'What good looks like. It becomes the weighted rubric.')}
          <TextInput
            accessibilityLabel="How to judge it"
            value={judgeBy}
            onChangeText={setJudgeBy}
            multiline
            placeholder="Smoothness, movement accuracy, muscle highlighting"
            placeholderTextColor={t.faint}
            style={[field, {minHeight: 80, textAlignVertical: 'top'}]}
          />
          </>)}

          {label('Competitors', bracket ? `2 to ${MAX}. Each writes its own bot; 8 fill a three-level bracket.` : `2 to ${MAX}. Each builds its own entry on its own branch.`)}
          {roster.map((c, i) => (
            <View key={i} style={{flexDirection: 'row', alignItems: 'center', marginBottom: 8}}>
              <Text numberOfLines={1} style={{width: 30, color: t.muted, fontWeight: '700'}}>
                {`P${i + 1}`}
              </Text>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Competitor P${i + 1}: ${c.label}`}
                onPress={() => setPicking(i)}
                style={[field, {flex: 1, flexDirection: 'row', alignItems: 'center'}]}>
                <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15}}>
                  {c.label}
                </Text>
                <Text numberOfLines={1} style={{flexShrink: 0, color: t.faint, fontSize: 12, marginHorizontal: 6}}>
                  {c.group ?? (c.kind === 'claude' ? 'Claude' : 'Local')}
                </Text>
                <ChevronDown color={t.muted} size={18} />
              </Pressable>
              {roster.length > 2 && (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Remove P${i + 1}`}
                  hitSlop={8}
                  onPress={() => setRoster(r => r.filter((_, j) => j !== i))}
                  style={{paddingLeft: 8}}>
                  <X color={t.muted} size={20} />
                </Pressable>
              )}
            </View>
          ))}
          {roster.length < MAX && (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Add a competitor"
              onPress={() => setRoster(r => [...r, opts.competitors.find(c => !r.includes(c)) ?? opts.competitors[0]])}
              style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 6}}>
              <Plus color={t.accent} size={18} />
              <Text numberOfLines={1} style={{flex: 1, color: t.accent, fontWeight: '600', marginLeft: 6}}>
                Add a competitor
              </Text>
            </Pressable>
          )}

          {bracket ? (
            <>
              {label('How long')}
              <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 10}}>
                {[
                  {k: 'Best of', v: bestOf, set: setBestOf},
                  {k: 'Build minutes', v: minutes, set: setMinutes},
                  {k: 'Review minutes', v: review, set: setReview},
                ].map(f => (
                  <View key={f.k} style={{flexGrow: 1, flexBasis: 90}}>
                    <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginBottom: 4}}>
                      {f.k}
                    </Text>
                    <TextInput accessibilityLabel={f.k} value={f.v} onChangeText={f.set} keyboardType="number-pad" style={field} />
                  </View>
                ))}
              </View>
              <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 16}}>
                <View style={{flex: 1}}>
                  <Text style={{color: t.text, fontSize: 14, fontWeight: '700'}}>Start right away</Text>
                  <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>The build begins as soon as it is created.</Text>
                </View>
                <Switch accessibilityLabel="Start right away" value={autoStart} onValueChange={setAutoStart} />
              </View>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 14}}>
                No judge: every bot must pass the gate (beat the random bot), a qualifier seeds the bracket, and each match is best of {bestOf || '3'}. Winners get a review window with their replays before the next level.
              </Text>
            </>
          ) : (<>
          {label('Judge', 'A Claude model: it reads the screenshots.')}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Judge: ${judgeName}`}
            onPress={() => setPicking('judge')}
            style={[field, {flexDirection: 'row', alignItems: 'center'}]}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15}}>
              {judgeName}
            </Text>
            <ChevronDown color={t.muted} size={18} />
          </Pressable>

          {label('How long')}
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 10}}>
            {[
              {k: 'Rounds', v: rounds, set: setRounds, kb: 'number-pad' as const},
              {k: 'Target score', v: target, set: setTarget, kb: 'decimal-pad' as const},
              {k: 'Minutes a round', v: minutes, set: setMinutes, kb: 'number-pad' as const},
            ].map(f => (
              <View key={f.k} style={{flexGrow: 1, flexBasis: 90}}>
                <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, marginBottom: 4}}>
                  {f.k}
                </Text>
                <TextInput accessibilityLabel={f.k} value={f.v} onChangeText={f.set} keyboardType={f.kb} style={field} />
              </View>
            ))}
          </View>
          <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 16}}>
            <View style={{flex: 1}}>
              <Text style={{color: t.text, fontSize: 14, fontWeight: '700'}}>Best ball</Text>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>
                Everyone starts each round from the leader's code. Raises the floor, cuts diversity: best in later rounds.
              </Text>
            </View>
            <Switch accessibilityLabel="Best ball: everyone starts each round from the leader" value={bestBall} onValueChange={setBestBall} />
          </View>
          <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 16}}>
            <View style={{flex: 1}}>
              <Text style={{color: t.text, fontSize: 14, fontWeight: '700'}}>Research first</Text>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>
                A researcher searches the web, doubts everything and maps the possible approaches. Each competitor starts round 1 from a different one.
              </Text>
            </View>
            <Switch accessibilityLabel="Research first: map the approaches, one starting point each" value={research} onValueChange={setResearch} />
          </View>
          {research && (
            <>
              {label('Researcher', 'Any model on your list. A Claude model searches the web best.')}
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Researcher: ${researcherName}`}
                onPress={() => setPicking('research')}
                style={[field, {flexDirection: 'row', alignItems: 'center'}]}>
                <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15}}>
                  {researcherName}
                </Text>
                <ChevronDown color={t.muted} size={18} />
              </Pressable>
            </>
          )}
          {judge === 'human' ? (
            <Text style={{color: t.faint, fontSize: 12, marginTop: 16}}>
              You judge each round: when its entries are built, For you tells you, and you score each one with a slider. The next round starts when you submit.
            </Text>
          ) : (
          <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 16}}>
            <View style={{flex: 1}}>
              <Text style={{color: t.text, fontSize: 14, fontWeight: '700'}}>Rolling rounds</Text>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>
                Each competitor builds and is judged at its own pace, so fast models get more rounds. Scores are compared across batches, not one round.
              </Text>
            </View>
            <Switch accessibilityLabel="Rolling rounds: each competitor at its own pace" value={rolling} onValueChange={setRolling} />
          </View>
          )}
          <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 16}}>
            <View style={{flex: 1}}>
              <Text style={{color: t.text, fontSize: 14, fontWeight: '700'}}>Start automatically when setup is done</Text>
              <Text style={{color: t.faint, fontSize: 12, marginTop: 2}}>The first round begins as soon as the setup chat marks it ready.</Text>
            </View>
            <Switch accessibilityLabel="Start automatically when setup is done" value={autoStart} onValueChange={setAutoStart} />
          </View>
          <Text style={{color: t.faint, fontSize: 12, marginTop: 14}}>
            Create starts a chat in this project that writes the full brief, the rubric and a harness. Start the competition once it says ready.
          </Text>
          </>)}
        </ScrollView>
      )}
      <Sheet
        open={picking !== null}
        onClose={() => setPicking(null)}
        title={
          shownPick === 'judge'
            ? 'Judge'
            : shownPick === 'research'
            ? 'Researcher'
            : shownPick === 'format'
            ? 'Format'
            : shownPick === 'game'
            ? 'Game'
            : shownPick !== null
            ? `Competitor P${shownPick + 1}`
            : ''
        }>
        {shownPick === 'format' ? (
          <>
            <SheetRow label="Standard" detail="Agents build an entry; judges score each round." selected={!bracket} onPress={() => { setFormat('standard'); setPicking(null); }} />
            <SheetRow
              label="Bracket"
              detail={games.length ? 'Agents write bots for a 1v1 game; the bots play a knockout bracket.' : 'This project has no games/ folder with a game in it.'}
              selected={bracket}
              disabled={!games.length}
              onPress={() => {
                setFormat('bracket');
                if (!game && games.length) setGame(games[0]);
                setPicking(null);
              }}
            />
          </>
        ) : shownPick === 'game' ? (
          games.map(g => (
            <SheetRow key={g.name} label={g.title} detail={g.summary || g.name} selected={game?.name === g.name} onPress={() => { setGame(g); setPicking(null); }} />
          ))
        ) : shownPick === 'research'
          ? opts && (
              <ModelRows
                options={opts.competitors}
                selected={shownResearcher}
                onPick={c => {
                  setResearcher(c);
                  setPicking(null);
                }}
              />
            )
          : shownPick === 'judge'
          ? opts?.judges.map(j => (
              <SheetRow
                key={j.model}
                label={j.label}
                selected={j.model === judge}
                onPress={() => {
                  setJudge(j.model);
                  setPicking(null);
                }}
              />
            ))
          : opts && (
              <ModelRows
                options={opts.competitors}
                selected={typeof shownPick === 'number' ? roster[shownPick] : null}
                onPick={c => {
                  const i = shownPick as number;
                  setRoster(r => r.map((x, j) => (j === i ? c : x)));
                  setPicking(null);
                }}
              />
            )}
      </Sheet>
    </View>
  );
}
