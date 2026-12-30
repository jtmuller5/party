import React, {useEffect, useRef, useState} from 'react';
import {Alert, ScrollView, Text, View} from 'react-native';
import {ScrollText} from 'lucide-react-native';

import {errorText} from '../api/client';
import {AgentDraft, AgentFields, roleLabel, ROLES, RosterAgent, rosterApi, withTags} from '../api/roster';
import {Header, HeaderAction, IconAction} from '../components/ui';
import {Button, Chips, Field, Heading, Note, Select, SelectMany} from '../loops/loop/form';
import {modelOptions, useModels} from '../loops/loop/store';
import {useTooSmall} from './pieces';
import {openLoopChat} from '../loops/openChat';
import {useNav} from '../nav';
import {usePartyData} from '../store';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {Figure} from './Figure';
import {drawnLook, Look, lookFrom} from './look';
import {LookSheet} from './LookSheet';
import {Notes, PromptProposal, Retros, Skills, useLearned} from './Learned';
import {TagsField} from './TagsField';
import {AgentMemory} from './Memory';
import type {PartyAgent} from '../api/parties';

type Fields = AgentFields & {look: Look; tags: string[]; pins: string[]; voice: string};

/**
 * ONE OF YOUR AGENTS, or a new one. A new one can be described in a sentence: the server
 * writes the name, the role, the prompt and the tags, but none that you filled in yourself. With
 * [from] it is one a party's coordinator made, to keep: written from what it did there.
 */
