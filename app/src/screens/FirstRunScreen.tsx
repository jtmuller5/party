import React from 'react';
import {KeyboardAvoidingView, Platform, Pressable, ScrollView, Text, View} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';

import {saveConnection} from '../api/client';
import {resetMock} from '../api/mock';
import {refresh, resetData} from '../store';
import {useTheme} from '../theme';
import {ProjectIcon} from '../units/ProjectIcon';
import {ConnectionForm} from './SettingsScreen';

const SAMPLES = [
  {id: 'a', name: 'Web Shop', color: '#3b82f6'},
  {id: 'b', name: 'Notes', color: '#22c55e'},
  {id: 'c', name: 'Game Engine', color: '#f59e0b'},
];

/**
 * THE FIRST SCREEN: where is your Party server, and its token. Or try the demo, a
 * made-up party that needs no server.
 */
export default function FirstRunScreen() {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <KeyboardAvoidingView style={{flex: 1, backgroundColor: t.bg}} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{paddingTop: insets.top + 32, paddingBottom: insets.bottom + 32}}>
        <View style={{alignItems: 'center'}}>
          {/* A home screen in small: what the app shows once it is connected. */}
          <View style={{flexDirection: 'row'}}>
            {SAMPLES.map((p, i) => (
              <View key={p.id} style={{marginLeft: i ? 12 : 0}}>
                <ProjectIcon project={p} size={56} />
              </View>
            ))}
          </View>
          <Text style={{color: t.text, fontSize: 28, fontWeight: '700', marginTop: 16}}>Party</Text>
          <Text style={{color: t.muted, textAlign: 'center', marginTop: 6, paddingHorizontal: 32}}>
            Your projects on one screen, the Claude Code sessions working in them, and what they need from you.
          </Text>
        </View>
        <Text style={{color: t.text, fontSize: 16, fontWeight: '600', paddingHorizontal: 16, paddingTop: 28}}>
          Connect to your server
        </Text>
        <ConnectionForm />
        <View style={{alignItems: 'center', paddingTop: 28}}>
          <Text style={{color: t.muted, marginBottom: 8}}>No server yet?</Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Try the demo"
            onPress={async () => {
              resetMock();
              await saveConnection({url: '', token: '', demo: true});
              resetData();
              refresh();
            }}
            style={{borderWidth: 1, borderColor: t.accent, borderRadius: 20, paddingHorizontal: 20, paddingVertical: 9}}>
            <Text style={{color: t.accent, fontWeight: '700'}}>Try the demo</Text>
          </Pressable>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
