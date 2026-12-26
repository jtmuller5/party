import React, {useState} from 'react';
import {ActivityIndicator, Pressable, Text, View} from 'react-native';
import {
  Brain,
  ChevronDown,
  ChevronRight,
  Clock,
  FileText,
  Globe,
  ListChecks,
  LucideIcon,
  MessageCircle,
  Network,
  PartyPopper,
  Pencil,
  Search,
  SquareTerminal,
  TriangleAlert,
  Wrench,
} from 'lucide-react-native';

import {plain} from '../api/parties';
import type {Step} from '../api/types';
import {Md} from '../components/ui';
import {useTheme} from '../theme';

/**
 * WHAT AN AGENT DID ON ITS WAY, in a chat: boxes of tool calls, what it said between them,
 * and what a party told it (2026-12-25: a wait looked like a stuck command, and what the
 * agent said was only a number in a box).
 */

const ICONS: Record<string, LucideIcon> = {
  Bash: SquareTerminal,
  Read: FileText,
  Write: Pencil,
  Edit: Pencil,
  MultiEdit: Pencil,
  NotebookEdit: Pencil,
  Grep: Search,
  Glob: Search,
  WebFetch: Globe,
  WebSearch: Globe,
  Task: Network,
  Agent: Network,
  TodoWrite: ListChecks,
};

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

/** The tools of Party's own MCP servers, as what the agent did with them. */
const PARTY_TOOLS: Record<string, string> = {
  forum_comment: 'Commented in the forum',
  forum_post: 'Posted in the forum',
  forum_read: 'Read a thread',
  forum_list: 'Looked through the forum',
  forum_close: 'Closed a question',
  forum_keep: 'Kept a question open',
  create_agent: 'Handed out a task',
  message_agent: 'Wrote to an agent',
  merge_agent: 'Merged work',
  stop_agent: 'Stopped an agent',
  list_agents: 'Looked at who does what',
  update_user: 'Sent you an update',
  remember: 'Made a note for next time',
  ask_user: 'Asked you',
  finish: 'Finished the party',
};

const span = (s: number) => (s < 60 ? plural(s, 'second') : plural(Math.round(s / 60), 'minute'));

/** A tool call in words: its name and what it is about. [now] is the one going on. */
export function stepWords(step: Pick<Step, 'name' | 'summary'>, now = false): {label: string; detail: string; icon: LucideIcon} {
  const {name, summary} = step;
  // An agent waits for something it started with a sleep, then has a look.
  const wait = name === 'Bash' ? /^sleep (\d+)\s*(?:$|[;&\n])/.exec(summary) : null;
  if (wait && Number(wait[1]) >= 5) return {label: `${now ? 'Waiting' : 'Waited'} ${span(Number(wait[1]))}`, detail: '', icon: Clock};
  const mcp = /^mcp__(.+?)__(.+)$/.exec(name);
  if (mcp?.[1] === 'party' && PARTY_TOOLS[mcp[2]]) return {label: PARTY_TOOLS[mcp[2]], detail: plain(summary), icon: MessageCircle};
  if (mcp) {
    const words = mcp[2].replace(/[_-]+/g, ' ').trim();
    return {label: words.charAt(0).toUpperCase() + words.slice(1), detail: summary, icon: Wrench};
  }
  return {label: name, detail: summary, icon: ICONS[name] ?? Wrench};
}

const same = (s: string) => s.replace(/…$/, '').replace(/\s+/g, ' ').trim();

/** Steps cut into what was said and the tool calls between. The last words of a turn are its
 * [reply], which stands under them as a message, so they are not said twice. */
export function trailOf(steps: Step[], reply?: string): {said: boolean; steps: Step[]}[] {
  const end = steps.map(x => x.kind).lastIndexOf('text');
  const out: {said: boolean; steps: Step[]}[] = [];
  steps.forEach((x, i) => {
    if (x.kind === 'text') {
      if (!same(x.summary) || (i === end && reply && same(reply).startsWith(same(x.summary)))) return;
      out.push({said: true, steps: [x]});
    } else if (out.length && !out[out.length - 1].said) out[out.length - 1].steps.push(x);
    else out.push({said: false, steps: [x]});
  });
  return out;
}

/** What the agent said on its way. */
export const Said = React.memo(({text}: {text: string}) => (
  <View style={{paddingHorizontal: 4, paddingVertical: 4}}>
    <Md text={text} />
  </View>
));

