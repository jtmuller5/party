import React, {useEffect} from 'react';
import {View} from 'react-native';
import {SlidersHorizontal} from 'lucide-react-native';

import type {Chat, Project} from '../api/types';
import {Header, IconAction} from '../components/ui';
import {useTheme} from '../theme';
import {ForYou, useForYou, viewActive} from './ForYou';

/**
 * FOR YOU AS A PAGE, opened from the bell on the parties (on the Chats tab until that went, 2026-12-30).
 * Still the one place for every project's todos, drops in no project and the loops' reports.
 */
export default function ForYouScreen({
  onBack,
  onLeave,
  ...open
}: {
  /** The wide list, where it is not on the stack. */
  onBack?: () => void;
  /** Closed: the bell's count may have changed. */
  onLeave?: () => void;
  onOpenChat: (p: Project, chat: Chat) => void;
  onOpenProject: (p: Project) => void;
  onOpenLoop: (id: string, name: string) => void;
}) {
  const t = useTheme();
  const data = useForYou();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => () => onLeave?.(), []);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="For you"
        subtitle={forYouLine(data)}
        onBack={onBack}
        actions={
          <IconAction icon={SlidersHorizontal} label="Sort and group" badge={viewActive(data.view)} onPress={() => data.setSorting(true)} />
        }
      />
      <ForYou data={data} active {...open} />
    </View>
  );
}

/** How many todos wait, and how many notifications are new. */
function forYouLine(f: ReturnType<typeof useForYou>): string {
  const n = f.todos.todos?.length ?? 0;
  return [n ? `${n} ${n === 1 ? 'todo' : 'todos'}` : 'No todos', f.notes.unseen ? `${f.notes.unseen} new` : null].filter(Boolean).join(' · ');
}
