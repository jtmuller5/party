import React, {useState} from 'react';
import {ActivityIndicator, Pressable, ScrollView, Text, TextInput, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {Bell, BatteryCharging, ChevronRight, Cpu, LayoutGrid, LogOut, Plus, RefreshCw, Star} from 'lucide-react-native';

import {api, Connection, errorText, normaliseUrl, saveConnection, useConnection} from '../api/client';
import {Sheet, SheetRow} from '../components/Sheet';
import {toast} from '../components/Toast';
import {Header} from '../components/ui';
import {useNav} from '../nav';
import {useNotifyState} from '../notifications';
import {updater} from '../selfUpdate';
import ModelsScreen, {useChoices} from './ModelsScreen';
import {patchLocalSettings, refresh, resetData, usePartyData} from '../store';
import {useTheme} from '../theme';
import {SheetHeading} from '../units/sheets';
import {hasWidget, pinWidget} from '../widget';

export const APP_VERSION = '0.1.0';

/**
 * The server's address and token, as a form: Connect checks `/health` with them before
 * keeping them, so a typo says so here instead of on every screen after.
 */
export function ConnectionForm({initial, onConnected, cta = 'Connect'}: {initial?: Connection | null; onConnected?: () => void; cta?: string}) {
  const t = useTheme();
  const [url, setUrl] = useState(initial && !initial.demo ? initial.url : '');
  const [token, setToken] = useState(initial && !initial.demo ? initial.token : '');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{text: string; error: boolean} | null>(null);

  const connect = async () => {
    const c: Connection = {url: normaliseUrl(url), token: token.trim(), demo: false};
    setBusy(true);
    setNote(null);
    try {
      const h = await api.health(c);
      // /health is open; a cheap authed call proves the token too.
      await saveConnection(c);
      try {
        await api.settings();
      } catch (e) {
        await saveConnection(initial ?? null);
        throw e;
      }
      setNote({text: `Connected to ${h.name || 'Party'} ${h.version ? `(v${h.version})` : ''}`.trim(), error: false});
      resetData();
      refresh();
      onConnected?.();
    } catch (e) {
      setNote({text: errorText(e), error: true});
    } finally {
      setBusy(false);
    }
  };

  const input = (label: string, value: string, set: (v: string) => void, placeholder: string, secret = false) => (
    <View style={{paddingHorizontal: 16, paddingTop: 10}}>
      <Text style={{color: t.muted, fontSize: 13, marginBottom: 4}}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        value={value}
        onChangeText={set}
        placeholder={placeholder}
        placeholderTextColor={t.faint}
        autoCapitalize="none"
        autoCorrect={false}
        secureTextEntry={secret}
        keyboardType={secret ? 'default' : 'url'}
        style={{color: t.text, borderWidth: 1, borderColor: t.line, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 9, fontSize: 15, backgroundColor: t.surface}}
      />
    </View>
  );

  return (
    <View>
      {input('Server address', url, setUrl, 'http://192.168.1.20:8140')}
      {input('Token', token, setToken, 'From the server config', true)}
      {!!note && (
        <Text style={{color: note.error ? t.error : t.ok, paddingHorizontal: 16, paddingTop: 8}}>{note.text}</Text>
      )}
      <View style={{flexDirection: 'row', justifyContent: 'flex-end', alignItems: 'center', paddingHorizontal: 16, paddingTop: 12}}>
        {busy && <ActivityIndicator color={t.accent} style={{marginRight: 12}} />}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={cta}
          disabled={busy || !url.trim()}
          onPress={connect}
          style={{backgroundColor: t.accent, borderRadius: 20, paddingHorizontal: 22, paddingVertical: 10, opacity: busy || !url.trim() ? 0.4 : 1}}>
          <Text style={{color: t.onAccent, fontWeight: '700', fontSize: 15}}>{cta}</Text>
        </Pressable>
      </View>
    </View>
  );
}

/**
 * SETTINGS: the server (address and token), what the server keeps (the default
 * project, the chat model and the user's own models), projects (add one, the archived ones), and forgetting the
 * server, set apart at the bottom.
 */
export default function SettingsScreen({bottom}: {/** The safe area to keep clear, where no tab bar does. */ bottom?: number} = {}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const conn = useConnection();
  const d = usePartyData();
  const {label: chatLabel} = useChoices();
  const nav = useNav();
  const update = updater.useUpdate();
  const notify = useNotifyState();
  const updateDetail = conn?.demo
    ? 'Not in demo mode'
    : update.status === 'available'
    ? update.latest?.notes || 'Downloads it and installs it'
    : update.status === 'current'
    ? update.latest
      ? 'This is the newest build'
      : 'The server has no builds published'
    : update.status === 'error'
    ? update.error ?? undefined
    : undefined;
  const [pickingDefault, setPickingDefault] = useState(false);
  const [forget, setForget] = useState(false);

  const saveSetting = async (patch: {default_project?: string; chat_model?: string}) => {
    patchLocalSettings(patch);
    try {
      await api.updateSettings(patch);
      toast('Saved');
    } catch (e) {
      toast(`Not saved: ${errorText(e)}`);
      refresh();
    }
  };

  const defaultProject = d.projects.find(p => p.id === d.settings.default_project);

  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <Header title="Settings" subtitle={conn?.demo ? 'Demo mode' : conn?.url} />
      <ScrollView contentContainerStyle={{paddingBottom: 32 + (bottom ?? insets.bottom)}} keyboardShouldPersistTaps="handled">
        <SheetHeading text="Server" />
        {/* No demo switch here (2026-12-03). The demo is reached from the first screen
            only; in it, this form connects to a real server. */}
        <ConnectionForm key={conn?.url ?? 'none'} initial={conn} cta="Save and test" />

        <SheetHeading text="Chats" />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Default project"
          onPress={() => setPickingDefault(true)}
          style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 12}}>
          <Star size={20} color={t.muted} />
          <View style={{flex: 1, marginLeft: 14}}>
            <Text style={{color: t.text, fontSize: 16}}>Default project</Text>
            <Text numberOfLines={1} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
              {defaultProject ? `New chat opens in ${defaultProject.name}` : 'None: New chat asks where'}
            </Text>
          </View>
          <ChevronRight size={18} color={t.faint} />
        </Pressable>
        <SheetRow
          icon={Cpu}
          label="Chat model"
          detail={`${d.settings.chat_model ? chatLabel(d.settings.chat_model) : 'Claude Code default'}. Every model on your plans and servers.`}
          onPress={() => nav.push('models', () => <ModelsScreen />)}
        />

        {notify && !conn?.demo && (
          <>
            <SheetHeading text="Notifications" />
            <SheetRow
              icon={Bell}
              label={notify.allowed ? 'Notifications on this phone' : 'Turn on notifications'}
              detail={notify.allowed ? 'A party that stops, questions, finished steps. Pick which ones make a sound.' : 'Android blocks them now, so a party can stop without you hearing of it.'}
              onPress={notify.openSettings}
            />
            <SheetRow
              icon={BatteryCharging}
              label={notify.awake ? 'Runs while the phone sleeps' : 'Let it run while the phone sleeps'}
              detail={notify.awake ? 'They arrive at once.' : 'Without this they can arrive late.'}
              onPress={notify.askAwake}
            />
          </>
        )}

        {hasWidget() && (
          <>
            <SheetHeading text="Home screen widgets" />
            {(
              [
                ['projects', LayoutGrid, 'Add the projects widget', "Every project's icon. Tap one to send it a message."],
                ['new', Plus, 'Add the New app widget', 'Say what app you want. An agent builds it and sends it here.'],
              ] as const
            ).map(([which, icon, label, detail]) => (
              <SheetRow
                key={which}
                icon={icon}
                label={label}
                detail={detail}
                disabled={!!conn?.demo}
                onPress={async () => {
                  if (!(await pinWidget(which))) toast('Add it from your home screen: long-press, Widgets, Party');
                }}
              />
            ))}
          </>
        )}

        <SheetHeading text="About" />
        <Text style={{color: t.muted, paddingHorizontal: 16}}>
          {`Party ${update.version || APP_VERSION}${update.installed ? ` · build ${update.installed}` : ''} · open source (MIT)`}
        </Text>
        <SheetRow
          icon={RefreshCw}
          label={
            update.status === 'checking'
              ? 'Checking…'
              : update.status === 'available'
              ? `Update to build ${update.latest?.build}`
              : update.status === 'downloading'
              ? `Downloading${update.progress != null ? ` ${Math.round(update.progress * 100)}%` : '…'}`
              : 'Check for updates'
          }
          detail={updateDetail}
          disabled={update.status === 'checking' || update.status === 'downloading' || !!conn?.demo}
          onPress={() => (update.status === 'available' ? updater.install() : updater.check(true))}
        />

        <View style={{height: 24}} />
        <SheetRow
          icon={LogOut}
          danger
          label={forget ? 'Tap again to forget this server' : 'Forget this server'}
          detail={forget ? undefined : 'Back to the first screen. The server keeps everything.'}
          onPress={async () => {
            if (!forget) {
              setForget(true);
              return;
            }
            await saveConnection(null);
            resetData();
          }}
        />
      </ScrollView>
      <Sheet open={pickingDefault} onClose={() => setPickingDefault(false)} title="Default project">
        <SheetRow
          label="None"
          detail="New chat asks where"
          selected={!d.settings.default_project}
          onPress={() => {
            setPickingDefault(false);
            saveSetting({default_project: ''});
          }}
        />
        {d.projects.map(p => (
          <SheetRow
            key={p.id}
            label={p.name}
            selected={p.id === d.settings.default_project}
            onPress={() => {
              setPickingDefault(false);
              saveSetting({default_project: p.id});
            }}
          />
        ))}
      </Sheet>
    </View>
  );
}