function StepLine({step, now}: {step: Step; now?: boolean}) {
  const t = useTheme();
  if (step.kind === 'thinking') {
    return (
      <View style={{flexDirection: 'row', paddingVertical: 3}}>
        <Brain color={t.faint} size={15} style={{marginTop: 2}} />
        <View style={{flex: 1, marginLeft: 8}}>
          <Md text={step.summary} small muted />
        </View>
      </View>
    );
  }
  const error = step.kind === 'error';
  const {label, detail, icon} = error ? {label: step.name || 'Error', detail: step.summary, icon: TriangleAlert} : stepWords(step, now);
  const Icon = icon;
  return (
    <View style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 3}}>
      <Icon color={error ? t.error : t.muted} size={15} />
      <Text numberOfLines={1} style={{flex: 1, marginLeft: 8, fontSize: 13, color: t.muted}}>
        <Text style={{color: error ? t.error : t.text, fontWeight: '600'}}>{label}</Text>
        {detail ? ` · ${detail}` : ''}
      </Text>
    </View>
  );
}

/** What a party told its agent, as who and what: "Jax commented" and the comment itself,
 * without the thread it is in. */
export function noteParts(text: string): {head: string; said: string} {
  const [first, ...rest] = text.trim().split('\n');
  const m = /^(.{1,60}?) (commented|answered your question|asks) in thread \d+\b/.exec(first);
  const head = m ? `${m[1]} ${m[2]}` : first.replace(/ \(thread \d+\)/, '').replace(/:$/, '');
  return {head, said: plain(rest.join('\n'))};
}

/** A party's word to its agent: who, and the first lines of it; all of it after a tap. */
export function PartyNote({text}: {text: string}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const {head, said} = noteParts(text);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={open ? 'Hide the party update' : 'Show the party update'}
      onPress={() => setOpen(o => !o)}
      style={{flexDirection: 'row', alignItems: 'flex-start', paddingVertical: 6, paddingHorizontal: 4}}>
      <PartyPopper color={t.faint} size={15} style={{marginTop: 2}} />
      <View style={{flex: 1, marginLeft: 8}}>
        {open ? (
          <Md text={text} small />
        ) : (
          <>
            <Text numberOfLines={2} style={{color: t.text, fontSize: 13, lineHeight: 18, fontWeight: '600'}}>
              {head}
            </Text>
            {!!said && (
              <Text numberOfLines={3} style={{color: t.muted, fontSize: 13, lineHeight: 18}}>
                {said}
              </Text>
            )}
          </>
        )}
      </View>
    </Pressable>
  );
}

/**
 * A turn's steps as one block: how many, and the newest; a tap shows them all. Live, it
 * spins and the newest step changes as the turn goes.
 */
// Drawn again only when its steps change: the page polls every 2 s and hands over new
// arrays each time (2026-12-20).
export const StepGroup = React.memo(StepGroupRow, (a, b) =>
  a.live === b.live && a.steps.length === b.steps.length && a.steps.every((s, i) => s === b.steps[i] || (s.id === b.steps[i].id && s.summary === b.steps[i].summary)),
);

function StepGroupRow({steps, live}: {steps: Step[]; live: boolean}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const tools = steps.filter(s => s.kind === 'tool').length;
  const label = plural(tools, 'tool call') + (steps.length > tools ? ` · ${plural(steps.length - tools, 'thought')}` : '');
  const latest = steps[steps.length - 1];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Steps: ${label}`}
      onPress={() => setOpen(o => !o)}
      style={{marginVertical: 6, padding: 10, borderRadius: 12, borderWidth: 1, borderColor: t.line, backgroundColor: t.surface}}>
      <View style={{flexDirection: 'row', alignItems: 'center'}}>
        {live && <ActivityIndicator size="small" color={t.accent} style={{transform: [{scale: 0.75}], marginRight: 6}} />}
        <Text numberOfLines={1} style={{flex: 1, color: t.muted, fontSize: 12}}>
          {live ? (steps.length ? `Working · ${label}` : 'Working…') : label}
        </Text>
        {open ? <ChevronDown color={t.faint} size={16} /> : <ChevronRight color={t.faint} size={16} />}
      </View>
      {open ? steps.map(s => <StepLine key={s.id} step={s} now={live && s === latest} />) : latest ? <StepLine step={latest} now={live} /> : null}
    </Pressable>
  );
}
