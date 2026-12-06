import React, {useEffect, useState} from 'react';
import {ActivityIndicator, Image, Text, View} from 'react-native';

import {useConnection} from '../api/client';
import type {Project} from '../api/types';

/**
 * A PROJECT'S FACE: its own app icon in a rounded square, as on a phone's home screen.
 * The server finds the icon in the project's folder (`icon` is its version; null when
 * there is none). Without one, or until it loads, the tile is the project's colour with
 * its initials, so every project still has a face you can tell apart.
 */

const PALETTE = ['#3b82f6', '#22c55e', '#ef4444', '#f59e0b', '#a855f7', '#14b8a6', '#ec4899', '#6366f1'];

/** "Vault Messages" → VM, "gus" → G, "react-native" → RN. At most two letters. */
export function initials(name: string): string {
  const words = name.split(/[\s\-_./]+/).filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : (words[0] ?? '?').slice(0, 1);
  return letters.toUpperCase();
}

export function tileColor(p: Pick<Project, 'id' | 'color'>): string {
  if (/^#[0-9a-f]{6}$/i.test(p.color ?? '')) return p.color;
  let h = 0;
  for (const c of p.id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

/** Where the server serves a project's icon: the one it shows, or one of those it found. */
export function iconUri(base: string, projectId: string, version: string, path?: string): string {
  const id = encodeURIComponent(projectId);
  return path
    ? `${base}/projects/${id}/icon?path=${encodeURIComponent(path)}`
    : `${base}/projects/${id}/icon?v=${encodeURIComponent(version)}`;
}

export function ProjectIcon({
  project: p,
  size,
  working,
  path,
}: {
  project: Pick<Project, 'id' | 'name' | 'color'> & {icon?: string | null; missing?: boolean};
  size: number;
  /** Something works in the project: a small spinner on the corner. */
  working?: boolean;
  /** One of the icons the server found, for the chooser, instead of the one it shows. */
  path?: string;
}) {
  const conn = useConnection();
  const uri = conn && !conn.demo && (path || p.icon) ? iconUri(conn.url, p.id, p.icon ?? '', path) : null;
  // The letter tile shows until the picture is in, and stays if it never comes.
  const [state, setState] = useState<'loading' | 'shown' | 'failed'>('loading');
  useEffect(() => setState('loading'), [uri]);
  const radius = Math.round(size * 0.225);
  const badge = Math.max(14, Math.round(size * 0.34));
  return (
    // Never the click's target: whatever holds the icon is the button (on the Mac the
    // picture took the click for itself).
    <View pointerEvents="none" style={{width: size, height: size, opacity: p.missing ? 0.4 : 1}}>
      <View
        style={{
          width: size,
          height: size,
          borderRadius: radius,
          overflow: 'hidden',
          backgroundColor: tileColor(p),
          alignItems: 'center',
          justifyContent: 'center',
        }}>
        <Text
          allowFontScaling={false}
          numberOfLines={1}
          style={{color: '#fff', fontWeight: '700', fontSize: Math.round(size * 0.4), letterSpacing: 0.5}}>
          {initials(p.name)}
        </Text>
        {uri && state !== 'failed' && (
          <Image
            testID="project-icon-image"
            accessibilityIgnoresInvertColors
            source={{uri, headers: {Authorization: `Bearer ${conn!.token}`}}}
            onLoad={() => setState('shown')}
            onError={() => setState('failed')}
            resizeMode="cover"
            style={{position: 'absolute', left: 0, top: 0, width: size, height: size, backgroundColor: '#fff', opacity: state === 'shown' ? 1 : 0}}
          />
        )}
      </View>
      {working && (
        <View
          accessibilityLabel="Working"
          style={{
            position: 'absolute',
            right: -4,
            bottom: -4,
            width: badge,
            height: badge,
            borderRadius: badge / 2,
            backgroundColor: '#11141b',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
          <ActivityIndicator size={badge - 6} color="#8ab4ff" />
        </View>
      )}
    </View>
  );
}
