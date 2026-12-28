import React, {useState} from 'react';
import {Image, PixelRatio, Pressable, Text, View} from 'react-native';
import {ImageOff} from 'lucide-react-native';

import {useConnection} from '../api/client';
import {imageUri, PartyImage} from '../api/parties';
import {PicturesScreen} from '../competitions/ZoomImage';
import {useNav} from '../nav';
import {useTheme} from '../theme';

const SHOWN = 4;

/** THE PICTURES OF A POST: one in its own shape, more as a grid of two. A tap opens them all. */
export function Pictures({
  partyId,
  images = [],
  title,
  onOpen,
}: {
  partyId: string;
  images?: PartyImage[];
  title: string;
  /** Before they open: a sheet they are in has to close, or it covers them. */
  onOpen?: () => void;
}) {
  const t = useTheme();
  const nav = useNav();
  const conn = useConnection();
  if (!images.length) return null;
  const source = (id: string, width?: number) =>
    conn && !conn.demo ? {uri: imageUri(conn.url, partyId, id, width), headers: {Authorization: `Bearer ${conn.token}`}} : null;
  const open = (index: number) => {
    onOpen?.();
    nav.push('pictures', () => <PicturesScreen pictures={images.map(i => ({key: i.id, name: i.name, source: source(i.id)}))} index={index} title={title} />);
  };
  const one = images.length === 1;
  const shown = images.slice(0, SHOWN);
  const more = images.length - shown.length;
  // A tall screenshot or a wide strip is cut to fit in the feed; the tap shows all of it.
  const shape = Math.max(0.8, Math.min(2.2, images[0].w / images[0].h || 1));
  // Two to a row; with three the last has a row of its own.
  const rows = shown.flatMap((_, i) => (i % 2 ? [] : [shown.slice(i, i + 2)]));
  return (
    <View style={{gap: 4, marginTop: 10, borderRadius: 14, overflow: 'hidden', maxWidth: 520}}>
      {rows.map((row, r) => (
        <View key={row[0].id} style={{flexDirection: 'row', gap: 4, width: '100%', aspectRatio: one ? shape : 2}}>
          {row.map((image, c) => {
            const i = r * 2 + c;
            return (
              <Pressable
                key={image.id}
                accessibilityRole="imagebutton"
                accessibilityLabel={`Picture ${image.name}`}
                onPress={() => open(i)}
                style={{flex: 1, backgroundColor: t.surfaceHigh, alignItems: 'center', justifyContent: 'center'}}>
                <Drawn source={source(image.id, (row.length === 1 ? 360 : 180) * PixelRatio.get())} />
                {/\.gif$/i.test(image.id) && (
                  // Still in the feed, where a small copy is drawn; it plays full screen.
                  <Text style={{position: 'absolute', left: 8, bottom: 8, color: '#fff', backgroundColor: 'rgba(0,0,0,0.6)', borderRadius: 6, overflow: 'hidden', paddingHorizontal: 6, paddingVertical: 2, fontSize: 12, fontWeight: '700'}}>GIF</Text>
                )}
                {more > 0 && i === shown.length - 1 && (
                  <View style={{position: 'absolute', left: 0, right: 0, top: 0, bottom: 0, backgroundColor: 'rgba(0,0,0,0.5)', alignItems: 'center', justifyContent: 'center'}}>
                    <Text style={{color: '#fff', fontSize: 22, fontWeight: '700'}}>{`+${more}`}</Text>
                  </View>
                )}
              </Pressable>
            );
          })}
        </View>
      ))}
    </View>
  );
}

function Drawn({source}: {source: {uri: string; headers: Record<string, string>} | null}) {
  const t = useTheme();
  const [failed, setFailed] = useState(false);
  if (!source || failed) return <ImageOff color={t.faint} size={24} />;
  return (
    <Image
      accessibilityIgnoresInvertColors
      source={source}
      onError={() => setFailed(true)}
      resizeMode="cover"
      resizeMethod="resize"
      style={{position: 'absolute', left: 0, right: 0, top: 0, bottom: 0}}
    />
  );
}
