import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {AgentNote, AgentSkill, Learned, learnedApi, RosterAgent, SharedSkill, SkillFields, SkillVersion} from '../api/roster';
import {Sheet} from '../components/Sheet';
import {Button, Field, Heading, Note} from '../loops/loop/form';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {usePolled} from './pieces';

/**
 * WHAT AN AGENT HAS LEARNT, on its page: its own skills and notes, which come along to every
 * project. It looks back after each party and improves them itself; all of it can be changed
 * or undone here. New wording for its prompt waits for your OK.
 */
export function useLearned(agent: string | undefined) {
  const get = useCallback(async () => (agent ? learnedApi.get(agent) : null), [agent]);
  return usePolled<Learned | null>(get, 15000);
}
type Got = ReturnType<typeof useLearned>;

const Quiet = ({text}: {text: string}) => {
  const t = useTheme();
  return <Text style={{color: t.muted, fontSize: 14, lineHeight: 20}}>{text}</Text>;
};

export function Row({label, title, tag, text, foot, faint, onPress}: {label: string; title?: string; tag?: string; text: string; foot: string; faint?: boolean; onPress: () => void}) {
  const t = useTheme();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({pressed}) => ({paddingVertical: 10, borderRadius: 10, opacity: faint ? 0.55 : 1, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
      {!!title && (
        <Text numberOfLines={1} style={{color: t.text, fontSize: 15, fontWeight: '600'}}>
          {title}
        </Text>
      )}
      {!!tag && (
        <Text numberOfLines={1} style={{color: t.accent, fontSize: 13, fontWeight: '700'}}>
          {tag}
        </Text>
      )}
      <Text style={{color: title ? t.muted : t.text, fontSize: title ? 14 : 15, lineHeight: 21, marginTop: title || tag ? 2 : 0}}>{text}</Text>
      <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginTop: 3}}>
        {foot}
      </Text>
    </Pressable>
  );
}

export const where = (x: {by: 'user' | 'agent'; project_name: string}, did: string) => (x.by === 'user' ? 'You wrote this' : `${did} ${x.project_name ? `in ${x.project_name}` : 'after a party'}`);

function useAct(onDone: () => void) {
  const [busy, setBusy] = useState('');
  const act = async (what: string, run: () => Promise<unknown>) => {
    setBusy(what);
    try {
      await run();
      onDone();
    } catch (e) {
      Alert.alert('That did not work', errorText(e));
    }
    setBusy('');
  };
  return {busy, act};
}

export function Skills({agent, learned: {data, error, load}}: {agent: RosterAgent; learned: Got}) {
  const [editing, setEditing] = useState<AgentSkill | 'new' | null>(null);
  const skill = editing === 'new' ? null : editing;
  const close = () => setEditing(null);
  return (
    <View>
      {!!error && !data && <Note text={error} error />}
      {data?.skills.length === 0 && <Quiet text="None yet. After each party it looks back and writes down ways of working that would have saved it time. They come along to every project." />}
      {data?.skills.map(s => (
        <Row
          key={s.id}
          label={`Skill ${s.name}`}
          title={s.name}
          text={s.description}
          foot={[s.dropped ? 'Dropped' : where(s, s.version > 1 ? 'Improved' : 'Learnt'), ago(s.updated_at)].join(' · ')}
          faint={s.dropped}
          onPress={() => setEditing(s)}
        />
      ))}
      <View style={{flexDirection: 'row'}}>
        <Button kind="text" label="Add a skill" onPress={() => setEditing('new')} />
      </View>
      <Sheet open={!!editing} onClose={close} title={skill ? skill.name : 'New skill'}>
        {!!editing && (
          <SkillForm
            key={skill?.id ?? 'new'}
            agent={agent.id}
            skill={skill}
            onDone={() => {
              close();
              load();
            }}
          />
        )}
      </Sheet>
    </View>
  );
}

