import React, {useEffect, useState} from 'react';
import {ActivityIndicator, Pressable, ScrollView, Text, TextInput, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {Check, Pencil, Plus, Trash2} from 'lucide-react-native';

import {api, errorText} from '../api/client';
import type {Model} from '../api/types';
import {ChatModel, useModelList} from 'chatkit';
import {Sheet, SheetRow} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Header, IconAction} from '../components/ui';
import {patchLocalSettings, refresh, usePartyData} from '../store';
import {useTheme} from '../theme';
import {SheetHeading} from '../units/sheets';

/** A model's name as a person reads it; an id the server no longer has shows as it is. */
export function modelLabel(models: (Model | ChatModel)[], id: string): string {
  return models.find(m => m.id === id)?.label ?? (id || 'Claude Code default');
}

/**
 * EVERY MODEL A CHAT CAN RUN ON, as the picker shows it: the gateway's list, the same in
 * every app (chatkit's useModelList: Claude, Codex and Gemini on the plans, the local
 * servers, the roles), then the ones added here. Without a gateway, Claude Code's own.
 * The second value names an id the gateway does not list (an older chat's) too.
 */
export function useChoices(): {choices: ChatModel[]; label: (id: string) => string} {
  const d = usePartyData();
  const listed = useModelList(d.gateway || null);
  const shared: ChatModel[] = listed.length
    ? listed
    : d.models.filter(m => m.builtin && m.id).map(m => ({id: m.id, label: m.label, unavailable: m.unavailable, group: m.id.startsWith('gw:') ? 'Local servers' : 'Claude Code'}));
  const choices = [...shared, ...d.models.filter(m => !m.builtin).map(m => ({id: m.id, label: m.label, unavailable: m.unavailable, group: 'Added here'}))];
  const label = (id: string) => modelLabel([...choices, ...d.models], id);
  return {choices, label};
}

const where = (m: Model) => (m.base_url ? `${m.name} · ${m.base_url.replace(/^https?:\/\//, '')}` : `${m.name} · Claude plan`);

/**
 * MODELS: what a chat runs on. Claude Code's own come first, then the ones added here: a
 * server that speaks the Anthropic Messages API (vLLM, LiteLLM, OpenRouter…), or another
 * name for `claude --model`. Tapping a model makes it the default for chats; the pencil
 * edits one of yours.
 */
