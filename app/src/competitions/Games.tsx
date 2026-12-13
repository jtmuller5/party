import React, {useState} from 'react';
import {Image, Linking, PixelRatio, Pressable, ScrollView, Text, View} from 'react-native';
import {ImageOff, Play} from 'lucide-react-native';

import {Connection, errorText, useConnection} from '../api/client';
import {bracketApi, evidenceUri} from '../api/competitions';
import {Header} from '../components/ui';
import {toast} from '../components/Toast';
import {useSafeAreaInsets} from '../safeArea';
import {useTheme} from '../theme';
import {Section} from './parts';

/**
 * PLAYED GAMES, for bracket and arena competitions: every game the bots played is a replay
 * (the game's own scrubbable viewer, index.html) and, once the game project has recorded it,
 * a short MP4 (game.mp4, the whole game at 2x, and poster.jpg, its last frame). Watch opens
 * the MP4 in the browser through Party's preview route (the app has no video player of its
 * own; a phone's browser plays an H.264 MP4 inline and seeks it). Replay opens the viewer.
 */
export type PlayedGame = {
  /** The game's folder, relative to the competition: bracket/<match>/g<n>, arena/r<k>/g<n>. */
  dir: string;
  /** "Game 2", "Round 3 · game 1". */
  title: string;
  /** Who won and how, one line. */
  line: string;
  /** Stats or placements, wraps to two lines at most. */
  detail?: string;
  poster?: string | null;
  video?: boolean;
};

async function openGame(conn: Connection | null, projectId: string, slug: string, g: PlayedGame, what: 'video' | 'replay') {
  try {
    if (!conn) return toast('Not connected');
    const link = await bracketApi.replay(projectId, slug, g.dir);
    const url = what === 'video' ? link.video ?? link.url : link.url ?? link.video;
    if (!url) return toast('This game has no recording');
    await Linking.openURL(`${conn.url}${url}`);
  } catch (e) {
    toast(`Could not open the game: ${errorText(e)}`);
  }
}

export function useOpenGame(projectId: string, slug: string) {
  const conn = useConnection();
  return (g: PlayedGame, what: 'video' | 'replay' = 'video') => openGame(conn, projectId, slug, g, what);
}

/** A game's poster at a fixed size (4:3), loaded with the token through the evidence route. */
export function Poster({projectId, slug, path, width}: {projectId: string; slug: string; path?: string | null; width: number}) {
  const t = useTheme();
  const conn = useConnection();
  const [failed, setFailed] = useState(false);
  const height = Math.round((width * 3) / 4);
  const uri = path && conn && !conn.demo ? evidenceUri(conn.url, projectId, slug, path, Math.round(width * PixelRatio.get())) : null;
  return (
    <View style={{width, height, borderRadius: 8, overflow: 'hidden', backgroundColor: t.surfaceHigh, alignItems: 'center', justifyContent: 'center'}}>
      {uri && !failed ? (
        <Image
          accessibilityIgnoresInvertColors
          source={{uri, headers: {Authorization: `Bearer ${conn!.token}`}}}
          onError={() => setFailed(true)}
          resizeMode="cover"
          resizeMethod="resize"
          style={{position: 'absolute', left: 0, top: 0, right: 0, bottom: 0}}
        />
      ) : (
        <ImageOff color={t.faint} size={20} />
      )}
      {!!path && (
        <View style={{position: 'absolute', backgroundColor: 'rgba(0,0,0,0.55)', borderRadius: 18, padding: 7}}>
          <Play color="#ffffff" size={16} fill="#ffffff" />
        </View>
      )}
    </View>
  );
}

function Pill({label, a11y, onPress, primary}: {label: string; a11y: string; onPress: () => void; primary?: boolean}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={a11y}
      hitSlop={6}
      onPress={onPress}
      style={({pressed}) => ({
        flexShrink: 1,
        minHeight: 34,
        justifyContent: 'center',
        borderRadius: 17,
        paddingHorizontal: 12,
        marginRight: 8,
        marginTop: 6,
        backgroundColor: primary ? t.accent : 'transparent',
        borderWidth: primary ? 0 : 1,
        borderColor: t.line,
        opacity: pressed ? 0.7 : 1,
      })}>
      <Text numberOfLines={1} style={{color: primary ? '#ffffff' : t.text, fontWeight: '700', fontSize: 13}}>
        {label}
      </Text>
    </Pressable>
  );
}

