import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Pressable, Text, View} from 'react-native';
import {ModelLogo, modelMaker} from 'chatkit';
import {PartyPopper, Bot, Code, Cpu, Crown, LucideIcon, Search, ShieldCheck, TestTubeDiagonal, User} from 'lucide-react-native';

import {AuthorRole, CheckState, checkText, ModelKey, MODEL_KEYS, canCheck, Party, tooSmall, PartyAgent, PartyModels, PartyPools} from '../api/parties';
import {Connection, currentConnection, errorText} from '../api/client';
import {Heading, Note, Select, SelectMany} from '../loops/loop/form';
import {modelOptions, useModels} from '../loops/loop/store';
import {usePartyData} from '../store';
import {Theme, useTheme} from '../theme';
import {Portrait} from './Figure';
import {Look, lookFrom} from './look';

/** Shared by the party screens: polling, who is who, and the models of the pools. */

/** [change] with a pick of ModelFields in it, as the server takes it. */
export const withModels = (change: {models: Partial<PartyModels>; pools: PartyPools}, key: ModelKey, ids: string[]) =>
  key === 'coordinator' || key === 'checker' ? {...change, models: {...change.models, [key]: ids[0]}} : {...change, pools: {...change.pools, [key]: ids}};

/** The name of the model an agent runs on; '' for the one chats use. */
export function useModelName(): (id: string | undefined) => string {
  const known = useModels();
  return id => (id ? known?.find(m => m.id === id)?.label ?? id.replace(/^gw:/, '') : '');
}

/** [now], with every part that is the same as in [was] being that very part. So what did not
 * change is not drawn again: not a post (they are memo), and with nothing new, not the page. */
export function keepSame<T>(was: unknown, now: T): T {
  if (Object.is(was, now)) return now;
  if (!was || !now || typeof was !== 'object' || typeof now !== 'object' || Array.isArray(was) !== Array.isArray(now)) return now;
  const a = was as Record<string, unknown>;
  const b = now as Record<string, unknown>;
  // A new post at the front moves the others along: they are found again by their id.
  const byId = Array.isArray(was) ? new Map(was.map(x => [x?.id, x])) : null;
  const keys = Object.keys(b);
  const out: any = Array.isArray(now) ? [] : {};
  let same = Object.keys(a).length === keys.length;
  for (const k of keys) {
    const id = byId && (b[k] as any)?.id;
    out[k] = keepSame(id !== null && id !== undefined ? byId!.get(id) : a[k], b[k]);
    same = same && k in a && Object.is(out[k], a[k]);
  }
  return same ? (was as T) : out;
}

/** Draws again every half minute, for the "2m" and "3h" on the page. */
export function useMinutes(): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setN(x => x + 1), 30000);
    return () => clearInterval(timer);
  }, []);
  return n;
}

/** What each page last showed, by its key, while the app runs: it is there again at once. */
const shownBefore = new Map<string, {of: Connection | null; data: unknown}>();
export const forgetShown = () => shownBefore.clear();

/**
 * Reads [get] now and every [ms] while mounted. What was read stays when a read fails. With a
 * [key], a page opened again starts from what it last showed.
 *
 * On a slow line an answer can take longer than [ms]. So a tick waits for the read before it,
 * and an answer is dropped only for one asked for LATER that is already here: until 2026-12-27
 * each tick threw away the read under way, and a party never loaded.
 */
