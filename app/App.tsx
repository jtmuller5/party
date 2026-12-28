import React, {useEffect, useState} from 'react';
import {Platform, StatusBar, useColorScheme, View} from 'react-native';
import {ChatProvider} from 'chatkit';
import {SafeAreaProvider, useSafeAreaInsets} from './src/safeArea';

import {loadConnection, saveConnection, useConnection} from './src/api/client';
import {chatServices} from './src/chatServices';
import {usePartyData} from './src/store';
import {ConfettiHost} from './src/components/Confetti';
import {ToastHost} from './src/components/Toast';
import {Loading} from './src/components/ui';
import {UpdateBar} from './src/components/UpdateBar';
import {Navigator} from './src/nav';
import {Reports} from './src/reports';
import {useWatcher} from './src/notifications';
import {usePictureOpener} from './src/openPicture';
import FirstRunScreen from './src/screens/FirstRunScreen';
import PartyScreen from './src/screens/PartyScreen';
import WideShell from './src/screens/WideShell';
import {useTheme} from './src/theme';
import {useIsWide} from './src/wide';

/**
 * PARTY: your projects as a party of pixel characters, what their agents ask of you,
 * and chats with Claude Code in a project. One screen, the party (its header toggles to
 * recent chats); a project's page holds its requests, sessions and chats. Pages push
 * over it (src/nav.tsx).
 */
function Home() {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  // The Fold open (or any wide window): rail, list and page side by side (src/wide.tsx).
  const wide = useIsWide();
  usePictureOpener();
  return (
    <View style={{flex: 1, backgroundColor: t.bg}}>
      <View style={{flex: 1}}>{wide ? <WideShell /> : <PartyScreen />}</View>
      <UpdateBar bottomInset={wide ? insets.bottom : 0} />
      {/* The wide layout's panes keep clear of the navigation bar themselves (the chat's
          composer does): a second space here lifted it off the bottom. */}
      {!wide && <View style={{height: insets.bottom, backgroundColor: t.surface}} />}
    </View>
  );
}

/** The Mac's launch properties: a server and token from its defaults (AppDelegate.swift). */
type Given = {server?: string; token?: string};

function Root({server, token}: Given) {
  const conn = useConnection();
  const [ready, setReady] = useState(false);
  useWatcher(conn);
  useEffect(() => {
    loadConnection()
      .then(async got => {
        // Nothing saved yet, and the Mac was told where: connect without the first screen.
        if (!got && server && token) await saveConnection({url: server.replace(/\/+$/, ''), token, demo: false});
      })
      .finally(() => setReady(true));
  }, [server, token]);
  if (!ready) return <Loading />;
  if (!conn) return <FirstRunScreen />;
  return <Navigator key={conn.demo ? 'demo' : conn.url} root={<Home />} />;
}

/** The shared chat's colours and safe area are Party's own. */
function Chat({children}: {children: React.ReactNode}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const services = chatServices(usePartyData().settings.dictation_url);
  return (
    <ChatProvider theme={t} services={services} insets={insets}>
      {children}
    </ChatProvider>
  );
}

export default function App(given: Given) {
  const dark = useColorScheme() === 'dark';
  return (
    <SafeAreaProvider>
      {Platform.OS !== 'macos' && (
        <StatusBar barStyle={dark ? 'light-content' : 'dark-content'} translucent backgroundColor="transparent" />
      )}
      <Chat>
        <Reports>
          <Root {...given} />
        </Reports>
      </Chat>
      <ConfettiHost />
      <ToastHost bottom={24} />
    </SafeAreaProvider>
  );
}
