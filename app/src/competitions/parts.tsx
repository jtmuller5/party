import React, {useState} from 'react';
import {Image, Pressable, ScrollView, Text, View, useWindowDimensions} from 'react-native';
import {ImageOff} from 'lucide-react-native';

import {useConnection} from '../api/client';
import {Entry, evidenceUri, fmtDelta, fmtScore} from '../api/competitions';
import {Header} from '../components/ui';
import {useNav} from '../nav';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';

/** One evidence image, loaded with the token as a project icon is. */
export function EvidenceImage({
  projectId,
  slug,
  path,
  size,
  contain,
}: {
  projectId: string;
  slug: string;
  path: string;
  size?: number;
  contain?: boolean;
}) {
  const t = useTheme();
  const conn = useConnection();
  const [failed, setFailed] = useState(false);
  const uri = conn && !conn.demo ? evidenceUri(conn.url, projectId, slug, path) : null;
  const box = size ? {width: size, height: size} : {flex: 1, alignSelf: 'stretch' as const};
  return (
    <View style={[box, {backgroundColor: t.surfaceHigh, borderRadius: contain ? 0 : 8, overflow: 'hidden', alignItems: 'center', justifyContent: 'center'}]}>
      {uri && !failed ? (
        <Image
          accessibilityIgnoresInvertColors
          source={{uri, headers: {Authorization: `Bearer ${conn!.token}`}}}
          onError={() => setFailed(true)}
          resizeMode={contain ? 'contain' : 'cover'}
          style={{position: 'absolute', left: 0, top: 0, right: 0, bottom: 0}}
        />
      ) : (
        <ImageOff color={t.faint} size={22} />
      )}
    </View>
  );
}

const fileName = (path: string) => path.split('/').pop() || path;

/** One image, as big as the screen allows. */
export function EvidenceScreen({projectId, slug, path, title}: {projectId: string; slug: string; path: string; title: string}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={fileName(path)} subtitle={title} />
      <View style={{flex: 1, paddingBottom: insets.bottom}}>
        <EvidenceImage projectId={projectId} slug={slug} path={path} contain />
      </View>
    </View>
  );
}

/**
 * ONE ENTRY ON THE BOARD: its score, why it was disqualified (when it was), the judges'
 * summary, each axis with its score and reason, the nudges sent back, and its evidence in
 * a grid (a tap shows one full size).
 */
export default function EntryScreen({projectId, slug, entry: e, title}: {projectId: string; slug: string; entry: Entry; title: string}) {
  const t = useTheme();
  const nav = useNav();
  const insets = useSafeAreaInsets();
  const {width} = useWindowDimensions();
  const axes = Object.entries(e.axes ?? {});
  const evidence = e.evidence ?? [];
  const cols = width >= 700 ? 5 : 3;
  // The page's own padding (16 each side) and the gaps (8) between the columns.
  const thumb = Math.floor((Math.min(width, 900) - 32 - 8 * (cols - 1)) / cols);
  const delta = fmtDelta(e.delta);
  const subtitle = [`#${e.rank}`, e.dq ? 'disqualified' : `${fmtScore(e.score)} / 10`, delta ? `${delta} since last round` : null]
    .filter(Boolean)
    .join(' · ');
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={[e.label, e.model].filter(Boolean).join(' · ')} subtitle={subtitle} />
      <ScrollView contentContainerStyle={{padding: 16, paddingBottom: insets.bottom + 32}}>
        {e.dq && (
          <View style={{backgroundColor: t.warnSoft, borderRadius: 10, padding: 12, marginBottom: 14}}>
            <Text style={{color: t.error, fontWeight: '700', marginBottom: 4}}>Disqualified</Text>
            {(e.dq_reasons?.length ? e.dq_reasons : ['No reason given']).map((r, i) => (
              <Text key={i} style={{color: t.text, fontSize: 14, marginTop: 2}}>
                {`• ${r}`}
              </Text>
            ))}
          </View>
        )}
        {!!e.summary && <Text style={{color: t.text, fontSize: 15, lineHeight: 21, marginBottom: 14}}>{e.summary}</Text>}

        {axes.length > 0 && <Section text="Scores by axis" />}
        {axes.map(([name, a]) => (
          <View key={name} style={{marginBottom: 14}}>
            <View style={{flexDirection: 'row', alignItems: 'baseline'}}>
              <Text numberOfLines={2} style={{flex: 1, color: t.text, fontSize: 15, fontWeight: '600'}}>
                {name}
              </Text>
              <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.text, fontSize: 15, fontWeight: '700'}}>
                {fmtScore(a.score)}
              </Text>
              {typeof a.weight === 'number' && (
                <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 6, color: t.faint, fontSize: 12}}>
                  {`×${a.weight}`}
                </Text>
              )}
            </View>
            <Bar value={a.score ?? 0} />
            {!!a.why && <Text style={{color: t.muted, fontSize: 13, lineHeight: 18, marginTop: 4}}>{a.why}</Text>}
          </View>
        ))}

        {(e.nudges?.length ?? 0) > 0 && <Section text="Nudges" />}
        {(e.nudges ?? []).map((n, i) => (
          <Text key={i} style={{color: t.text, fontSize: 14, lineHeight: 20, marginBottom: 6}}>
            {`• ${n}`}
          </Text>
        ))}

        <Section text={evidence.length ? `Evidence · ${evidence.length}` : 'Evidence'} />
        {evidence.length === 0 ? (
          <Text style={{color: t.faint, fontSize: 13}}>No evidence for this entry.</Text>
        ) : (
          <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8}}>
            {evidence.map(p => (
              <Pressable
                key={p}
                accessibilityRole="imagebutton"
                accessibilityLabel={`Evidence ${fileName(p)}`}
                onPress={() => nav.push(`evidence-${p}`, () => <EvidenceScreen projectId={projectId} slug={slug} path={p} title={`${e.label} · ${title}`} />)}>
                <EvidenceImage projectId={projectId} slug={slug} path={p} size={thumb} />
                <Text numberOfLines={1} style={{width: thumb, color: t.faint, fontSize: 11, marginTop: 3}}>
                  {fileName(p)}
                </Text>
              </Pressable>
            ))}
          </View>
        )}
        {!!(e.branch || e.sha) && (
          <Text numberOfLines={2} style={{color: t.faint, fontSize: 12, marginTop: 18}}>
            {[e.branch, e.sha].filter(Boolean).join(' @ ')}
          </Text>
        )}
      </ScrollView>
    </View>
  );
}

export function Section({text}: {text: string}) {
  const t = useTheme();
  return (
    <Text numberOfLines={1} style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', marginTop: 8, marginBottom: 8}}>
      {text}
    </Text>
  );
}

/** A score out of 10 as a bar, with the target marked when there is one. */
export function Bar({value, target, dq}: {value: number; target?: number | null; dq?: boolean}) {
  const t = useTheme();
  const pct = Math.max(0, Math.min(10, value)) * 10;
  return (
    <View style={{height: 6, borderRadius: 3, backgroundColor: t.surfaceHigh, marginTop: 6, overflow: 'hidden'}}>
      <View style={{width: `${dq ? 0 : pct}%`, height: 6, borderRadius: 3, backgroundColor: target && value >= target ? t.ok : t.accent}} />
      {!!target && (
        <View style={{position: 'absolute', left: `${Math.min(10, target) * 10}%`, top: 0, bottom: 0, width: 2, marginLeft: -1, backgroundColor: t.muted}} />
      )}
    </View>
  );
}