/** One game: its poster (tap to watch), who won, the detail, Watch and Replay. */
export function GameRow({projectId, slug, g}: {projectId: string; slug: string; g: PlayedGame}) {
  const t = useTheme();
  const open = useOpenGame(projectId, slug);
  return (
    <View style={{flexDirection: 'row', paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: t.line}}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`Watch ${g.title.toLowerCase()}`}
        onPress={() => open(g, g.video ? 'video' : 'replay')}
        style={{flexShrink: 0, marginRight: 12}}>
        <Poster projectId={projectId} slug={slug} path={g.poster} width={112} />
      </Pressable>
      <View style={{flex: 1, minWidth: 0}}>
        <Text numberOfLines={1} style={{color: t.text, fontWeight: '700', fontSize: 15}}>
          {g.title}
        </Text>
        <Text numberOfLines={2} style={{color: t.text, fontSize: 13, marginTop: 1}}>
          {g.line}
        </Text>
        {!!g.detail && (
          <Text numberOfLines={2} style={{color: t.faint, fontSize: 12, marginTop: 1}}>
            {g.detail}
          </Text>
        )}
        <View style={{flexDirection: 'row', flexWrap: 'wrap'}}>
          {g.video && <Pill primary label="Watch" a11y={`Watch ${g.title.toLowerCase()}: ${g.line}`} onPress={() => open(g, 'video')} />}
          <Pill label="Replay" a11y={`Open the interactive replay of ${g.title.toLowerCase()}`} onPress={() => open(g, 'replay')} />
        </View>
      </View>
    </View>
  );
}

/** A page of games: a match, a round of an arena, the qualifier. */
export function GamesScreen({
  projectId,
  slug,
  title,
  subtitle,
  groups,
}: {
  projectId: string;
  slug: string;
  title: string;
  subtitle?: string;
  groups: {name?: string; games: PlayedGame[]}[];
}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title={title} subtitle={subtitle} />
      <ScrollView contentContainerStyle={{paddingHorizontal: 16, paddingTop: 4, paddingBottom: insets.bottom + 96}}>
        {groups.map((gr, i) => (
          <View key={gr.name ?? i}>
            {!!gr.name && <Section text={gr.name} />}
            {gr.games.map(g => (
              <GameRow key={g.dir} projectId={projectId} slug={slug} g={g} />
            ))}
          </View>
        ))}
        {!groups.some(g => g.games.length) && <Text style={{color: t.faint, fontSize: 13, paddingTop: 12}}>No games played yet.</Text>}
      </ScrollView>
    </View>
  );
}

/** HIGHLIGHTS: a row of posters, the most important games first (a bracket's final, an arena's last round). */
export function Highlights({projectId, slug, games, title = 'Highlights'}: {projectId: string; slug: string; games: PlayedGame[]; title?: string}) {
  const t = useTheme();
  const open = useOpenGame(projectId, slug);
  if (!games.length) return null;
  return (
    <View style={{marginBottom: 4}}>
      <Section text={title} />
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{paddingRight: 8}}>
        {games.map(g => (
          <Pressable
            key={g.dir}
            accessibilityRole="button"
            accessibilityLabel={`Watch ${g.title.toLowerCase()}: ${g.line}`}
            onPress={() => open(g, g.video ? 'video' : 'replay')}
            style={({pressed}) => ({width: 168, marginRight: 10, opacity: pressed ? 0.7 : 1})}>
            <Poster projectId={projectId} slug={slug} path={g.poster} width={168} />
            <Text numberOfLines={1} style={{color: t.text, fontWeight: '700', fontSize: 13, marginTop: 4}}>
              {g.title}
            </Text>
            <Text numberOfLines={2} style={{color: t.faint, fontSize: 12}}>
              {g.line}
            </Text>
          </Pressable>
        ))}
      </ScrollView>
    </View>
  );
}
