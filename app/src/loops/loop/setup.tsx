import React, {useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, Pressable, ScrollView, Text, View} from 'react-native';
import {ChevronRight, FileCode} from 'lucide-react-native';

import {errorText} from '../../api/loops';
import {Loaders, LoaderResult, loopsApi} from '../../api/loops';
import {useNav} from '../../nav';
import {useTheme} from '../../theme';
import {FileScreen} from './folder';
import {Button, Heading, Note} from './form';
import {openBuilder} from './LoopActions';
import {SettingPage} from './pages';
import {LoopStore} from './store';

/**
 * SETUP SCRIPTS (2026-11-21: "setup scripts that run before every loop session ...
 * they would live in the loop folder ... the output would be sent as additional context
 * to the loop"). Those are the server's LOADERS (loaders.py, since 2026-11-20): every
 * .sh or .py in the folder's load/, run in name order in the run directory before each
 * run and each check-in, its output in the prompt under "loaded before this run". This
 * page lists them, runs them on demand to show what the next run gets, and sends you to
 * the builder chat to write one: the phone does not edit files.
 */
export function SetupScriptsPage({store}: {store: LoopStore}) {
  const t = useTheme();
  const nav = useNav();
  const [list, setList] = useState<Loaders | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<LoaderResult[] | null>(null);
  const [running, setRunning] = useState(false);
  const loopId = store.id;

  const load = useCallback(async () => {
    try {
      setList(await loopsApi.loaders(loopId));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [loopId]);

  useEffect(() => {
    load();
  }, [load]);

  const runNow = async () => {
    setRunning(true);
    setError(null);
    try {
      setResults((await loopsApi.runLoaders(loopId)).results);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setRunning(false);
    }
  };

  return (
    <SettingPage store={store} title="Setup scripts">
      {l => (
        <>
          <Note text="Scripts in this loop's load/ folder run before every run (and every check-in of a one-session loop), in name order, in the run's directory. What they print goes to the run as context, under “loaded before this run”. A script that fails is reported and the run still starts." />
          <Heading text="Scripts" />
          {list === null ? (
            error ? <Note text={error} error /> : <ActivityIndicator color={t.accent} />
          ) : list.scripts.length === 0 ? (
            <Text style={{color: t.muted, marginBottom: 4}}>None yet. Ask the builder to write one.</Text>
          ) : (
            list.scripts.map(f => (
              <Pressable
                key={f.name}
                accessibilityRole="button"
                accessibilityLabel={f.name}
                onPress={() =>
                  nav.push(`file-load/${f.name}`, () => (
                    <FileScreen loopId={l.id} loopName={l.name} path={`load/${f.name}`} />
                  ))
                }
                style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 10}}>
                <FileCode color={t.accent} size={18} />
                <Text style={{flex: 1, marginLeft: 12, color: t.text, fontSize: 15}}>{f.name}</Text>
                <ChevronRight color={t.faint} size={18} />
              </Pressable>
            ))
          )}
          {!!list?.skipped.length && (
            <Note text={`Also in load/: ${list.skipped.join(', ')}. Not .sh or .py, so skipped unless executable.`} />
          )}
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12}}>
            {!!list?.scripts.length && (
              <Button label="Run them now" kind="outline" busy={running} onPress={runNow} />
            )}
            <Button label="Ask the builder for one" kind="text" onPress={() => openBuilder(nav, l)} />
          </View>
          {!!error && list !== null && <Note text={error} error />}
          {results && (
            <>
              <Heading text="What the next run would get" />
              {results.length === 0 && <Text style={{color: t.muted}}>Nothing ran.</Text>}
              {results.map(r => (
                <View key={r.name} style={{marginBottom: 12}}>
                  <Text style={{color: r.code === 0 ? t.text : t.error, fontWeight: '600'}}>
                    {r.name}{' '}
                    <Text style={{color: t.muted, fontWeight: '400'}}>
                      {r.code === 124 ? 'timed out' : r.code == null ? 'did not finish' : `exit ${r.code}`} · {r.seconds} s
                    </Text>
                  </Text>
                  <ScrollView
                    horizontal
                    style={{marginTop: 6, borderRadius: 8, backgroundColor: t.surfaceHigh}}
                    contentContainerStyle={{padding: 10}}>
                    <Text selectable style={{color: t.text, fontFamily: 'monospace', fontSize: 12}}>
                      {r.output || '(no output)'}
                    </Text>
                  </ScrollView>
                </View>
              ))}
            </>
          )}
        </>
      )}
    </SettingPage>
  );
}