export function usePolled<T>(get: () => Promise<T>, ms: number, key?: string) {
  const [data, setData] = useState<T | null>(() => {
    const had = key ? shownBefore.get(key) : undefined;
    return had && had.of === currentConnection() ? (had.data as T) : null;
  });
  const [error, setError] = useState('');
  const live = useRef(true);
  const asked = useRef(0);
  const answered = useRef(0);
  const under = useRef(0);
  const load = useCallback(async () => {
    const mine = ++asked.current;
    under.current++;
    try {
      const got = await get();
      if (!live.current || mine < answered.current) return;
      answered.current = mine;
      setData(was => keepSame(was, got));
      setError('');
    } catch (e) {
      if (live.current && mine === asked.current) setError(errorText(e));
    } finally {
      under.current--;
    }
  }, [get]);
  const put = useCallback((v: T) => {
    answered.current = ++asked.current;
    setData(v);
  }, []);
  useEffect(() => {
    if (key && data !== null) shownBefore.set(key, {of: currentConnection(), data});
  }, [key, data]);
  useEffect(() => {
    live.current = true;
    load();
    const timer = setInterval(() => under.current || load(), ms);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [load, ms]);
  return {data, error, load, put};
}

export const ICONS: Record<AuthorRole, LucideIcon> = {
  coordinator: Crown,
  engineer: Code,
  researcher: Search,
  verifier: TestTubeDiagonal,
  checker: ShieldCheck,
  user: User,
  party: PartyPopper,
};

export function roleColor(t: Theme, role: AuthorRole): string {
  if (role === 'user') return t.ok;
  if (role === 'checker') return t.review;
  if (role === 'coordinator') return t.warn;
  return t.accent;
}

/** The look of a party's agent that is one of yours; undefined for the others. */
export const lookOf = (a?: Pick<PartyAgent, 'roster_id' | 'look'>) => (a?.roster_id ? lookFrom(a.roster_id, a.look) : undefined);

/** What an agent runs on ('' is what chats use); undefined before it has started. */
export const runsOn = (a?: PartyAgent) => (a?.chat_id ? a.runs_on ?? a.model ?? '' : undefined);
export const leadRunsOn = (p: Party) => p.coordinator_runs_on ?? p.models.coordinator ?? '';

/** The mark of a model's maker, at the bottom right of a face; a chip for a maker that is not known. */
function ModelBadge({model, size}: {model: string; size: number}) {
  const t = useTheme();
  const known = useModels();
  const {settings} = usePartyData();
  const id = model || settings.chat_model;
  const it = {id, label: known?.find(m => m.id === id)?.label ?? id};
  const mark = Math.round(size * 0.7);
  return (
    <View
      importantForAccessibility="no-hide-descendants"
      accessibilityElementsHidden
      style={{position: 'absolute', right: -3, bottom: -3, width: size, height: size, borderRadius: size / 2, alignItems: 'center', justifyContent: 'center', backgroundColor: t.bg, borderWidth: 1, borderColor: t.line}}>
      {modelMaker(it) ? <ModelLogo model={it} size={mark} /> : <Cpu color={t.muted} size={mark} />}
    </View>
  );
}

/**
 * Who wrote it, in a circle: their role's icon, or the face of one of your own agents. With
 * [model] ('' is what chats use) the mark of what they run on sits at the bottom right.
 */
export function RoleFace({role, look, size = 32, model, dim}: {role: AuthorRole; look?: Look; size?: number; model?: string; /** The face, not the mark: what is under that would show through. */ dim?: boolean}) {
  const plain = look ? <Portrait look={look} size={size} /> : <RoleIcon role={role} size={size} />;
  const face = dim ? <View style={{opacity: 0.6}}>{plain}</View> : plain;
  if (model === undefined) return face;
  return (
    <View style={{width: size, height: size}}>
      {face}
      <ModelBadge model={model} size={Math.max(14, Math.round(size * 0.42))} />
    </View>
  );
}

function RoleIcon({role, size}: {role: AuthorRole; size: number}) {
  const t = useTheme();
  const Icon = ICONS[role] ?? Bot;
  return (
    <View style={{width: size, height: size, borderRadius: size / 2, alignItems: 'center', justifyContent: 'center', backgroundColor: t.surfaceHigh}}>
      <Icon color={roleColor(t, role)} size={Math.round(size * 0.55)} strokeWidth={2.25} />
    </View>
  );
}

export function checkColor(t: Theme, s: CheckState | undefined): string {
  return s === 'ok' ? t.ok : s === 'flag' ? t.error : t.warn;
}

/** The checker's word as a small tag; nothing before its first check. */
export function CheckTag({state}: {state?: CheckState}) {
  const t = useTheme();
  const text = checkText(state);
  if (!text) return null;
  return (
    <Text numberOfLines={1} style={{color: checkColor(t, state), fontSize: 12, fontWeight: '700', flexShrink: 0, marginLeft: 8}}>
      {text}
    </Text>
  );
}

export function partyColor(t: Theme, p: Party): string {
  if (p.questions > 0 || p.status === 'stalled') return t.warn;
  if (p.status === 'running') return t.accent;
  if (p.status === 'done') return t.ok;
  return t.faint;
}

/** Why a model has no room for an agent's work, '' when it has. No id is what chats run on. */
export function useTooSmall(): (id: string) => string {
  const known = useModels();
  const {settings} = usePartyData();
  return id => tooSmall(known?.find(m => m.id === (id || settings.chat_model))?.context);
}

/** The models to choose from. What is picked [now] stays listed even when it is off; one that is too small says so. */
export function useModelChoices() {
  const known = useModels();
  const small = useTooSmall();
  return (now: string[]) =>
    [...modelOptions(known, ''), ...now.flatMap(id => modelOptions(known, id).filter(o => o.value === id))]
      .filter((o, i, all) => all.findIndex(x => x.value === o.value) === i)
      .map(o => (small(o.value) ? {...o, detail: small(o.value), disabled: true} : o));
}

/** One model for the coordinator and one for each pool of agents. */
export function ModelFields({models, pools = {}, onChange}: {models: PartyModels; pools?: PartyPools; onChange: (key: ModelKey, ids: string[]) => void}) {
  const t = useTheme();
  const choices = useModelChoices();
  const small = useTooSmall();
  return (
    <>
      <Heading text="Models" />
      {MODEL_KEYS.map(({key, label}) => {
        const several = key !== 'coordinator' && key !== 'checker';
        const now = (several && pools[key]) || [models[key] ?? ''];
        const options = choices(now);
        const wrong = now.find(small);
        return (
          <View key={key} style={{marginBottom: 12}}>
            {several ? (
              <SelectMany label={label} title={`Models for ${label.toLowerCase()}`} note="Pick several and the coordinator chooses one for each agent." values={now} options={options} onChange={ids => onChange(key, ids.filter(id => !small(id)))} />
            ) : (
              <Select label={label} title={`Model for ${label.toLowerCase()}`} value={now[0]} options={options.filter(o => key !== 'checker' || canCheck(o.value))} onChange={m => onChange(key, [m])} />
            )}
            {wrong !== undefined && <Text style={{color: t.warn, fontSize: 13, lineHeight: 18, marginTop: 4}}>{`${small(wrong)}. Pick another.`}</Text>}
          </View>
        );
      })}
      <Note text="Every agent gets a checker, which reads its work and flags what does not make sense." />
    </>
  );
}

/** The one FAB of a screen. */
export function Fab({icon: Icon, label, onPress, bottom = 16}: {icon: LucideIcon; label: string; onPress: () => void; bottom?: number}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={{position: 'absolute', right: 16, bottom, flexDirection: 'row', alignItems: 'center', backgroundColor: t.accent, borderRadius: 16, paddingHorizontal: 18, paddingVertical: 14, elevation: 4}}>
      <Icon color={t.onAccent} size={20} />
      <Text numberOfLines={1} style={{color: t.onAccent, fontWeight: '700', marginLeft: 8, fontSize: 15}}>
        {label}
      </Text>
    </Pressable>
  );
}