export default function AgentScreen({agent, from, session, onSaved, onRetired}: {agent?: RosterAgent; /** Its chat in the party this was opened from. */ session?: string; from?: {partyId: string; member: PartyAgent}; onSaved: (a: RosterAgent) => void; onRetired?: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const models = useModels();
  const [f, setF] = useState<Fields>(() => (agent ? {tags: agent.tags ?? [], pins: agent.pins ?? [], voice: agent.voice ?? '', name: agent.name, role: agent.role, prompt: agent.prompt, model: agent.model, look: lookFrom(agent.id, agent.look)} : {tags: [], pins: [], voice: '', name: '', role: from?.member.role ?? 'engineer', prompt: '', model: '', look: drawnLook(from?.member.id ?? String(Math.random()))}));
  const {projects} = usePartyData();
  const small = useTooSmall();
  const gone = models?.find(m => m.id === f.model)?.unavailable;
  const [about, setAbout] = useState('');
  const [writing, setWriting] = useState(false);
  const [dressing, setDressing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [typed, setTyped] = useState('');
  const learned = useLearned(agent?.id);
  const set = (c: Partial<Fields>) => setF(v => ({...v, ...c}));

  // What the user filled in, which "Fill in the rest" leaves alone. Emptied again, it may be filled.
  // By reference, so what is typed while it is being written counts too.
  const mine = useRef(new Set<keyof AgentDraft>()).current;
  const setMine = (c: Partial<AgentDraft>) => {
    for (const k of Object.keys(c) as (keyof AgentDraft)[]) {
      if (c[k]?.length) mine.add(k);
      else mine.delete(k);
    }
    set(c);
  };
  const tagTyped = useRef('');
  tagTyped.current = typed;

  const write = async () => {
    setWriting(true);
    try {
      const role = mine.has('role') ? `\n\nIts role is ${f.role}.` : '';
      const got = await (from ? rosterApi.draftFrom(from.partyId, from.member.id) : rosterApi.draft(about.trim() + role));
      setF(v => ({
        ...v,
        name: mine.has('name') ? v.name : got.name,
        role: mine.has('role') ? v.role : got.role,
        prompt: mine.has('prompt') ? v.prompt : got.prompt,
        voice: mine.has('voice') ? v.voice : got.voice ?? '',
        tags: mine.has('tags') || tagTyped.current.trim() ? v.tags : got.tags ?? [],
      }));
    } catch (e) {
      Alert.alert('Could not write it', errorText(e));
    }
    setWriting(false);
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => void (from && write()), []);
  const save = async () => {
    setSaving(true);
    try {
      const fields = {...f, name: f.name.trim(), prompt: f.prompt.trim(), voice: f.voice.trim(), tags: withTags(f.tags, typed)};
      const saved = agent ? await rosterApi.change(agent.id, fields) : from ? await rosterApi.keep(from.partyId, from.member.id, fields) : await rosterApi.add(fields);
      nav.pop();
      onSaved(saved);
    } catch (e) {
      setSaving(false);
      Alert.alert('Could not save the agent', errorText(e));
    }
  };
  const retire = () =>
    Alert.alert(`Retire ${agent!.name}?`, 'It leaves your agents, with its level. It stays in the parties it is in.', [
      {text: 'Cancel', style: 'cancel'},
      {
        text: 'Retire',
        style: 'destructive',
        onPress: async () => {
          try {
            await rosterApi.retire(agent!.id);
            nav.pop();
            onRetired?.();
          } catch (e) {
            Alert.alert('Could not retire it', errorText(e));
          }
        },
      },
    ]);

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={agent ? agent.name : from ? `Add ${from.member.name}` : 'New agent'} subtitle={writing && from ? 'Writing it from what it did…' : undefined} actions={
          <>
            {agent && !!session && <IconAction icon={ScrollText} label="Its session in this party" onPress={() => openLoopChat(nav, session, agent.name)} />}
            <HeaderAction label={saving ? 'Saving…' : 'Save'} disabled={saving || writing || !f.name.trim()} onPress={save} />
          </>
        } />
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 48}}>
        {!!from && <Text style={{color: t.muted, fontSize: 14, lineHeight: 20, marginBottom: 18}}>It joins your agents with the experience it has so far, and goes on with its work in this party under its new name.</Text>}
        {!agent && !from && (
          <View style={{marginBottom: 22}}>
            <Heading text="Describe it" first />
            <Field
              accessibilityLabel="Describe the agent"
              value={about}
              onChangeText={setAbout}
              multiline
              style={{minHeight: 80}}
              autoCapitalize="sentences"
              placeholder="A picky tester called Max who tries every screen on a small phone."
            />
            <View style={{height: 10}} />
            <Button label="Fill in the rest" onPress={write} busy={writing} disabled={!about.trim()} />
          </View>
        )}
        <View style={{flexDirection: 'row', alignItems: 'center', marginBottom: 14}}>
          <Figure look={f.look} width={108} height={102} />
          <View style={{flex: 1, marginLeft: 14, alignItems: 'flex-start'}}>
            {agent && (
              <View style={{alignSelf: 'stretch', marginBottom: 10}}>
                <Level agent={agent} color={t.text} soft={t.muted} track={t.surfaceHigh} bar={t.accent} />
              </View>
            )}
            <Button kind="outline" label="Change its look" onPress={() => setDressing(true)} />
          </View>
        </View>
        <Field label="Name" value={f.name} onChangeText={name => setMine({name})} maxLength={24} autoCapitalize="words" placeholder="Max" />
        <Note text={`Tag it in a party as @${f.name.trim() || 'Max'}.`} />
        <Heading text="Role" />
        <Chips options={ROLES} value={f.role} onChange={role => setMine({role})} />
        <Note text={ROLES.find(r => r.value === f.role)!.detail} />
        <Heading text="Tags" />
        <TagsField tags={f.tags} onChange={tags => setMine({tags})} typed={typed} onType={setTyped} />
        <Heading text="Pinned to" />
        <SelectMany
          title="Pinned to"
          none="No project"
          values={f.pins}
          options={projects.filter(p => !p.archived || f.pins.includes(p.id)).map(p => ({value: p.id, label: p.name}))}
          onChange={pins => set({pins})}
        />
        <Note text="It is ticked by itself when you throw a party there. You can still take it anywhere." />
        <Heading text="How it works" />
        <Field accessibilityLabel="Prompt" value={f.prompt} onChangeText={prompt => setMine({prompt})} multiline autoCapitalize="sentences" placeholder="You test on a small phone first. You report what you saw, with the steps to see it again." />
        <Note text="It reads this on every turn, in every party." />
        {agent && learned.data?.prompt && <PromptProposal agent={agent} proposal={learned.data.prompt} onAnswered={learned.load} onUsed={prompt => set({prompt})} />}
        <Heading text="Voice" />
        <Voice voice={f.voice} onChange={voice => setMine({voice})} />
        <Heading text="Model" />
        <Select
          title="Model"
          value={f.model}
          options={modelOptions(models, f.model).map(o => (o.value ? {...o, detail: small(o.value) || undefined, disabled: !!small(o.value)} : {...o, label: 'As the party sets for its role'}))}
          onChange={model => set({model})}
        />
        <Note text={gone ? `${gone.replace(/\.$/, '')}. Until it is back, this agent runs on the party's model for its role.` : "If it is ever off, the agent runs on the party's model for its role until it is back."} />
        {agent && (
          <>
            <Heading text="Skills" />
            <Skills agent={agent} learned={learned} />
            <Heading text="Notes to itself" />
            <Notes agent={agent} learned={learned} />
            <Retros learned={learned} />
            <Heading text="What the coordinator remembers" />
            <AgentMemory agent={agent} />
          </>
        )}
        {agent && (
          <View style={{marginTop: 36}}>
            <Button kind="outline" danger label="Retire" onPress={retire} />
          </View>
        )}
      </ScrollView>
      <LookSheet open={dressing} onClose={() => setDressing(false)} look={f.look} onChange={look => set({look})} />
    </View>
  );
}