/** [shared]: every agent that has it just like this. A change here is then made for all of them. */
export function SkillForm({agent, skill, shared, onDone}: {agent: string; skill: AgentSkill | null; shared?: SharedSkill; onDone: (dropped?: boolean) => void}) {
  const t = useTheme();
  const [name, setName] = useState(skill?.name ?? '');
  const [description, setDescription] = useState(skill?.description ?? '');
  const [body, setBody] = useState(skill?.body ?? '');
  const [old, setOld] = useState<SkillVersion[]>([]);
  const [reading, setReading] = useState(0);
  const gone = useRef(false);
  const {busy, act} = useAct(() => onDone(gone.current));
  const others = shared?.users.filter(u => u.skill.id !== skill?.id) ?? [];
  const change = async (f: SkillFields) => {
    await learnedApi.changeSkill(skill!.id, f);
    for (const u of others) await learnedApi.changeSkill(u.skill.id, f);
  };
  const drop = async () => {
    await learnedApi.dropSkill(skill!.id);
    for (const u of others) await learnedApi.dropSkill(u.skill.id);
    gone.current = true;
  };
  const back = async (v: SkillVersion) => {
    await learnedApi.restore(skill!.id, v.version);
    for (const u of others) await learnedApi.changeSkill(u.skill.id, {name: v.name, description: v.description, body: v.body});
  };
  const id = skill && skill.version > 1 ? skill.id : '';
  useEffect(() => {
    if (id)
      learnedApi
        .versions(id)
        .then(all => setOld(all.slice(1)))
        .catch(() => {});
  }, [id]);
  const fields = {name: name.trim(), description: description.trim(), body: body.trim()};
  const same = !!skill && fields.name === skill.name && fields.description === skill.description && fields.body === skill.body.trim();
  return (
    <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
      {!!skill?.why && (
        <Text style={{color: t.muted, fontSize: 14, lineHeight: 20, marginBottom: 12}}>
          {`${where(skill, 'Last changed')}: ${skill.why}`}
        </Text>
      )}
      <Field label="Name" accessibilityLabel="Skill name" value={name} onChangeText={setName} autoCapitalize="none" maxLength={48} placeholder="small-phone-pass" />
      <View style={{height: 12}} />
      <Field label="When to use it" value={description} onChangeText={setDescription} multiline maxLength={300} style={{minHeight: 64}} autoCapitalize="sentences" placeholder="When a screen changed: how to try it on a narrow phone." />
      <View style={{height: 12}} />
      <Field label="What to do" value={body} onChangeText={setBody} multiline maxLength={6000} style={{minHeight: 150}} autoCapitalize="sentences" placeholder="The steps, in order." />
      <View style={{height: 14}} />
      {skill?.dropped ? (
        <Button label="Bring it back" busy={busy === 'back'} disabled={!!busy} onPress={() => act('back', () => learnedApi.restore(skill.id))} />
      ) : (
        <Button label="Save" busy={busy === 'save'} disabled={same || !fields.name || !fields.description || !fields.body || !!busy} onPress={() => act('save', () => (skill ? change(fields) : learnedApi.addSkill(agent, fields)))} />
      )}
      {others.length > 0 && <Note text={`Changes it for ${shared!.users.map(u => u.agent.name).join(', ')}.`} />}
      {old.length > 0 && <Heading text="Earlier versions" />}
      {old.map(v => (
        <View key={v.version}>
          <Row label={`Version ${v.version}`} title={`Version ${v.version}`} text={v.why || v.description} foot={[where(v, 'Written'), ago(v.created_at)].join(' · ')} onPress={() => setReading(r => (r === v.version ? 0 : v.version))} />
          {reading === v.version && (
            <View style={{marginBottom: 10}}>
              <Text selectable style={{color: t.text, fontSize: 14, lineHeight: 20, marginBottom: 10}}>
                {v.body}
              </Text>
              <Button kind="outline" label="Go back to this one" busy={busy === 'old'} disabled={!!busy} onPress={() => act('old', () => back(v))} />
            </View>
          )}
        </View>
      ))}
      {skill && !skill.dropped && (
        <View style={{marginTop: 8}}>
          <Button kind="text" danger label={others.length ? `Drop this skill for all ${others.length + 1}` : 'Drop this skill'} busy={busy === 'drop'} disabled={!!busy} onPress={() => act('drop', drop)} />
        </View>
      )}
    </View>
  );
}

