import React, {useCallback, useState} from 'react';
import {ScrollView, Text, View} from 'react-native';
import {Pencil} from 'lucide-react-native';

import {findSkills, skillLibrary, SharedSkill} from '../api/roster';
import {Sheet} from '../components/Sheet';
import {ErrorNote, Header, IconAction, Loading, Md} from '../components/ui';
import {Field, Heading} from '../loops/loop/form';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import AgentScreen from './AgentScreen';
import {Row, SkillForm, where} from './Learned';
import {usePolled} from './pieces';
import {RosterRow} from './RosterRow';

const EVERY = 30000;
/** From this many skills on, they can be searched. */
const MANY = 7;

const names = (s: SharedSkill) => s.users.map(u => u.agent.name).join(', ');
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

/**
 * EVERY SKILL YOUR AGENTS HAVE (2026-12-27), the last changed first. Each agent keeps its own
 * copy, which it improves by itself: copies that read the same are one skill here.
 */
export default function SkillLibraryScreen() {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const {data, error, load} = usePolled(skillLibrary, EVERY);
  const [query, setQuery] = useState('');
  const found = findSkills(data ?? [], query);
  const agents = new Set(data?.flatMap(s => s.users.map(u => u.agent.id))).size;
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Skills" subtitle={data?.length ? `${count(data.length, 'skill')} · ${count(agents, 'agent')}` : undefined} />
      {!data ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{paddingHorizontal: 16, paddingTop: 12, paddingBottom: 24 + insets.bottom}}>
          {!!error && <Text style={{color: t.error, paddingBottom: 8}}>{error}</Text>}
          {data.length >= MANY && (
            <Field accessibilityLabel="Search skills" value={query} onChangeText={setQuery} autoCapitalize="none" autoCorrect={false} returnKeyType="search" clearButtonMode="while-editing" placeholder="Skill, agent or what it is for" />
          )}
          {!data.length && (
            <Text style={{color: t.muted, textAlign: 'center', padding: 24}}>
              None yet. After each party your agents look back and write down ways of working that would have saved them time. They all show up here.
            </Text>
          )}
          {!!data.length && !found.length && <Text style={{color: t.muted, fontSize: 14, paddingVertical: 12}}>No skill matches that.</Text>}
          {found.map(s => (
            <Row
              key={s.id}
              label={`Skill ${s.name}, ${names(s)}`}
              title={s.name}
              text={s.description}
              foot={`${names(s)} · ${ago(s.updated_at)}`}
              onPress={() => nav.push(`skill-${s.id}`, () => <SkillScreen id={s.id} onChanged={load} />)}
            />
          ))}
        </ScrollView>
      )}
    </View>
  );
}

/** ONE SKILL, to read: what it says, who has it, and the other wordings of it. */
function SkillScreen({id, onChanged}: {/** One of its copies. */ id: string; onChanged: () => void}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const {data, error, load} = usePolled(skillLibrary, EVERY);
  const [editing, setEditing] = useState(false);
  const changed = useCallback(() => {
    load();
    onChanged();
  }, [load, onChanged]);
  const s = data?.find(x => x.users.some(u => u.skill.id === id));
  if (!data || !s) {
    return (
      <View style={{flex: 1, backgroundColor: t.bg}}>
        <Header title="Skill" />
        {data ? <Text style={{color: t.muted, padding: 24, textAlign: 'center'}}>No agent has this skill any more.</Text> : error ? <ErrorNote text={error} onRetry={load} /> : <Loading />}
      </View>
    );
  }
  const own = s.users.find(u => u.skill.id === id)!.skill;
  const others = data.filter(x => x !== s && x.name === s.name);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={s.name} subtitle={`${where(own, own.version > 1 ? 'Improved' : 'Learnt')} · ${ago(s.updated_at)}`} actions={<IconAction icon={Pencil} label="Edit skill" onPress={() => setEditing(true)} />} />
      <ScrollView contentContainerStyle={{paddingHorizontal: 16, paddingBottom: 24 + insets.bottom}}>
        <Heading text="When to use it" />
        <Text selectable style={{color: t.text, fontSize: 15, lineHeight: 22}}>
          {s.description}
        </Text>
        <Heading text="What to do" />
        <Md text={s.body} />
        <Heading text="Used by" />
        {s.users.map(({agent}) => (
          <RosterRow key={agent.id} agent={agent} onPress={() => nav.push(`agent-${agent.id}`, () => <AgentScreen agent={agent} onSaved={changed} onRetired={changed} />)} />
        ))}
        {others.length > 0 && <Heading text="Other versions of it" />}
        {others.map(x => (
          <Row key={x.id} label={`The version of ${names(x)}`} title={names(x)} text={x.description} foot={ago(x.updated_at)} onPress={() => nav.push(`skill-${x.id}`, () => <SkillScreen id={x.id} onChanged={changed} />)} />
        ))}
      </ScrollView>
      <Sheet open={editing} onClose={() => setEditing(false)} title={s.name}>
        {editing && (
          <SkillForm
            agent=""
            skill={own}
            shared={s}
            onDone={dropped => {
              setEditing(false);
              if (dropped) {
                onChanged();
                nav.pop();
              } else changed();
            }}
          />
        )}
      </Sheet>
    </View>
  );
}