export default function ModelsScreen() {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const d = usePartyData();
  const [editing, setEditing] = useState<Model | 'new' | null>(null);
  const current = d.settings.chat_model;
  const yours = d.models.filter(m => !m.builtin);
  const {choices, label} = useChoices();
  const groups: {name: string; models: ChatModel[]}[] = [];
  for (const m of choices.filter(c => c.group !== 'Added here')) {
    const g = groups.find(x => x.name === (m.group ?? ''));
    if (g) g.models.push(m);
    else groups.push({name: m.group ?? '', models: [m]});
  }

  const choose = async (id: string) => {
    if (id === current) return;
    patchLocalSettings({chat_model: id});
    try {
      await api.updateSettings({chat_model: id});
    } catch (e) {
      toast(`Not saved: ${errorText(e)}`);
      refresh();
    }
  };

  // One of the shared list's: chosen, not edited here.
  const plain = (m: ChatModel) =>
    row({id: m.id, label: m.label, base_url: '', name: m.id, has_key: false, context: null, max_output: null, builtin: true}, m.unavailable);

  // `unavailable`: why its machine is not serving it now (the gateway says); shown, not chosen.
  const row = (m: Model, unavailable?: string) => (
    <View key={m.id || 'default'} style={{flexDirection: 'row', alignItems: 'center'}}>
      <Pressable
        accessibilityRole="radio"
        accessibilityLabel={`Use ${m.label}`}
        accessibilityState={{selected: m.id === current, disabled: !!unavailable}}
        disabled={!!unavailable}
        onPress={() => choose(m.id)}
        style={({pressed}) => ({flex: 1, flexDirection: 'row', alignItems: 'center', paddingLeft: 16, paddingVertical: 12, backgroundColor: pressed ? t.surfaceHigh : 'transparent'})}>
        <View style={{width: 30}}>{m.id === current && <Check color={t.accent} size={20} strokeWidth={2.25} />}</View>
        <View style={{flex: 1}}>
          <Text numberOfLines={1} style={{color: t.text, fontSize: 16, fontWeight: m.id === current ? '600' : '400'}}>
            {m.label}
          </Text>
          {!m.builtin && (
            <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
              {where(m)}
            </Text>
          )}
          {!!unavailable && (
            <Text numberOfLines={2} style={{color: t.faint, fontSize: 13, marginTop: 2}}>
              {unavailable}
            </Text>
          )}
        </View>
      </Pressable>
      {m.builtin ? (
        <View style={{width: 16}} />
      ) : (
        <Pressable accessibilityRole="button" accessibilityLabel={`Edit ${m.label}`} hitSlop={6} onPress={() => setEditing(m)} style={{padding: 14}}>
          <Pencil color={t.muted} size={18} strokeWidth={2} />
        </Pressable>
      )}
    </View>
  );

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header
        title="Models"
        subtitle={`Chats use ${current ? label(current) : 'Claude Code default'}`}
        actions={<IconAction icon={Plus} label="Add a model" onPress={() => setEditing('new')} />}
      />
      <ScrollView contentContainerStyle={{paddingBottom: 32 + insets.bottom}}>
        {plain({id: '', label: 'Claude Code default'})}
        {groups.map(g => (
          <React.Fragment key={g.name || '-'}>
            {!!g.name && <SheetHeading text={g.name} />}
            {g.models.map(plain)}
          </React.Fragment>
        ))}
        <SheetHeading text="Yours" />
        {yours.map(m => row(m, m.unavailable))}
        {!yours.length && (
          <Text style={{color: t.muted, fontSize: 14, paddingHorizontal: 16, paddingTop: 4}}>
            None yet. Add your own server, or another model name on your Claude plan.
          </Text>
        )}
      </ScrollView>
      <ModelSheet model={editing} onClose={() => setEditing(null)} />
    </View>
  );
}

type Form = {label: string; base_url: string; name: string; api_key: string; context: string; max_output: string};
const BLANK: Form = {label: '', base_url: '', name: '', api_key: '', context: '', max_output: ''};
const tokens = (v: string) => (v.trim() ? Number(v.replace(/[,_\s]/g, '')) : null);

