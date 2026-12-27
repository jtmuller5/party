import React, {useRef, useState} from 'react';
import {Alert, Text, View} from 'react-native';
import {ChatMessage, ChatView, messageItems} from 'chatkit';
import {FileText} from 'lucide-react-native';

import {errorText} from '../api/client';
import {CompetitionDraft, NewCompetition, competitionsApi} from '../api/competitions';
import {Sheet} from '../components/Sheet';
import {Header, HeaderAction, IconAction} from '../components/ui';
import {useNav} from '../nav';
import {useTheme} from '../theme';
import CompetitionScreen from './CompetitionScreen';

/** Everything Create sends but the three fields the conversation writes. */
export type CompetitionBase = Omit<NewCompetition, 'title' | 'build' | 'judge_by'>;

/**
 * A NEW COMPETITION, PAGE 2 (2026-12-20, Joe: "a second page that just lets me chat and it
 * generates the title, what to build, and how to judge under the hood"). Say what the
 * competition is about; each reply comes from POST …/competitions/draft, which also rewrites
 * the draft (title, what to build, how to judge). The draft's title is the subtitle, the
 * Draft icon shows the rest, and Create sends it with the first page's settings.
 */
export default function DescribeCompetitionScreen({
  projectId,
  base,
  settings,
  onCreated,
}: {
  projectId: string;
  base: CompetitionBase;
  /** The first page in words, for the model: competitors, judge, rounds. */
  settings: Record<string, unknown>;
  onCreated?: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState<CompetitionDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const [showDraft, setShowDraft] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const seq = useRef(0);

  const send = async ({text}: {text: string}) => {
    const words = text.trim();
    if (!words) return;
    const mine: ChatMessage = {id: `u${++seq.current}`, role: 'user', text: words, at: Date.now() / 1000};
    const next = [...messages, mine];
    setMessages(next);
    setBusy(true);
    setNotice(null);
    try {
      const got = await competitionsApi.draft(projectId, {
        messages: next.filter(m => !m.failed).map(m => ({role: m.role, text: m.text})),
        draft,
        settings,
      });
      setDraft(got.draft);
      setMessages(m => [...m, {id: `a${++seq.current}`, role: 'assistant', text: got.reply, at: Date.now() / 1000}]);
    } catch (e) {
      // Take the message back: it goes back in the box, with the error above it.
      setMessages(messages);
      setNotice(errorText(e));
      throw e;
    } finally {
      setBusy(false);
    }
  };

  const canCreate = !!draft?.title.trim() && !!draft?.build.trim() && !busy && !creating;
  const create = async () => {
    if (!draft) return;
    setCreating(true);
    try {
      const title = draft.title.trim();
      const got = await competitionsApi.create(projectId, {...base, title, build: draft.build.trim(), judge_by: draft.judge_by.trim()});
      onCreated?.();
      nav.pop();
      nav.pop();
      nav.push(`competition-${got.slug}`, () => <CompetitionScreen projectId={projectId} slug={got.slug} title={title} />);
    } catch (e) {
      Alert.alert('Party', errorText(e));
    } finally {
      setCreating(false);
    }
  };

  const section = (heading: string, body: string) => (
    <View style={{marginBottom: 16}}>
      <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', marginBottom: 4}}>{heading}</Text>
      <Text selectable style={{color: body ? t.text : t.faint, fontSize: 14}}>
        {body || 'Not drafted yet'}
      </Text>
    </View>
  );

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="Describe it"
        subtitle={draft?.title || 'New competition'}
        actions={
          <>
            {!!draft && <IconAction icon={FileText} label="Show the draft" onPress={() => setShowDraft(true)} />}
            <HeaderAction label={creating ? 'Creating…' : 'Create'} disabled={!canCreate} onPress={create} />
          </>
        }
      />
      <ChatView
        items={messageItems(messages)}
        busy={busy}
        working="Drafting…"
        onSend={send}
        canAttach={false}
        autoFocus
        placeholder="What should the agents compete on?"
        notice={notice}
        empty={
          <Text style={{color: t.muted, textAlign: 'center', paddingHorizontal: 24}}>
            Say what the agents should build and what makes one entry better than another. The title, the task and how to judge it are drafted as you go.
          </Text>
        }
      />
      <Sheet open={showDraft} onClose={() => setShowDraft(false)} title="Draft">
        {section('Title', draft?.title ?? '')}
        {section('What to build', draft?.build ?? '')}
        {section('How to judge it', draft?.judge_by ?? '')}
        <Text style={{color: t.faint, fontSize: 12}}>
          Create starts a setup chat that turns this into the full brief, the rubric and a harness.
        </Text>
      </Sheet>
    </View>
  );
}
