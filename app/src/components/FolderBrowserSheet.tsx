import React, {useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, Pressable, ScrollView, Text, View} from 'react-native';
import {Check, ChevronRight, CornerLeftUp, Folder, GitBranch} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {DirListing} from '../api/types';
import {useTheme} from '../theme';
import {Sheet} from './Sheet';

export type WatchOptions = {depth: number; mode: 'git' | 'any'};

/**
 * A FOLDER BROWSER over `GET /fs/dirs`: the app runs on a phone and the folders are on
 * the server's machine. Up, tap into a folder, and Choose the one showing. Folders that
 * are git repositories or projects already are marked. For a watched folder the sheet
 * also asks how deep to look and whether only git repositories count.
 */
export function FolderBrowserSheet({
  open,
  onClose,
  purpose,
  onChoose,
  startPath,
}: {
  open: boolean;
  onClose: () => void;
  /** `parent`: the folder a new project goes in. */
  purpose: 'watch' | 'project' | 'parent';
  onChoose: (path: string, options: WatchOptions) => void;
  startPath?: string;
}) {
  const t = useTheme();
  const [listing, setListing] = useState<DirListing | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [depth, setDepth] = useState(1);
  const [gitOnly, setGitOnly] = useState(true);

  const go = useCallback(async (path?: string) => {
    setLoading(true);
    try {
      setListing(await api.dirs(path));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      setListing(null);
      setDepth(1);
      setGitOnly(true);
      go(startPath);
    }
  }, [open, go, startPath]);

  const chip = (label: string, on: boolean, onPress: () => void) => (
    <Pressable
      key={label}
      accessibilityRole="radio"
      accessibilityState={{selected: on}}
      accessibilityLabel={label}
      onPress={onPress}
      style={{
        paddingHorizontal: 12,
        paddingVertical: 6,
        borderRadius: 16,
        borderWidth: 1,
        borderColor: on ? t.accent : t.line,
        backgroundColor: on ? t.accentSoft : 'transparent',
      }}>
      <Text style={{color: on ? t.accent : t.text, fontWeight: on ? '600' : '400'}}>{label}</Text>
    </Pressable>
  );

  return (
    <Sheet open={open} onClose={onClose} title={purpose === 'watch' ? 'Watch a folder' : purpose === 'parent' ? 'Where the new project goes' : 'Choose the project folder'} scroll={false}>
      <View style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12, paddingVertical: 6}}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Up a folder"
          disabled={!listing?.parent || loading}
          onPress={() => go(listing?.parent ?? undefined)}
          style={{padding: 6, opacity: listing?.parent ? 1 : 0.3}}>
          <CornerLeftUp size={20} color={t.text} />
        </Pressable>
        <Text numberOfLines={2} style={{flex: 1, marginLeft: 6, color: t.text, fontFamily: 'monospace', fontSize: 13}}>
          {listing?.path ?? '…'}
        </Text>
        {loading && <ActivityIndicator size="small" color={t.accent} />}
      </View>
      <ScrollView style={{maxHeight: 360, borderTopWidth: 1, borderBottomWidth: 1, borderColor: t.line}}>
        {!!error && <Text style={{color: t.error, padding: 16}}>{error}</Text>}
        {listing?.dirs.length === 0 && <Text style={{color: t.muted, padding: 16}}>No folders in here</Text>}
        {listing?.dirs.map(d => (
          <Pressable
            key={d.path}
            accessibilityRole="button"
            accessibilityLabel={`Open ${d.name}`}
            onPress={() => go(d.path)}
            style={({pressed}) => ({
              flexDirection: 'row',
              alignItems: 'center',
              paddingHorizontal: 16,
              paddingVertical: 10,
              backgroundColor: pressed ? t.surfaceHigh : 'transparent',
            })}>
            {d.is_git ? <GitBranch size={18} color={t.accent} /> : <Folder size={18} color={t.muted} />}
            <Text numberOfLines={1} style={{flex: 1, marginLeft: 12, color: t.text, fontSize: 15}}>
              {d.name}
            </Text>
            {d.registered ? (
              <View style={{flexDirection: 'row', alignItems: 'center', marginLeft: 6}}>
                <Check size={14} color={t.ok} />
                <Text style={{color: t.ok, fontSize: 12, marginLeft: 2}}>In the party</Text>
              </View>
            ) : d.is_project ? (
              <Text style={{color: t.muted, fontSize: 12, marginLeft: 6}}>project</Text>
            ) : null}
            <ChevronRight size={16} color={t.faint} style={{marginLeft: 4}} />
          </Pressable>
        ))}
      </ScrollView>
      {purpose === 'watch' && (
        <View style={{paddingHorizontal: 16, paddingTop: 10}}>
          <Text style={{color: t.muted, fontSize: 13, marginBottom: 6}}>How deep to look for projects</Text>
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 6}}>
            {[1, 2, 3].map(n => chip(n === 1 ? 'Subfolders' : `${n} levels`, depth === n, () => setDepth(n)))}
          </View>
          <Text style={{color: t.muted, fontSize: 13, marginTop: 10, marginBottom: 6}}>What counts as a project</Text>
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 6}}>
            {chip('Git repositories', gitOnly, () => setGitOnly(true))}
            {chip('Any folder', !gitOnly, () => setGitOnly(false))}
          </View>
        </View>
      )}
      <View style={{flexDirection: 'row', justifyContent: 'flex-end', paddingHorizontal: 16, paddingTop: 12}}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={purpose === 'watch' ? 'Watch this folder' : 'Use this folder'}
          disabled={!listing}
          onPress={() => listing && onChoose(listing.path, {depth, mode: gitOnly ? 'git' : 'any'})}
          style={{backgroundColor: t.accent, borderRadius: 20, paddingHorizontal: 20, paddingVertical: 10, opacity: listing ? 1 : 0.4}}>
          <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', fontSize: 15}}>
            {purpose === 'watch' ? 'Watch this folder' : 'Use this folder'}
          </Text>
        </Pressable>
      </View>
    </Sheet>
  );
}
