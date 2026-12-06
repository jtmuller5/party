import React, {useEffect, useState} from 'react';
import {ActivityIndicator, Pressable, Text, TextInput, View} from 'react-native';
import {FolderOpen} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Project} from '../api/types';
import {refresh} from '../store';
import {useTheme} from '../theme';
import {SwitchRow} from '../units/sheets';
import {FolderBrowserSheet} from './FolderBrowserSheet';
import {Sheet} from './Sheet';
import {toast} from './Toast';

/** The folder most projects sit in: where a new one most likely goes. */
export function usualParent(projects: Project[]): string {
  const count = new Map<string, number>();
  for (const p of projects) {
    const parent = p.path.replace(/\/[^/]+\/?$/, '');
    if (parent) count.set(parent, (count.get(parent) ?? 0) + 1);
  }
  return [...count.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? '';
}

/** "My App" → "my-app": the folder a name makes. */
export const folderFor = (name: string) =>
  name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, '-')
    .replace(/^[-.]+|-+$/g, '');

/**
 * A NEW PROJECT: a name, the folder it goes in, and whether it starts as a git
 * repository. The server makes the folder.
 */
export function NewProjectSheet({
  open,
  onClose,
  projects,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  projects: Project[];
  onCreated?: (p: Project) => void;
}) {
  const t = useTheme();
  const [name, setName] = useState('');
  const [parent, setParent] = useState('');
  const [git, setGit] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [browsing, setBrowsing] = useState(false);

  useEffect(() => {
    if (open) {
      setName('');
      setParent(usualParent(projects));
      setGit(true);
      setError(null);
      setSaving(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const folder = folderFor(name);
  const path = parent && folder ? `${parent.replace(/\/+$/, '')}/${folder}` : '';
  const ready = !!path && !saving;

  const create = async () => {
    setSaving(true);
    setError(null);
    try {
      const p = await api.createProject({path, name: name.trim(), create: true, git});
      await refresh();
      toast(`${p.name} is ready`);
      onClose();
      onCreated?.(p);
    } catch (e) {
      setError(errorText(e));
      setSaving(false);
    }
  };

  return (
    <Sheet open={open} onClose={onClose} title="New project">
      <View style={{paddingHorizontal: 16, paddingTop: 6}}>
        <Text style={{color: t.muted, fontSize: 13, marginBottom: 4}}>Name</Text>
        <TextInput
          accessibilityLabel="Name"
          value={name}
          onChangeText={setName}
          autoFocus
          placeholder="My new app"
          placeholderTextColor={t.faint}
          style={{color: t.text, borderWidth: 1, borderColor: t.line, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 9, fontSize: 16}}
        />
      </View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Choose where it goes"
        onPress={() => setBrowsing(true)}
        style={({pressed}) => ({flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 12, marginTop: 6, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
        <FolderOpen color={t.muted} size={20} />
        <View style={{flex: 1, marginLeft: 12}}>
          <Text numberOfLines={1} style={{color: t.text, fontSize: 15}}>
            {path || (parent ? `${parent}/…` : 'Choose a folder')}
          </Text>
          <Text numberOfLines={1} style={{color: t.muted, fontSize: 12.5, marginTop: 2}}>
            Where it goes on the server · tap to change
          </Text>
        </View>
      </Pressable>
      <SwitchRow label="Start a git repository" detail="git init, on main" value={git} onChange={setGit} />
      {!!error && <Text style={{color: t.error, paddingHorizontal: 16, paddingTop: 8}}>{error}</Text>}
      <View style={{flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center', padding: 16}}>
        {saving && <ActivityIndicator color={t.accent} style={{marginRight: 12}} />}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Create project"
          disabled={!ready}
          onPress={create}
          style={{backgroundColor: t.accent, borderRadius: 20, paddingHorizontal: 22, paddingVertical: 10, opacity: ready ? 1 : 0.4}}>
          <Text style={{color: t.onAccent, fontWeight: '700', fontSize: 15}}>Create</Text>
        </Pressable>
      </View>
      <FolderBrowserSheet
        open={browsing}
        purpose="parent"
        startPath={parent || undefined}
        onClose={() => setBrowsing(false)}
        onChoose={chosen => {
          setBrowsing(false);
          setParent(chosen);
        }}
      />
    </Sheet>
  );
}
