import React, {useCallback, useEffect, useState} from 'react';
import {FlatList, Pressable, RefreshControl, ScrollView, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../../safeArea';
import {ChevronRight, File, FileText, Folder as FolderIcon} from 'lucide-react-native';

import {errorText} from '../../api/loops';
import {FolderListing, FolderText, loopsApi} from '../../api/loops';
import {ErrorNote, Header, Loading, Md} from '../../components/ui';
import {useNav} from '../../nav';
import {useTheme} from '../../theme';

/**
 * THE LOOP'S OWN FOLDER, read-only (2026-11-21: "I want to be able to see the files
 * in the loop's folder from the Loopland app"): `.party/loops/<name>/` in its run directory,
 * with LOOP.md, NOTES.md, the journal, scripts and databases. A folder opens as another
 * page of this; a file opens as text (Markdown rendered). Runs and the builder chat
 * write here, so nothing is edited from the phone.
 */
const size = (n: number) =>
  n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB` : `${(n / 1048576).toFixed(1)} MB`;

const ago = (s: number) => {
  const d = Date.now() / 1000 - s;
  if (d < 90) return 'just now';
  if (d < 3600) return `${Math.round(d / 60)} min ago`;
  if (d < 86400) return `${Math.round(d / 3600)} h ago`;
  return new Date(s * 1000).toLocaleDateString(undefined, {day: 'numeric', month: 'short'});
};

const join = (a: string, b: string) => (a ? `${a}/${b}` : b);

/** The folder's tile on the settings menu says this. */
export const folderSummary = 'LOOP.md, notes, journal and scripts';

export function FolderScreen({loopId, loopName, path = ''}: {loopId: string; loopName: string; path?: string}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const [listing, setListing] = useState<FolderListing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      setListing(await loopsApi.folder(loopId, path));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [loopId, path]);

  useEffect(() => {
    load();
  }, [load]);

  type Entry = {kind: 'dir'; name: string} | {kind: 'file'; name: string; size: number; mtime: number};
  const entries: Entry[] = listing
    ? [
        ...listing.dirs.map(name => ({kind: 'dir' as const, name})),
        ...listing.files.map(f => ({kind: 'file' as const, ...f})),
      ]
    : [];

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={path ? path.split('/').pop()! : 'Folder'} subtitle={path ? `${loopName} · ${path}` : listing?.root ?? loopName} />
      {listing === null ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : (
        <FlatList
          data={entries}
          keyExtractor={e => `${e.kind}:${e.name}`}
          refreshControl={
            <RefreshControl
              refreshing={refreshing}
              onRefresh={async () => {
                setRefreshing(true);
                await load();
                setRefreshing(false);
              }}
            />
          }
          contentContainerStyle={{paddingBottom: insets.bottom + 16}}
          ListEmptyComponent={<Text style={{color: t.muted, padding: 16}}>Nothing in here yet</Text>}
          renderItem={({item}) => {
            const isDir = item.kind === 'dir';
            const Icon = isDir ? FolderIcon : /\.(md|txt)$/i.test(item.name) ? FileText : File;
            return (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={item.name}
                onPress={() =>
                  isDir
                    ? nav.push(`folder-${join(path, item.name)}`, () => (
                        <FolderScreen loopId={loopId} loopName={loopName} path={join(path, item.name)} />
                      ))
                    : nav.push(`file-${join(path, item.name)}`, () => (
                        <FileScreen loopId={loopId} loopName={loopName} path={join(path, item.name)} />
                      ))
                }
                style={({pressed}) => ({
                  flexDirection: 'row',
                  alignItems: 'center',
                  paddingHorizontal: 16,
                  paddingVertical: 12,
                  backgroundColor: pressed ? t.surfaceHigh : 'transparent',
                })}>
                <Icon color={isDir ? t.accent : t.muted} size={20} />
                <View style={{flex: 1, marginLeft: 14}}>
                  <Text numberOfLines={1} style={{color: t.text, fontSize: 16}}>
                    {item.name}
                  </Text>
                  {item.kind === 'file' && (
                    <Text style={{color: t.muted, fontSize: 12, marginTop: 1}}>
                      {size(item.size)} · {ago(item.mtime)}
                    </Text>
                  )}
                </View>
                {isDir && <ChevronRight color={t.faint} size={18} />}
              </Pressable>
            );
          }}
        />
      )}
    </View>
  );
}

export function FileScreen({loopId, loopName, path}: {loopId: string; loopName: string; path: string}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const [file, setFile] = useState<FolderText | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [raw, setRaw] = useState(false);

  const load = useCallback(async () => {
    try {
      setFile(await loopsApi.folderFile(loopId, path));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [loopId, path]);

  useEffect(() => {
    load();
  }, [load]);

  const md = /\.md$/i.test(path);
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title={path.split('/').pop()!}
        subtitle={file ? `${loopName} · ${size(file.size)}` : loopName}
      />
      {file === null ? (
        error ? <ErrorNote text={error} onRetry={load} /> : <Loading />
      ) : file.binary ? (
        <Text style={{color: t.muted, padding: 16}}>Not a text file ({size(file.size)}).</Text>
      ) : (
        <ScrollView contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 24}}>
          {md && (
            <Pressable accessibilityRole="button" onPress={() => setRaw(r => !r)} style={{alignSelf: 'flex-end', marginBottom: 8}}>
              <Text style={{color: t.accent, fontWeight: '600'}}>{raw ? 'Formatted' : 'Plain text'}</Text>
            </Pressable>
          )}
          {md && !raw ? (
            <Md text={file.text} />
          ) : (
            <ScrollView horizontal>
              <Text selectable style={{color: t.text, fontFamily: 'monospace', fontSize: 12}}>
                {file.text}
              </Text>
            </ScrollView>
          )}
          {file.truncated && (
            <Text style={{color: t.muted, marginTop: 12}}>Only the first 200 KB is shown.</Text>
          )}
        </ScrollView>
      )}
    </View>
  );
}
