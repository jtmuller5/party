import React, {memo, useCallback, useEffect, useRef, useState} from 'react';
import {Alert, Pressable, Text, View} from 'react-native';

import {errorText} from '../api/client';
import {Board, BoardCategory, KIND_NAMES, Post, authorName, competitionsApi, confirmedUsers, seconds} from '../api/competitions';
import {Sheet, SheetRow} from '../components/Sheet';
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

export type Sort = 'used' | 'newest';

/** Most used first (confirmed uses by others: the board's signal since the judge finds them
 * itself), a removed post last; ties stay newest first. */
export function sortPosts(posts: Post[], sort: Sort): Post[] {
  if (sort === 'newest') return posts;
  return [...posts]
    .map((p, i) => ({p, i}))
    .sort((a, b) => Number(a.p.status === 'removed') - Number(b.p.status === 'removed') || b.p.confirmed - a.p.confirmed || a.i - b.i)
    .map(x => x.p);
}

/** Posts in one category, or all (null). */
export function filterPosts(posts: Post[], category: string | null): Post[] {
  return category ? posts.filter(p => (p.category || 'universal') === category) : posts;
}

/** The board's one control (2026-12-08, categories): sort and category in one sheet, each
 * category with its posts and how often others used them. */
export function BoardViewSheet({
  open,
  onClose,
  sort,
  onSort,
  category,
  onCategory,
  categories,
}: {
  open: boolean;
  onClose: () => void;
  sort: Sort;
  onSort: (s: Sort) => void;
  category: string | null;
  onCategory: (c: string | null) => void;
  categories: BoardCategory[];
}) {
  const t = useTheme();
  const head = (text: string) => (
    <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, fontWeight: '700', paddingHorizontal: 16, paddingTop: 10, paddingBottom: 2}}>
      {text}
    </Text>
  );
  return (
    <Sheet open={open} onClose={onClose} title="Findings board">
      {head('Sort')}
      <SheetRow label="Most used first" selected={sort === 'used'} onPress={() => onSort('used')} />
      <SheetRow label="Newest first" selected={sort === 'newest'} onPress={() => onSort('newest')} />
      {categories.length > 1 && (
        <>
          {head('Category')}
          <SheetRow label="All categories" selected={category === null} onPress={() => onCategory(null)} />
          {categories.map(c => (
            <SheetRow
              key={c.name}
              label={c.name}
              detail={[c.description, `${c.posts} ${c.posts === 1 ? 'post' : 'posts'} · used ${c.uses} ${c.uses === 1 ? 'time' : 'times'}`]
                .filter(Boolean)
                .join(' · ')}
              selected={category === c.name}
              onPress={() => onCategory(c.name)}
            />
          ))}
        </>
      )}
    </Sheet>
  );
}

function kindColor(t: Theme, kind: Post['kind']) {
  return kind === 'finding' ? t.ok : kind === 'dead_end' ? t.warn : t.review;
}