export function Notes({agent, learned: {data, load}}: {agent: RosterAgent; learned: Got}) {
  const [editing, setEditing] = useState<AgentNote | 'new' | null>(null);
  const note = editing === 'new' ? null : editing;
  const close = () => setEditing(null);
  return (
    <View>
      {data?.notes.length === 0 && <Quiet text="None yet. It keeps short reminders here, some only for one model." />}
      {data?.notes.map(n => (
        <Row key={n.id} label={`Note: ${n.text}`} tag={n.model ? `On ${n.model}` : undefined} text={n.text} foot={[where(n, 'Learnt'), ago(n.updated_at)].join(' · ')} onPress={() => setEditing(n)} />
      ))}
      <View style={{flexDirection: 'row'}}>
        <Button kind="text" label="Add a note to itself" onPress={() => setEditing('new')} />
      </View>
      <Sheet open={!!editing} onClose={close} title={note ? 'Note' : 'New note'}>
        {!!editing && (
          <NoteForm
            key={note?.id ?? 'new'}
            agent={agent.id}
            note={note}
            onDone={() => {
              close();
              load();
            }}
          />
        )}
      </Sheet>
    </View>
  );
}

function NoteForm({agent, note, onDone}: {agent: string; note: AgentNote | null; onDone: () => void}) {
  const [text, setText] = useState(note?.text ?? '');
  const {busy, act} = useAct(onDone);
  return (
    <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
      <Field accessibilityLabel="Note to itself" value={text} onChangeText={setText} multiline maxLength={300} autoCapitalize="sentences" placeholder="Say which build you tested before you list what you found." />
      <Note text={note?.model ? `It reads this whenever it runs on ${note.model}.` : 'It reads this on every turn, in every project.'} />
      <View style={{height: 14}} />
      <Button label="Save" busy={busy === 'save'} disabled={!text.trim() || !!busy} onPress={() => act('save', () => (note ? learnedApi.changeNote(note.id, text.trim()) : learnedApi.addNote(agent, text.trim())))} />
      {note && (
        <View style={{marginTop: 8}}>
          <Button kind="text" danger label="Delete note" busy={busy === 'delete'} disabled={!!busy} onPress={() => act('delete', () => learnedApi.removeNote(note.id))} />
        </View>
      )}
    </View>
  );
}

/** What it said after its last parties, and what it changed. */
export function Retros({learned: {data}}: {learned: Got}) {
  const t = useTheme();
  if (!data?.retros.length) return null;
  return (
    <View>
      <Heading text="Looking back" />
      {data.retros.map(r => (
        <View key={r.id} style={{paddingVertical: 8}}>
          <Text style={{color: t.text, fontSize: 15, lineHeight: 21}}>{r.said || 'Nothing worth changing.'}</Text>
          {r.changes.map((c, i) => (
            <Text key={i} style={{color: t.muted, fontSize: 14, lineHeight: 20, marginTop: 2}}>
              {c.text}
            </Text>
          ))}
          <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginTop: 3}}>
            {[r.project_name || 'A party since deleted', ago(r.created_at)].join(' · ')}
          </Text>
        </View>
      ))}
    </View>
  );
}

/** The new wording an agent asks for, to use or not. [onUsed] puts it in the form, or a later Save would undo it. */
export function PromptProposal({agent, proposal, onUsed, onAnswered}: {agent: RosterAgent; proposal: {text: string; why: string}; onUsed: (prompt: string) => void; onAnswered: () => void}) {
  const t = useTheme();
  const {busy, act} = useAct(onAnswered);
  const answer = (accept: boolean) =>
    act(accept ? 'yes' : 'no', async () => {
      await learnedApi.answerPrompt(agent.id, accept);
      if (accept) onUsed(proposal.text);
    });
  return (
    <View style={{marginTop: 14, padding: 14, borderRadius: 14, backgroundColor: t.accentSoft}}>
      <Text style={{color: t.text, fontSize: 15, fontWeight: '700'}}>{`${agent.name} would change this to`}</Text>
      <Text selectable style={{color: t.text, fontSize: 15, lineHeight: 21, marginTop: 6}}>
        {proposal.text}
      </Text>
      {!!proposal.why && <Text style={{color: t.muted, fontSize: 14, lineHeight: 20, marginTop: 8}}>{proposal.why}</Text>}
      <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12}}>
        <Button label="Use it" busy={busy === 'yes'} disabled={!!busy} onPress={() => answer(true)} />
        <Button kind="text" label="No thanks" busy={busy === 'no'} disabled={!!busy} onPress={() => answer(false)} />
      </View>
    </View>
  );
}
