/** The wire: a bearer token on every call, the server's own words on a refusal. */
import {api, errorText, normaliseUrl, saveConnection} from '../src/api/client';
import type {Project} from '../src/api/types';
import {applyFilter, cleanFilter, DEFAULT_FILTER, unitExp, unitHp, unitLevel, unitMp} from '../src/units/stats';

test('calls carry the token, and a refusal reads as its detail', async () => {
  const calls: {url: string; init: any}[] = [];
  (globalThis as any).fetch = jest.fn(async (url: string, init: any) => {
    calls.push({url, init});
    if (url.endsWith('/projects')) return {ok: false, status: 400, text: async () => JSON.stringify({detail: 'path does not exist'})};
    return {ok: true, status: 200, text: async () => JSON.stringify({agents: [{session_id: 's'}]})};
  });
  await saveConnection({url: normaliseUrl('10.0.0.5:8140/'), token: 'tok', demo: false});
  expect(await api.agents()).toEqual([{session_id: 's'}]);
  expect(calls[0].url).toBe('http://10.0.0.5:8140/agents');
  expect(calls[0].init.headers.Authorization).toBe('Bearer tok');
  await expect(api.createProject({name: 'x', path: '/nope'})).rejects.toThrow('path does not exist');
  expect(JSON.parse(calls[1].init.body)).toEqual({name: 'x', path: '/nope'});
  expect(errorText(new Error('Network request failed'))).toBe('Cannot reach the server');
});

const proj = (id: string, extra: Partial<Project> = {}): Project => ({
  id, name: id, path: `/p/${id}`, machine: 'm', kind: 'app', color: '', pinned: false, archived: false,
  created_at: 0, updated_at: 0, last_active: 0, chats: 0, busy: false, look: null, ...extra,
});

test('Lv, HP, MP and the default sort', () => {
  const now = 1_800_000_000;
  expect(unitLevel(proj('a'))).toBe(1);
  expect(unitLevel({...proj('a'), chats: 40, level: 7})).toBe(7);
  expect(unitExp(proj('a'))).toBeNull();
  expect(unitExp({...proj('a'), level: 3, xp: 26, xp_level: 16, xp_next: 36})).toBe(50);
  expect(unitLevel(proj('a', {chats: 140}))).toBe(140);
  expect(unitHp(proj('a', {last_active: now}), now)).toBe(100);
  expect(unitHp(proj('a', {last_active: now - 30 * 86400}), now)).toBe(50);
  expect(unitHp(proj('a', {last_active: now - 90 * 86400}), now)).toBe(0);
  expect(unitMp(proj('a', {requests_open: 3}))).toEqual({value: 3, max: 10});
  expect(unitMp(proj('a', {requests_open: 14}))).toEqual({value: 14, max: 14});
  const ps = [proj('a', {last_active: 9}), proj('b', {last_active: 5, busy: true}), proj('c', {requests_open: 2, last_active: 1})];
  expect(applyFilter(DEFAULT_FILTER, ps).map(p => p.id)).toEqual(['a', 'b', 'c']); // A to Z (2026-12-18)
  expect(applyFilter({...DEFAULT_FILTER, sort: 'needsYou'}, ps).map(p => p.id)).toEqual(['c', 'a', 'b']);
  expect(applyFilter({...DEFAULT_FILTER, needsYouOnly: true}, ps).map(p => p.id)).toEqual(['c']);
  expect(applyFilter({...DEFAULT_FILTER, workingOnly: true}, ps).map(p => p.id)).toEqual(['b']);
  // A session waiting with no request file still counts as needing you.
  expect(applyFilter({...DEFAULT_FILTER, needsYouOnly: true}, [...ps, proj('d', {needs_you: true})]).map(p => p.id)).toEqual(['c', 'd']);
  // A filter saved by an older build reads back as a valid one.
  expect(cleanFilter({sort: 'recentAgents', withAgentsOnly: true} as any)).toEqual(DEFAULT_FILTER);
});