/** One post: its kind, who and when, the text, and at the right your heart and its uses. */
export const PostCard = memo(function PostCard({post: p, onOpen}: {post: Post; onOpen: (p: Post) => void}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const removed = p.status === 'removed';
  const users = confirmedUsers(p);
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
          {!!p.category && (
            <View style={{flexShrink: 1, borderRadius: 4, borderWidth: 1, borderColor: t.line, paddingHorizontal: 6, paddingVertical: 0}}>
              <Text numberOfLines={1} style={{color: p.filed ? t.text : t.muted, fontSize: 11, fontWeight: '600'}}>
                {p.category}
              </Text>
            </View>
          )}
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
        {/* Used by: the competitors a judge found using it in their diffs. */}
        <View style={{flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6, marginTop: 6}}>
          <Text numberOfLines={1} style={{color: users.length ? t.ok : t.faint, fontSize: 12, fontWeight: users.length ? '700' : '400'}}>
            {`Used by ${users.length}`}
          </Text>
          {users.map(u => (
            <View key={u} style={{borderRadius: 6, backgroundColor: t.surfaceHigh, paddingHorizontal: 6, paddingVertical: 1}}>
              <Text numberOfLines={1} style={{color: t.text, fontSize: 11, fontWeight: '700'}}>
                {u}
              </Text>
            </View>
          ))}
          {p.liked && (
            <Text numberOfLines={1} style={{color: t.faint, fontSize: 11}}>
              liked by you
            </Text>
          )}
        </View>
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
          {(() => {
            const confirmed = p.uses.filter(u => u.confirmed);
            const claimed = p.uses.filter(u => !u.confirmed);
            const heading = (text: string) => (
              <Text style={{color: t.muted, fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase', marginTop: 16, marginBottom: 6}}>
                {text}
              </Text>
            );
            const who = (by: string) => (models[by] ? `${by} (${models[by]})` : by);
            return (
              <>
                {heading(confirmed.length ? `Used by ${confirmed.length}` : 'Used by')}
                {confirmed.length === 0 && <Text style={{color: t.faint, fontSize: 13}}>No judge has found it used yet.</Text>}
                {confirmed.map(u => (
                  <View key={`c-${u.by}`} style={{paddingVertical: 6}}>
                    <View style={{flexDirection: 'row', alignItems: 'center'}}>
                      <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '600'}}>
                        {who(u.by)}
                      </Text>
                      <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: t.ok, fontSize: 12, fontWeight: '700'}}>
                        {u.confirmed_round ?? u.round ? `round ${u.confirmed_round ?? u.round}` : 'confirmed'}
                      </Text>
                    </View>
                    <Text style={{color: t.muted, fontSize: 13, lineHeight: 18, marginTop: 2}}>
                      {u.confirmed_by || u.how || 'Found by the judge in its diff.'}
                    </Text>
                  </View>
                ))}
                {!!p.routed?.length && heading(`Routed to ${p.routed.length}`)}
                {(p.routed ?? []).map(r => (
                  <View key={`r-${r.label}`} style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 4}}>
                    <Text numberOfLines={1} style={{flex: 1, color: t.text, fontSize: 14, fontWeight: '600'}}>
                      {who(r.label)}
                    </Text>
                    <Text numberOfLines={1} style={{flexShrink: 0, marginLeft: 8, color: r.urgent ? t.warn : t.muted, fontSize: 12, fontWeight: '700'}}>
                      {`${r.score.toFixed(2)}${r.urgent ? ' · urgent' : ''}`}
                    </Text>
                  </View>
                ))}
                {claimed.length > 0 && heading('Claimed, not confirmed')}
                {claimed.map(u => (
                  <View key={`u-${u.by}`} style={{paddingVertical: 6}}>
                    <Text numberOfLines={1} style={{color: t.text, fontSize: 14, fontWeight: '600'}}>
                      {who(u.by)}
                    </Text>
                    <Text style={{color: t.muted, fontSize: 13, lineHeight: 18, marginTop: 2}}>{u.how || 'No note on how.'}</Text>
                  </View>
                ))}
              </>
            );
          })()}
        </View>
      )}
    </Sheet>
  );
}

/** The board's posts with their sheet; a sort is chosen by the screen. */
export function PostList({
  posts,
  models,
  empty,
}: {
  posts: Post[];
  models: Record<string, string>;
  /** Kept for callers; likes are no longer shown or made here. */
  onLike?: (p: Post) => void;
  empty: string;
}) {
  const t = useTheme();
  const [open, setOpen] = useState<Post | null>(null);
  const shown = open ? posts.find(p => p.id === open.id) ?? open : null;
  return (
    <View>
      {posts.length === 0 && <Text style={{color: t.faint, fontSize: 13, paddingHorizontal: 4}}>{empty}</Text>}
      {posts.map(p => (
        <PostCard key={p.id} post={p} onOpen={setOpen} />
      ))}
      <PostSheet post={shown} models={models} onClose={() => setOpen(null)} />
    </View>
  );
}