/** Add a model, or change or remove one. Saved with Save: a half-typed address is no use. */
function ModelSheet({model, onClose}: {model: Model | 'new' | null; onClose: () => void}) {
  const t = useTheme();
  const existing = model && model !== 'new' ? model : null;
  const [f, setF] = useState<Form>(BLANK);
  const [busy, setBusy] = useState<'save' | 'test' | null>(null);
  const [note, setNote] = useState<{text: string; error: boolean} | null>(null);
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    if (!model) return;
    setNote(null);
    setRemoving(false);
    setF(
      existing
        ? {label: existing.label, base_url: existing.base_url, name: existing.name, api_key: '', context: existing.context ? String(existing.context) : '', max_output: existing.max_output ? String(existing.max_output) : ''}
        : BLANK,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model]);

  const ready = !!f.label.trim() && !!f.name.trim() && !busy;

  const test = async () => {
    setBusy('test');
    setNote(null);
    try {
      const r = await api.testModel({base_url: f.base_url, name: f.name, api_key: f.api_key, ...(existing ? {id: existing.id} : {})});
      setNote({text: r.ok ? `Works: ${r.detail}` : r.detail, error: !r.ok});
    } catch (e) {
      setNote({text: errorText(e), error: true});
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    setBusy('save');
    setNote(null);
    const body = {label: f.label, base_url: f.base_url, name: f.name, context: tokens(f.context), max_output: tokens(f.max_output)};
    try {
      // An untouched key field keeps the saved key.
      if (existing) await api.updateModel(existing.id, {...body, ...(f.api_key ? {api_key: f.api_key} : {})});
      else await api.addModel({...body, api_key: f.api_key});
      await refresh();
      onClose();
    } catch (e) {
      setNote({text: errorText(e), error: true});
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!existing) return;
    if (!removing) {
      setRemoving(true);
      return;
    }
    try {
      await api.deleteModel(existing.id);
      await refresh();
      onClose();
    } catch (e) {
      setNote({text: errorText(e), error: true});
    }
  };

  const field = (key: keyof Form, label: string, placeholder: string, help?: string, opts: {secret?: boolean; numeric?: boolean; url?: boolean} = {}) => (
    <View style={{paddingHorizontal: 16, paddingTop: 10}}>
      <Text style={{color: t.muted, fontSize: 13, marginBottom: 4}}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        value={f[key]}
        onChangeText={v => setF(x => ({...x, [key]: v}))}
        placeholder={placeholder}
        placeholderTextColor={t.faint}
        autoCapitalize={key === 'label' ? 'sentences' : 'none'}
        autoCorrect={false}
        secureTextEntry={opts.secret}
        keyboardType={opts.numeric ? 'number-pad' : opts.url ? 'url' : 'default'}
        style={{color: t.text, borderWidth: 1, borderColor: t.line, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 9, fontSize: 15, backgroundColor: t.surface}}
      />
      {!!help && <Text style={{color: t.faint, fontSize: 12, marginTop: 3}}>{help}</Text>}
    </View>
  );

  const button = (label: string, onPress: () => void, primary: boolean, spinning: boolean) => (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      disabled={!ready}
      onPress={onPress}
      style={{flexDirection: 'row', alignItems: 'center', marginLeft: 10, borderRadius: 20, paddingHorizontal: 20, paddingVertical: 10, opacity: ready || spinning ? 1 : 0.4, backgroundColor: primary ? t.accent : 'transparent', borderWidth: primary ? 0 : 1, borderColor: t.line}}>
      {spinning && <ActivityIndicator size="small" color={primary ? t.onAccent : t.accent} style={{marginRight: 8}} />}
      <Text numberOfLines={1} style={{color: primary ? t.onAccent : t.text, fontWeight: '700', fontSize: 15}}>
        {label}
      </Text>
    </Pressable>
  );

  return (
    <Sheet open={!!model} onClose={onClose} title={existing ? 'Edit model' : 'Add a model'}>
      {field('label', 'Name', 'Local Qwen')}
      {field('base_url', 'Server address', 'http://192.168.1.20:8000', 'Must speak the Anthropic Messages API. Empty: your Claude plan.', {url: true})}
      {field('name', 'Model', f.base_url.trim() ? 'As the server names it' : 'A name claude --model accepts')}
      {!!f.base_url.trim() && (
        <>
          {field('api_key', 'API key', existing?.has_key ? 'Saved. Type to replace it' : 'Only if the server wants one', undefined, {secret: true})}
          {field('context', 'Context window (tokens)', 'Claude Code decides', undefined, {numeric: true})}
          {field('max_output', 'Longest reply (tokens)', 'Claude Code decides', undefined, {numeric: true})}
        </>
      )}
      {!!note && (
        <Text style={{color: note.error ? t.error : t.ok, paddingHorizontal: 16, paddingTop: 10}}>{note.text}</Text>
      )}
      <View style={{flexDirection: 'row', justifyContent: 'flex-end', paddingHorizontal: 16, paddingTop: 14, paddingBottom: 6}}>
        {!!f.base_url.trim() && button('Test', test, false, busy === 'test')}
        {button('Save', save, true, busy === 'save')}
      </View>
      {existing && (
        <>
          <View style={{height: 12}} />
          <SheetRow
            icon={Trash2}
            danger
            label={removing ? 'Tap again to remove it' : 'Remove this model'}
            detail={removing ? undefined : 'Chats set to it will ask for another.'}
            onPress={remove}
          />
        </>
      )}
    </Sheet>
  );
}
