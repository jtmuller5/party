import React, {useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, Alert, Pressable, Share, Text, View} from 'react-native';
import {File, SlidersVertical, X} from 'lucide-react-native';

import {errorText} from '../../api/loops';
import {LibPrompt, LoopDetail, LoopFile, loopsApi, PromptSet, sizeLabel} from '../../api/loops';
import {Sheet, SheetRow} from '../../components/Sheet';
import {useTheme} from '../../theme';
import {Button, Heading, Note} from './form';
import {SettingPage} from './pages';
import {LoopStore} from './store';

/**
 * Two of a loop's settings that are lists of their own: the library PROMPTS added under
 * its instructions (and when each goes in), and the FILES every run can read.
 */

const whenLabel = (w: string | null | undefined) => (w === 'review' ? 'Review runs only' : 'Every run');

export const promptsSummary = (l: LoopDetail) => (l.shared_prompts?.length ? l.shared_prompts.join(', ') : 'None attached');

export function PromptsPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const id = store.id;
  const [prompts, setPrompts] = useState<LibPrompt[] | null>(null);
  const [sets, setSets] = useState<PromptSet[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [choosing, setChoosing] = useState<LibPrompt | null>(null);
  const [attaching, setAttaching] = useState(false);

  const load = useCallback(async () => {
    try {
      const [p, s] = await Promise.all([loopsApi.loopPrompts(id), loopsApi.loopSets(id).catch(() => [])]);
      setPrompts(p);
      setSets(s);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  const run = async (f: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await f();
      await load();
      store.load();
    } catch (e) {
      Alert.alert('Could not save', errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const used = (prompts ?? []).filter(p => p.attached || (p.via_sets ?? []).length > 0);
  const attachedIds = (prompts ?? []).filter(p => p.attached).map(p => p.id);
  const setIds = sets.filter(s => s.attached).map(s => s.id);

  const sheets = (
    <>
      <Sheet open={!!choosing} onClose={() => setChoosing(null)} title={choosing?.name}>
        {choosing &&
          (
            [
              ['every', 'Every run', undefined],
              ['review', 'Review runs only', undefined],
              ['', 'As the library says', whenLabel(choosing.when)],
            ] as const
          ).map(([value, label, detail]) => (
            <SheetRow
              key={label}
              label={label}
              detail={detail}
              selected={(choosing.own_when ?? '') === value}
              onPress={() => {
                const p = choosing;
                setChoosing(null);
                run(() => loopsApi.setPromptWhen(id, p.id, value || null));
              }}
            />
          ))}
      </Sheet>
      <Sheet open={attaching} onClose={() => setAttaching(false)} title="Attach prompts">
        {sets.length > 0 && (
          <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, paddingHorizontal: 16, paddingTop: 8}}>
            SETS
          </Text>
        )}
        {sets.map(s => (
          <SheetRow
            key={s.id}
            label={s.name}
            detail={s.note}
            selected={!!s.attached}
            disabled={busy}
            onPress={() => run(() => loopsApi.setLoopSets(id, s.attached ? setIds.filter(x => x !== s.id) : [...setIds, s.id]))}
          />
        ))}
        <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, paddingHorizontal: 16, paddingTop: 8}}>
          PROMPTS
        </Text>
        {(prompts ?? []).map(p => (
          <SheetRow
            key={p.id}
            label={p.name}
            detail={
              (p.via_sets ?? []).length && !p.attached ? `From ${(p.via_sets ?? []).join(', ')}` : p.body.replace(/\n/g, ' ')
            }
            selected={!!p.attached}
            disabled={busy}
            onPress={() =>
              run(() => loopsApi.setLoopPrompts(id, p.attached ? attachedIds.filter(x => x !== p.id) : [...attachedIds, p.id]))
            }
          />
        ))}
      </Sheet>
    </>
  );

  return (
    <SettingPage store={store} title="Prompts" extra={sheets}>
      {() => (
        <>
          <Note text="Library prompts added under the instructions. Tap one to choose every run or review runs only." />
          {error ? (
            <Note error text={error} />
          ) : prompts === null ? (
            <ActivityIndicator color={t.accent} style={{marginTop: 16}} />
          ) : used.length === 0 ? (
            <Note text="None attached. Every run gets the same instructions." />
          ) : (
            <View style={{marginTop: 8, marginHorizontal: -16}}>
              {used.map(p => (
                <Pressable
                  key={p.id}
                  accessibilityRole="button"
                  disabled={busy}
                  onPress={() => setChoosing(p)}
                  style={({pressed}) => ({
                    flexDirection: 'row',
                    alignItems: 'center',
                    paddingHorizontal: 16,
                    paddingVertical: 10,
                    backgroundColor: pressed ? t.surfaceHigh : 'transparent',
                  })}>
                  <View style={{flex: 1}}>
                    <Text numberOfLines={1} style={{color: t.text, fontSize: 16}}>
                      {p.name}
                    </Text>
                    <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
                      {[whenLabel(p.loop_when ?? p.when), (p.via_sets ?? []).length ? `from ${(p.via_sets ?? []).join(', ')}` : null]
                        .filter(Boolean)
                        .join(' · ')}
                    </Text>
                  </View>
                  <SlidersVertical color={t.faint} size={18} />
                </Pressable>
              ))}
            </View>
          )}
          <View style={{marginTop: 16}}>
            <Button kind="outline" label="Attach prompts and sets" disabled={prompts === null || busy} onPress={() => setAttaching(true)} />
          </View>
        </>
      )}
    </SettingPage>
  );
}

// ---------------------------------------------------------------- files

/**
 * The loop's files (.party/loops/<slug>/files/): kept in its folder, every run can read
 * them. Open one in the browser, or remove it. Adding needs a file picker, which this
 * build does not have yet.
 */
export function FilesPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const id = store.id;
  const [files, setFiles] = useState<LoopFile[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = useCallback(async (f: () => Promise<LoopFile[]>) => {
    setBusy(true);
    try {
      setFiles(await f());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    run(() => loopsApi.files(id));
  }, [id, run]);

  return (
    <SettingPage store={store} title="Files">
      {() => (
        <>
          <Note text="Kept in the loop's folder. Every run can read them. To add one, put it in the folder or ask the builder chat." />
          {error && <Note error text={error} />}
          {files === null && !error && <ActivityIndicator color={t.accent} style={{marginTop: 16}} />}
          {files?.length === 0 && <Note text="No files yet" />}
          {!!files?.length && <Heading text={`${files.length} ${files.length === 1 ? 'file' : 'files'}`} />}
          <View style={{marginHorizontal: -16}}>
            {(files ?? []).map(f => (
              <View key={f.name} style={{flexDirection: 'row', alignItems: 'center', paddingLeft: 16}}>
                {/* SHARED, NOT OPENED: Party's server wants its token, and a link cannot carry it. */}
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Share ${f.name}`}
                  disabled={!isText(f.name)}
                  onPress={() =>
                    loopsApi
                      .fileText(id, f.name)
                      .then(text => Share.share({title: f.name, message: text}))
                      .catch(e => Alert.alert(f.name, errorText(e)))
                  }
                  style={{flex: 1, flexDirection: 'row', alignItems: 'center', paddingVertical: 10}}>
                  <File color={t.muted} size={20} />
                  <View style={{flex: 1, marginLeft: 12}}>
                    <Text numberOfLines={1} style={{color: t.text, fontSize: 15}}>
                      {f.name}
                    </Text>
                    <Text numberOfLines={1} style={{color: t.muted, fontSize: 12}}>{sizeLabel(f.size)}</Text>
                  </View>
                </Pressable>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Remove ${f.name}`}
                  disabled={busy}
                  hitSlop={8}
                  onPress={() =>
                    Alert.alert('Remove file?', f.name, [
                      {text: 'Cancel', style: 'cancel'},
                      {text: 'Remove', style: 'destructive', onPress: () => run(() => loopsApi.removeFile(id, f.name))},
                    ])
                  }
                  style={{padding: 14, opacity: busy ? 0.4 : 1}}>
                  <X color={t.muted} size={18} />
                </Pressable>
              </View>
            ))}
          </View>
        </>
      )}
    </SettingPage>
  );
}

/** Shared as text: a picture or a PDF read as text would be noise. */
const isText = (name: string) => /\.(md|txt|json|jsonl|csv|tsv|ya?ml|toml|py|sh|js|ts|tsx|html|xml|log|ini|cfg|sql)$/i.test(name);
