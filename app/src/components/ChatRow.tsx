import React, {useState} from 'react';
import {ActivityIndicator, Pressable, Text, View} from 'react-native';
import {Archive, Trash2} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Chat, Project} from '../api/types';
import {ProjectIcon} from '../units/ProjectIcon';
import {ago} from '../units/stats';
import {useTheme} from '../theme';
import {SessionLine} from './SessionLine';
import {SwipeActions} from './SwipeActions';
import {Sheet, SheetRow} from './Sheet';
import {toast} from './Toast';
import {withTick} from '../haptics';

/**
 * One chat in a list: the project's face, the title, the last line of the reply, and how
 * long ago ([compact]: a line among a project's sessions). Swiping left, or a long press, offers Archive and
 * Delete (Delete asks once more).
 */
export function ChatRow({
  chat,
  project,
  showProject,
  compact,
  selected,
  onPress,
  onChanged,
}: {
  chat: Chat;
  project?: Project;
  showProject?: boolean;
  /** As a line in a project's list of sessions: no face, a state dot, the reply icon. */
  compact?: boolean;
  /** Shown in the page pane beside the list (the wide layout). */
  selected?: boolean;
  onPress: () => void;
  onChanged: () => void;
}) {
  const t = useTheme();
  const [menu, setMenu] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const sub = [showProject ? project?.name : null, chat.error ? `Error: ${chat.error}` : chat.last_text]
    .filter(Boolean)
    .join(' · ');
  const close = () => {
    setMenu(false);
    setConfirm(false);
  };
  const archive = async () => {
    try {
      await api.updateChat(chat.id, {archived: true});
      toast('Chat archived');
    } catch (e) {
      toast(`Not archived: ${errorText(e)}`);
    }
    onChanged();
  };
  const remove = async () => {
    try {
      await api.deleteChat(chat.id);
      toast('Chat deleted');
    } catch (e) {
      toast(`Not deleted: ${errorText(e)}`);
    }
    onChanged();
  };
  return (
    <>
      {compact ? (
        <SessionLine
          label={`Chat ${chat.title}`}
          title={chat.title || 'New chat'}
          sub={sub}
          state={chat.busy ? 'working' : chat.error ? 'error' : 'idle'}
          at={chat.updated_at}
          opens="here"
          selected={selected}
          onPress={onPress}
          onLongPress={withTick(() => setMenu(true))}
        />
      ) : (
      <SwipeActions
        actions={[
          {label: 'Archive', icon: Archive, onPress: archive},
          {label: 'Delete', icon: Trash2, danger: true, onPress: remove},
        ]}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`Chat ${chat.title}`}
        onPress={onPress}
        onLongPress={withTick(() => setMenu(true))}
        style={({pressed}) => ({
          flexDirection: 'row',
          alignItems: 'center',
          paddingHorizontal: 16,
          paddingVertical: 10,
          backgroundColor: pressed || selected ? t.surfaceHigh : 'transparent',
        })}>
        {project ? <ProjectIcon project={project} size={40} /> : <View style={{width: 40}} />}
        <View style={{flex: 1, marginLeft: 12}}>
          <View style={{flexDirection: 'row', alignItems: 'center'}}>
            <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
              {chat.title || 'New chat'}
            </Text>
            {chat.busy ? (
              <ActivityIndicator accessibilityLabel="Working" size="small" color={t.accent} style={{marginLeft: 6, transform: [{scale: 0.7}]}} />
            ) : (
              <Text numberOfLines={1} style={{color: t.faint, fontSize: 12, marginLeft: 6}}>
                {ago(chat.updated_at)}
              </Text>
            )}
          </View>
          {!!sub && (
            <Text numberOfLines={1} style={{color: chat.error ? t.error : t.muted, fontSize: 13, marginTop: 2}}>
              {sub}
            </Text>
          )}
        </View>
      </Pressable>
      </SwipeActions>
      )}
      <Sheet open={menu} onClose={close} title={chat.title || 'Chat'}>
        <SheetRow
          icon={Archive}
          label="Archive"
          onPress={() => {
            close();
            archive();
          }}
        />
        <SheetRow
          icon={Trash2}
          danger
          label={confirm ? 'Tap again to delete for good' : 'Delete'}
          detail={confirm ? undefined : 'The Claude Code session stays on the server machine'}
          onPress={async () => {
            if (!confirm) {
              setConfirm(true);
              return;
            }
            close();
            remove();
          }}
        />
      </Sheet>
    </>
  );
}
