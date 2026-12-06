import React, {useEffect, useRef, useState} from 'react';
import {
  Animated,
  Easing,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  Text,
  View,
} from 'react-native';
import {useSafeAreaInsets} from '../safeArea';
import {Check, LucideIcon} from 'lucide-react-native';
import {Layer} from 'chatkit';

import {useTheme} from '../theme';

/**
 * A bottom sheet (the app-design rule: options, pickers, short forms and actions go in a
 * sheet, not a dialog or a new page). A drag handle, a title with an optional action on
 * its right, scrolling content, and the bottom safe area kept clear. Tapping outside or
 * the Android back button closes it.
 *
 * THE SCRIM FADES, ONLY THE PANEL SLIDES: the Modal's own "slide" would move the dim
 * backdrop up with the panel. Here the Modal does not animate, and one value drives the
 * scrim's opacity and the panel's position. The Modal stays up until the panel is out.
 *
 * ON THE MAC (2026-12-06) it is a dialog in the middle of the window, faded in: a bottom
 * sheet across a wide window is a long strip. And not a Modal, which takes the Mac app
 * down: chatkit's Layer draws it over the window instead (a Modal on the phone).
 */
const MAC = Platform.OS === 'macos';
export function Sheet({
  open,
  onClose,
  title,
  action,
  children,
  scroll = true,
}: {
  open: boolean;
  onClose: () => void;
  title?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  /** Off when the content scrolls by itself (a list). */
  scroll?: boolean;
}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const shown = useRef(new Animated.Value(0)).current;
  const [mounted, setMounted] = useState(open);
  const [height, setHeight] = useState(600);

  useEffect(() => {
    if (open) setMounted(true);
    Animated.timing(shown, {
      toValue: open ? 1 : 0,
      duration: open ? 240 : 180,
      easing: open ? Easing.out(Easing.cubic) : Easing.in(Easing.cubic),
      // Not on the Mac: there the native driver left the sheet at no opacity, unseen but
      // taking every click, and a close never finished, so it never went away.
      useNativeDriver: !MAC,
    }).start(({finished}) => {
      if (finished && !open) setMounted(false);
    });
  }, [open, shown]);

  return (
    <Layer visible={mounted} animation="none" onRequestClose={onClose}>
      <KeyboardAvoidingView
        style={{flex: 1}}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Animated.View style={{flex: 1, backgroundColor: 'rgba(0,0,0,0.35)', opacity: shown}}>
          <Pressable accessibilityLabel="Close" style={{flex: 1}} onPress={onClose} />
        </Animated.View>
        <Animated.View
          onLayout={e => setHeight(e.nativeEvent.layout.height)}
          style={
            MAC
              ? {
                  position: 'absolute',
                  alignSelf: 'center',
                  top: '12%',
                  width: 520,
                  maxWidth: '90%',
                  maxHeight: '76%',
                  backgroundColor: t.surface,
                  borderRadius: 14,
                  paddingTop: 8,
                  paddingBottom: 12,
                  opacity: shown,
                }
              : {
                  position: 'absolute',
                  left: 0,
                  right: 0,
                  bottom: 0,
                  maxHeight: '88%',
                  backgroundColor: t.surface,
                  borderTopLeftRadius: 18,
                  borderTopRightRadius: 18,
                  paddingBottom: insets.bottom + 12,
                  transform: [{translateY: shown.interpolate({inputRange: [0, 1], outputRange: [height, 0]})}],
                }
          }>
          {!MAC && (
            <View style={{alignItems: 'center', paddingTop: 8}}>
              <View style={{width: 36, height: 4, borderRadius: 2, backgroundColor: t.line}} />
            </View>
          )}
          {(!!title || !!action) && (
            <View style={{flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingTop: 8, paddingBottom: 4}}>
              <Text numberOfLines={2} style={{flex: 1, color: t.text, fontSize: 18, fontWeight: '600'}}>
                {title}
              </Text>
              {action}
            </View>
          )}
          {scroll ? (
            <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{paddingBottom: 8}}>
              {children}
            </ScrollView>
          ) : (
            children
          )}
        </Animated.View>
      </KeyboardAvoidingView>
    </Layer>
  );
}

/** One row of a sheet: an action, or a choice when [selected] is given. */
export function SheetRow({
  icon: Icon,
  label,
  detail,
  onPress,
  danger,
  selected,
  disabled,
}: {
  icon?: LucideIcon;
  label: string;
  detail?: string;
  onPress: () => void;
  danger?: boolean;
  selected?: boolean;
  disabled?: boolean;
}) {
  const t = useTheme();
  const color = danger ? t.error : t.text;
  return (
    <Pressable
      accessibilityRole={selected === undefined ? 'button' : 'radio'}
      accessibilityState={selected === undefined ? {disabled} : {selected, disabled}}
      accessibilityLabel={label}
      disabled={disabled}
      onPress={onPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 16,
        paddingVertical: 12,
        opacity: disabled ? 0.4 : 1,
        backgroundColor: pressed ? t.surfaceHigh : 'transparent',
      })}>
      {Icon && <Icon color={danger ? t.error : t.muted} size={20} strokeWidth={2} />}
      <View style={{flex: 1, marginLeft: Icon ? 14 : 0}}>
        <Text numberOfLines={2} style={{color, fontSize: 16, fontWeight: selected ? '600' : '400'}}>
          {label}
        </Text>
        {!!detail && (
          <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
            {detail}
          </Text>
        )}
      </View>
      {selected && <Check color={t.accent} size={20} strokeWidth={2.25} />}
    </Pressable>
  );
}
