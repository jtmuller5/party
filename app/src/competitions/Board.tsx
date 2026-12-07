import React, {memo, useCallback, useEffect, useRef, useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';
import {Heart} from 'lucide-react-native';

import {errorText} from '../api/client';
import {Board, KIND_NAMES, Post, authorName, competitionsApi, seconds, usedText} from '../api/competitions';
import {Sheet} from '../components/Sheet';
import {Theme, useTheme} from '../theme';

/**
 * THE FINDINGS BOARD (2026-12-06): what competitors learned about the problem (findings,
 * dead ends) and what the judges see nobody has solved (open problems). A judge moderates
 * each post before the others see it; you see everything, what was cut included. A heart
 * is your like, which the runner shows competitors; "used by" is who acted on a post, and
 * a judge's confirmation of that use is what counts toward its author's Contribution.
 */
export function useBoard(projectId: string, slug: string) {
  const [board, setBoard] = useState<Board | null>(null);
  // Likes in flight: a poll must not undo the heart you just tapped.
  const pending = useRef(new Map<string, boolean>());
  const load = useCallback(async () => {
    try {
      const got = await competitionsApi.board(projectId, slug);
      if (!got || !Array.isArray(got.posts)) return;
      const posts = got.posts.map(p => {
        const want = pending.current.get(p.id);
        return want === undefined || want === p.liked ? p : {...p, liked: want, likes: p.likes + (want ? 1 : -1)};
      });
      setBoard({...got, posts, contribution: got.contribution ?? {}});
    } catch {
      // An older server has no board.
    }
  }, [projectId, slug]);
  useEffect(() => {
    load();
  }, [load]);
  const toggle = useCallback(
    async (p: Post) => {
      const on = !p.liked;
      const patch = (liked: boolean, likes: number) =>
        setBoard(b => b && {...b, posts: b.posts.map(x => (x.id === p.id ? {...x, liked, likes} : x))});
      pending.current.set(p.id, on);
      patch(on, Math.max(0, p.likes + (on ? 1 : -1)));
      try {
        const got = await competitionsApi.like(projectId, slug, p.id, on);
        patch(got.liked, got.likes);
      } catch (e) {
        patch(p.liked, p.likes);
        Alert.alert('Party', errorText(e));
      } finally {
        pending.current.delete(p.id);
      }
    },
    [projectId, slug],
  );
  return {board, load, toggle};
}

export type Sort = 'newest' | 'liked';

export function sortPosts(posts: Post[], sort: Sort): Post[] {
  if (sort === 'newest') return posts;
  // Most liked first; a removed post last whatever its likes; ties stay newest first.
  return [...posts]
    .map((p, i) => ({p, i}))
    .sort((a, b) => Number(a.p.status === 'removed') - Number(b.p.status === 'removed') || b.p.likes - a.p.likes || a.i - b.i)
    .map(x => x.p);
}

function kindColor(t: Theme, kind: Post['kind']) {
  return kind === 'finding' ? t.ok : kind === 'dead_end' ? t.warn : t.review;
}

/** One post: its kind, who and when, the text, and at the right your heart and its uses. */
export const PostCard = memo(function PostCard({post: p, onLike, onOpen}: {post: Post; onLike: (p: Post) => void; onOpen: (p: Post) => void}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const removed = p.status === 'removed';
  const used = usedText(p);
  return (
    <View style={{flexDirection: 'row', paddingVertical: 8, paddingHorizontal: 4, opacity: removed ? 0.6 : 1}}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${KIND_NAMES[p.kind]} by ${authorName(p)}`}
        onPress={() => onOpen(p)}
        style={({pressed}) => ({flex: 1, borderRadius: 8, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
        <View style={{flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 6}}>
          <View style={{backgroundColor: removed ? t.surfaceHigh : kindColor(t, p.kind), borderRadius: 4, paddingHorizontal: 6, paddingVertical: 1}}>
            <Text numberOfLines={1} allowFontScaling={false} style={{color: removed ? t.muted : '#fff', fontSize: 11, fontWeight: '700'}}>
              {KIND_NAMES[p.kind]}
            </Text>
          </View>
          <Text numberOfLines={1} style={{flexShrink: 1, color: t.muted, fontSize: 12, fontWeight: '600'}}>
            {`${authorName(p)} · round ${p.round}`}
          </Text>
        </View>
        {removed ? (
          <>
            <Text numberOfLines={3} style={{color: t.muted, fontSize: 13, fontStyle: 'italic', marginTop: 4}}>
              {`Removed by judge${p.note ? `: ${p.note}` : ''}`}
            </Text>
            <Pressable accessibilityRole="button" accessibilityLabel={open ? 'Hide the removed text' : 'Show the removed text'} onPress={() => setOpen(o => !o)} hitSlop={6}>
              <Text style={{color: t.accent, fontSize: 13, fontWeight: '600', marginTop: 4}}>{open ? 'Hide text' : 'Show text'}</Text>
            </Pressable>
            {open && <Text style={{color: t.muted, fontSize: 14, lineHeight: 19, marginTop: 4}}>{p.original || p.text}</Text>}
          </>
        ) : (
          <>
            <Text style={{color: t.text, fontSize: 14, lineHeight: 19, marginTop: 4}}>{p.text}</Text>
            {p.status === 'pending' && <Text style={{color: t.warn, fontSize: 12, marginTop: 4}}>Awaiting judge review</Text>}
            {p.status === 'rewritten' && (
              <>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={open ? 'Hide the original' : 'Show the original'}
                  onPress={() => setOpen(o => !o)}
                  hitSlop={6}>
                  <Text style={{color: t.accent, fontSize: 12, fontWeight: '600', marginTop: 4}}>
                    {open ? 'Edited by judge · hide original' : 'Edited by judge · show original'}
                  </Text>
                </Pressable>
                {open && (
                  <View style={{borderLeftWidth: 2, borderLeftColor: t.line, paddingLeft: 10, marginTop: 4}}>
                    <Text style={{color: t.muted, fontSize: 13, lineHeight: 18}}>{p.original ?? ''}</Text>
                    {!!p.note && <Text style={{color: t.faint, fontSize: 12, marginTop: 4}}>{`Why: ${p.note}`}</Text>}
                  </View>
                )}
              </>
            )}
          </>
        )}
        {!!used && (
          <Text numberOfLines={1} style={{color: p.confirmed ? t.ok : t.muted, fontSize: 12, marginTop: 4}}>
            {used}
          </Text>
        )}
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={p.liked ? `Unlike, ${p.likes} likes` : `Like, ${p.likes} likes`}
        accessibilityState={{selected: p.liked}}
        onPress={() => onLike(p)}
        hitSlop={8}
        style={{width: 44, alignItems: 'center', paddingTop: 2}}>
        <Heart color={p.liked ? t.error : t.faint} fill={p.liked ? t.error : 'transparent'} size={20} strokeWidth={2} />
        <Text numberOfLines={1} style={{color: p.liked ? t.error : t.faint, fontSize: 12, marginTop: 2}}>
          {p.likes}
        </Text>
      </Pressable>
    </View>
  );
});

const when = (ts: string | null) => {
  const s = seconds(ts);
  return s ? new Date(s * 1000).toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) : '';
};

/** A post's uses: who acted on it, how, and whether a judge confirmed it. */
export function PostSheet({post, models, onClose}: {post: Post | null; models: Record<string, string>; onClose: () => void}) {
  const t = useTheme();
  // Keeps showing the post while the sheet slides away, rather than an empty panel.
  const last = useRef<Post | null>(post);
  if (post) last.current = post;
  const p = last.current;
  return (
    <Sheet open={!!post} onClose={onClose} title={p ? `${KIND_NAMES[p.kind]} · ${authorName(p)}` : ''}>
      {p && (
        <View style={{paddingHorizontal: 16, paddingBottom: 12}}>
          <Text style={{color: t.text, fontSize: 15, lineHeight: 21}}>{p.status === 'removed' ? p.original || p.text : p.text}</Text>
          <Text style={{color: t.faint, fontSize: 12, marginTop: 6}}>
            {[`round ${p.round}`, when(p.ts), p.status === 'pending' ? 'awaiting judge review' : p.status === 'visible' ? null : `${p.status} by judge`]
              .filter(Boolean)
              .join(' · ')}
          </Text>
          <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', marginTop: 16, marginBottom: 6}}>
            {p.uses.length ? `Used by ${p.uses.length}` : 'Uses'}
          </Text>
          {p.uses.length === 0 && <Text style={{color: t.faint, fontSize: 13}}>Nobody has used it yet.</Text>}
          {p.uses.map(u => (
            <View key={u.by} style={{paddingVertical: 6}}>
              <View style={{flexDirection: 'row', alignItems: 'center'}}>
                <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '600'}}>
                  {models[u.by] ? `${u.by} (${models[u.by]})` : u.by}
                </Text>
                <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: u.confirmed ? t.ok : t.muted, fontSize: 12, fontWeight: '700'}}>
                  {u.confirmed ? 'Confirmed by judge' : 'Claimed'}
                </Text>
              </View>
              <Text style={{color: t.muted, fontSize: 13, lineHeight: 18, marginTop: 2}}>
                {u.how || (u.claimed ? 'No note on how.' : 'Found by the judge in its diff.')}
              </Text>
            </View>
          ))}
        </View>
      )}
    </Sheet>
  );
}

/** The board's posts with their sheet; a sort is chosen by the screen. */
export function PostList({
  posts,
  models,
  onLike,
  empty,
}: {
  posts: Post[];
  models: Record<string, string>;
  onLike: (p: Post) => void;
  empty: string;
}) {
  const t = useTheme();
  const [open, setOpen] = useState<Post | null>(null);
  const shown = open ? posts.find(p => p.id === open.id) ?? open : null;
  return (
    <View>
      {posts.length === 0 && <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4}}>{empty}</Text>}
      {posts.map(p => (
        <PostCard key={p.id} post={p} onLike={onLike} onOpen={setOpen} />
      ))}
      <PostSheet post={shown} models={models} onClose={() => setOpen(null)} />
    </View>
  );
}
