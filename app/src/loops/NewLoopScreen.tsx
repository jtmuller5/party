import React, {useState} from 'react';
import {ActivityIndicator, Alert, ScrollView, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';

import {
  errorText,
  EVENTS_ONLY,
  hoursLabel,
  INTERVALS,
  LoopDetail,
  loopsApi,
  modelLabel,
  modelNote,
  REVIEW_OPTIONS,
  reviewEveryLabel,
} from '../api/loops';
import {Header, HeaderAction} from '../components/ui';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import {openLoopChat} from './openChat';
import LoopScreen from './LoopScreen';
import {Chips, Field, Heading, Note, Select, Toggle} from './loop/form';
import {modelOptions, useModels} from './loop/store';

/**
 * MAKING A LOOP in [projectId] (Loopland's new-loop page, which came from Gus's). The
 * settings that are choices stay choices: name, schedule, model, review cadence, session
 * kind. What the loop should DO is the first message to its builder chat, which writes
 * the LOOP.md and adds loaders, databases and scripts. The server makes every loop
 * PAUSED; with "Switch it on" the builder turns it on once it is set up. Left empty:
 * Create, and Switch it on starts a run.
 *
 * Loopland picked a folder on any machine here; in Party a loop is made from its project's
 * page, so the project is already known (and Party is one machine).
 */
export default function NewLoopScreen({
  projectId,
  projectName,
  onCreated,
}: {
  projectId: string;
  projectName?: string;
  onCreated?: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const models = useModels();
  const [name, setName] = useState('Loop');
  const [setup, setSetup] = useState('');
  const [hours, setHours] = useState(24);
  // '' is the model chats use (Settings, Models): the server's default, sent as nothing.
  const [model, setModel] = useState('');
  const [reviewEvery, setReviewEvery] = useState(10);
  const [persistent, setPersistent] = useState(true);
  // ON by default (2026-10-17): a loop made here is nearly always meant to run.
  const [switchOn, setSwitchOn] = useState(true);
  const [saving, setSaving] = useState(false);

  const hasSetup = setup.trim().length > 0;

  const builderMessage = (loopName: string) => {
    const kind = persistent ? 'one long-running session' : 'a fresh session each run';
    const end = switchOn
      ? 'When it is set up, switch it on (PATCH enabled: true) and tell me what you did. Do not start a run; the schedule will.'
      : 'Leave it paused when you are done; I will switch it on.';
    return [
      `I just made a loop called "${loopName}". Set it up. Here is what it should do:`,
      '',
      setup.trim(),
      '',
      `Already chosen in the app: ${hoursLabel(hours).toLowerCase()}, model ${modelLabel(models ?? [], model)}, ${kind}, a review run ${
        reviewEvery <= 0 ? 'never' : `every ${reviewEvery} runs`
      }. Change any of these only if the job needs it, and say so.`,
      'Write its LOOP.md, and add loaders, databases or scripts if the job needs them. Ask me first about anything you cannot work out.',
      end,
    ].join('\n');
  };

  /** Where to go once it exists: its builder chat when one is setting it up, else the loop. */
  const openAfter = (loop: LoopDetail, chatId?: string) => {
    onCreated?.();
    nav.pop();
    if (chatId) openLoopChat(nav, chatId, `Build: ${loop.name}`);
    else nav.push('loop', () => <LoopScreen id={loop.id} name={loop.name} onClose={onCreated} />);
  };

  const create = async () => {
    const loopName = name.trim() || 'Loop';
    setSaving(true);
    try {
      // Loops are created PAUSED by the server, always.
      let loop = await loopsApi.create(projectId, {
        name: loopName,
        hours,
        ...(model ? {model} : {}),
        review_every: reviewEvery,
        session: persistent ? 'persistent' : 'fresh',
      });
      let chatId: string | undefined;
      if (hasSetup) {
        chatId = (await loopsApi.builder(loop.id, builderMessage(loopName))).id;
      } else if (switchOn) {
        await loopsApi.set(loop.id, {enabled: true});
        loop = await loopsApi.run(loop.id);
      }
      openAfter(loop, chatId);
    } catch (e) {
      setSaving(false);
      Alert.alert('Could not create the loop', errorText(e));
    }
  };

  const intervals = [EVENTS_ONLY, ...INTERVALS];

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="New loop"
        subtitle={projectName ? `In ${projectName}` : undefined}
        actions={<HeaderAction label={hasSetup ? 'Create and set up' : 'Create'} disabled={saving} onPress={create} />}
      />
      <ScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 96}}>
        <Heading text="Name" first />
        <Field
          accessibilityLabel="Name"
          value={name}
          onChangeText={setName}
          autoCapitalize="sentences"
          placeholder="Build, Weekly review, Job search"
        />

        <Heading text="What should it do?" />
        <Field
          accessibilityLabel="What should it do?"
          value={setup}
          onChangeText={setSetup}
          multiline
          autoCapitalize="sentences"
          placeholder="Find counselling jobs near Arlington every morning, keep them in a list, and email me the new ones."
        />
        <Note text="Sent to a chat that sets the loop up: its instructions, scripts and databases. Leave it empty to set it up yourself." />

        <Heading text="How often" />
        <Chips options={intervals.map(h => ({value: h, label: hoursLabel(h)}))} value={hours} onChange={setHours} />

        <Heading text="Model" />
        <Select title="Model" value={model} options={modelOptions(models, model)} onChange={setModel} />
        <Note text={modelNote(model, modelLabel(models ?? [], model))} />

        <Heading text="Review runs" />
        <Chips options={REVIEW_OPTIONS.map(n => ({value: n, label: reviewEveryLabel(n)}))} value={reviewEvery} onChange={setReviewEvery} />
        <Note text="An extra run after every N normal ones that improves the loop itself." />

        <View style={{marginTop: 16}}>
          <Toggle
            title="Persistent session"
            detail="One long-running session you can chat with between check-ins"
            value={persistent}
            onChange={setPersistent}
          />
          <Toggle
            title="Switch it on"
            detail={hasSetup ? 'Once the chat has set it up. Off leaves it paused.' : 'Turns it on and runs it now. Off makes it paused.'}
            value={switchOn}
            onChange={setSwitchOn}
          />
        </View>
        {saving && <ActivityIndicator color={t.accent} style={{marginTop: 16}} />}
      </ScrollView>
    </View>
  );
}
