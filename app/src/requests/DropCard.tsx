import React, {useState} from 'react';
import {ActivityIndicator, Pressable, Text, TextInput, View} from 'react-native';
import Clipboard from '@react-native-clipboard/clipboard';
import {ClipboardPaste, Eye, EyeOff, FileUp, KeyRound} from 'lucide-react-native';
import {isCancel, pickOne} from '../files';

import {api, errorText, type PickedFile} from '../api/client';
import type {Drop} from '../api/types';
import {toast} from '../components/Toast';
import {Md} from '../components/ui';
import {useTheme} from '../theme';
import {ago} from '../units/stats';
import {act, CardFrame} from './Sections';

/** The server's own limit for a file drop (server/party_server/drops.py FILE_MAX). */
export const FILE_MAX = 25 * 1024 * 1024;

/** "/home/me/.config/x" as "~/.config/x". */
export const shortPath = (p: string) => p.replace(/^\/(home|Users)\/[^/]+/, '~');

export function sizeText(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/**
 * What the hint promises, checked as you paste: "JSON" must parse, "starts with sk-" must
 * start so. A warning only; the agent may know better.
 */
export function hintWarning(hint: string | undefined, value: string): string | null {
  const v = value.trim();
  if (!hint || !v) return null;
  if (/\bjson\b/i.test(hint)) {
    try {
      JSON.parse(v);
    } catch {
      return 'This is not valid JSON';
    }
  }
  const m = /starts with\s+[`"']?([^\s`"']+)/i.exec(hint);
  if (m && !v.startsWith(m[1])) return `This does not start with ${m[1]}`;
  return null;
}

/**
 * A DROP: a session needs a secret or a file from you, written on the server's machine.
 * Text drops take an obscured paste (no suggestions, no autofill learning; cleared after
 * Send, and the clipboard too if it still holds the value); file drops take a picked file,
 * uploaded with progress. Nothing typed here is kept anywhere but this card's state.
 */
export function DropCard({drop, onChanged}: {drop: Drop; onChanged: () => void}) {
  const t = useTheme();
  const [value, setValue] = useState('');
  const [shown, setShown] = useState(false);
  const [file, setFile] = useState<PickedFile | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const sending = progress !== null;
  const text = drop.kind === 'text';
  const warning = text ? hintWarning(drop.hint, value) : null;
  const tooBig = !!file?.size && file.size > FILE_MAX;
  const canSend = !sending && (text ? !!value.trim() : !!file && !tooBig);

  const paste = async () => {
    try {
      const s = await Clipboard.getString();
      if (s) setValue(s);
      else toast('The clipboard is empty');
    } catch {
      toast('Could not read the clipboard');
    }
  };

  const choose = async () => {
    try {
      const res = await pickOne!();
      setFile({uri: res.uri, name: res.name ?? 'file', type: res.type, size: res.size});
      setError(null);
    } catch (e) {
      if (isCancel(e)) return;
      setError(errorText(e));
    }
  };

  const send = async () => {
    if (!canSend) return;
    setError(null);
    setProgress(0);
    try {
      const sent = value;
      const out = text ? await api.deliverText(drop.id, value) : await api.deliverFile(drop.id, file!, setProgress);
      setValue('');
      setFile(null);
      if (text) {
        try {
          if ((await Clipboard.getString()) === sent) Clipboard.setString('');
        } catch {}
      }
      toast(`Saved to ${shortPath(out.dest)}${out.size != null ? ` (${sizeText(out.size)})` : ''}`);
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setProgress(null);
    }
  };

  const asked = ago(drop.created_at);
  const subtitle = shortPath(drop.dest);
  return (
    <CardFrame
      icon={text ? KeyRound : FileUp}
      title={drop.label}
      subtitle={subtitle}
      onDismiss={() => act(() => api.dismissDrop(drop.id), onChanged, 'Not dismissed')}>
      {!!drop.note && <Md text={drop.note} small />}
      <Text numberOfLines={2} style={{color: t.muted, fontSize: 12, marginTop: 4}}>
        {[drop.hint ? `Expected: ${drop.hint}` : null, drop.overwrite ? 'Replaces the file there' : null, asked ? `asked ${asked === 'now' ? 'just now' : `${asked} ago`}` : null]
          .filter(Boolean)
          .join(' · ')}
      </Text>
      {text ? (
        <View style={{flexDirection: 'row', alignItems: 'center', marginTop: 8}}>
          <TextInput
            accessibilityLabel={`Value for ${drop.label}`}
            value={value}
            onChangeText={setValue}
            placeholder="Paste it here"
            placeholderTextColor={t.faint}
            secureTextEntry={!shown}
            keyboardType={shown ? 'visible-password' : 'default'}
            autoCorrect={false}
            autoCapitalize="none"
            autoComplete="off"
            spellCheck={false}
            importantForAutofill="no"
            textContentType="none"
            editable={!sending}
            style={{
              flex: 1,
              minWidth: 0,
              color: t.text,
              fontFamily: 'monospace',
              borderWidth: 1,
              borderColor: warning ? t.warn : t.line,
              borderRadius: 8,
              paddingHorizontal: 10,
              paddingVertical: 8,
            }}
          />
          <Pressable accessibilityRole="button" accessibilityLabel="Paste" onPress={paste} style={{padding: 8}}>
            <ClipboardPaste size={20} color={t.muted} />
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={shown ? 'Hide' : 'Show'}
            onPress={() => setShown(!shown)}
            style={{padding: 8}}>
            {shown ? <EyeOff size={20} color={t.muted} /> : <Eye size={20} color={t.muted} />}
          </Pressable>
        </View>
      ) : !pickOne ? (
        <Text style={{color: t.muted, fontSize: 13, marginTop: 8}}>Send this file from the phone: the Mac app has no file picker yet.</Text>
      ) : (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Choose file"
          disabled={sending}
          onPress={choose}
          style={{flexDirection: 'row', alignItems: 'center', marginTop: 8, borderWidth: 1, borderColor: tooBig ? t.error : t.line, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 9}}>
          <FileUp size={18} color={t.accent} />
          <Text numberOfLines={1} style={{flex: 1, marginLeft: 8, color: file ? t.text : t.accent, fontWeight: file ? '400' : '700'}}>
            {file ? `${file.name}${file.size ? ` · ${sizeText(file.size)}` : ''}` : 'Choose file'}
          </Text>
        </Pressable>
      )}
      {!!(warning || tooBig || error) && (
        <Text numberOfLines={3} style={{color: error || tooBig ? t.error : t.warn, fontSize: 12, marginTop: 4}}>
          {error ?? (tooBig ? `Too big: the limit is ${sizeText(FILE_MAX)}` : warning)}
        </Text>
      )}
      {sending && !text && (
        <View accessibilityLabel="Upload progress" style={{height: 4, borderRadius: 2, backgroundColor: t.surfaceHigh, marginTop: 8, overflow: 'hidden'}}>
          <View style={{width: `${Math.round((progress ?? 0) * 100)}%`, height: 4, backgroundColor: t.accent}} />
        </View>
      )}
      <View style={{flexDirection: 'row', justifyContent: 'flex-end', marginTop: 8}}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Send ${drop.label}`}
          accessibilityState={{disabled: !canSend}}
          disabled={!canSend}
          onPress={send}
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            backgroundColor: canSend ? t.accent : t.surfaceHigh,
            borderRadius: 16,
            paddingHorizontal: 18,
            paddingVertical: 7,
          }}>
          {sending && <ActivityIndicator size="small" color={t.onAccent} style={{marginRight: 6}} />}
          <Text numberOfLines={1} style={{color: canSend ? t.onAccent : t.faint, fontWeight: '700'}}>
            {sending && !text && progress ? `${Math.round(progress * 100)}%` : 'Send'}
          </Text>
        </Pressable>
      </View>
    </CardFrame>
  );
}