/** How it sounds to you, and a line of it to hear. */
function Voice({voice, onChange}: {voice: string; onChange: (v: string) => void}) {
  const t = useTheme();
  const [sample, setSample] = useState<{of: string; text: string}>();
  const [busy, setBusy] = useState(false);
  const own = voice.trim();
  const hear = async () => {
    setBusy(true);
    try {
      setSample({of: own, text: (await rosterApi.voiceSample(own)).text});
    } catch (e) {
      Alert.alert('Could not try the voice', errorText(e));
    }
    setBusy(false);
  };
  return (
    <>
      <Field accessibilityLabel="Voice" style={{minHeight: 72}} value={voice} onChangeText={onChange} multiline maxLength={500} autoCapitalize="sentences" placeholder="A dry old sea captain who has seen worse storms." />
      <Note text="How its posts sound to you. The agents still read its own words." />
      {!!own && (
        <View style={{marginTop: 10, alignItems: 'flex-start'}}>
          {sample?.of === own && <Text style={{color: t.text, fontSize: 15, lineHeight: 22, fontStyle: 'italic', marginBottom: 10}}>{sample.text}</Text>}
          <Button kind="outline" label={sample?.of === own ? 'Hear another' : 'Hear it'} onPress={hear} busy={busy} />
        </View>
      )}
    </>
  );
}

/** Its level, how far the next one is, and what it has done. */
export function Level({agent: a, color, soft, track, bar}: {agent: RosterAgent; color: string; soft: string; track: string; bar: string}) {
  const part = Math.min(1, Math.max(0, (a.xp - a.xp_level) / Math.max(1, a.xp_next - a.xp_level)));
  return (
    <View style={{alignSelf: 'stretch'}}>
      <Text numberOfLines={1} style={{color, fontSize: 14, fontWeight: '700'}}>
        {`Level ${a.level} ${roleLabel(a.role).toLowerCase()}`}
      </Text>
      <View style={{height: 6, borderRadius: 3, backgroundColor: track, marginVertical: 6, overflow: 'hidden'}}>
        <View style={{width: `${Math.round(part * 100)}%`, height: 6, backgroundColor: bar}} />
      </View>
      <Text numberOfLines={2} style={{color: soft, fontSize: 13}}>
        {`${a.xp} of ${a.xp_next} XP · ${a.tasks} ${a.tasks === 1 ? 'task' : 'tasks'} done · ${a.parties} ${a.parties === 1 ? 'party' : 'parties'}`}
      </Text>
    </View>
  );
}
