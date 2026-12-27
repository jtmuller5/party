import React from 'react';
import {ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View} from 'react-native';
import {markdownParser} from 'chatkit';
import Markdown from 'react-native-markdown-display';
import {useSafeAreaInsets} from '../safeArea';
import {ChevronLeft, ChevronRight, LucideIcon, PanelLeft, PanelLeftClose} from 'lucide-react-native';

import {useNav} from '../nav';
import {useTheme} from '../theme';
import {usePane} from '../wide';

/**
 * The app bar every page shares: a back arrow on pushed pages, the title with its
 * status as a subtitle (the app-design rule: status is a subtitle, not a banner), and up
 * to three actions on the right. In the wide layout's page pane, the first page has the
 * button that folds the list away (and back) where the back arrow would be.
 */
export function Header({
  title,
  subtitle,
  actions,
  onBack,
  onTitle,
  titleLabel,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  /** A back arrow that does this, for a page that is not on the stack (the wide list). */
  onBack?: () => void;
  /** A tap on the title goes somewhere: [titleLabel] says where. */
  onTitle?: () => void;
  titleLabel?: string;
}) {
  const t = useTheme();
  const nav = useNav();
  const pane = usePane();
  const insets = useSafeAreaInsets();
  return (
    <View
      style={[
        styles.header,
        {paddingTop: insets.top + 8, backgroundColor: t.surface, borderBottomColor: t.line},
      ]}>
      {(nav.depth > 0 || onBack) && (
        <Pressable
          accessibilityLabel="Back"
          hitSlop={12}
          onPress={onBack ?? nav.pop}
          style={styles.headerButton}>
          <ChevronLeft color={t.text} size={26} strokeWidth={2} />
        </Pressable>
      )}
      {nav.depth === 0 && pane && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={pane.listOpen ? 'Hide the list' : 'Show the list'}
          hitSlop={12}
          onPress={pane.toggleList}
          style={styles.headerButton}>
          {pane.listOpen ? <PanelLeftClose color={t.text} size={22} strokeWidth={2} /> : <PanelLeft color={t.text} size={22} strokeWidth={2} />}
        </Pressable>
      )}
      <Pressable accessible={!!onTitle} accessibilityRole={onTitle ? 'button' : undefined} accessibilityLabel={onTitle ? titleLabel : undefined} disabled={!onTitle} onPress={onTitle} style={{flex: 1}}>
        <View style={{flexDirection: 'row', alignItems: 'center'}}>
          <Text numberOfLines={1} style={[styles.title, {color: t.text, flexShrink: 1}]}>
            {title}
          </Text>
          {!!onTitle && <ChevronRight color={t.muted} size={18} style={{marginLeft: 2, flexShrink: 0}} />}
        </View>
        {!!subtitle && (
          <Text numberOfLines={1} style={[styles.subtitle, {color: t.muted}]}>
            {subtitle}
          </Text>
        )}
      </Pressable>
      <View style={styles.actions}>{actions}</View>
    </View>
  );
}

/** A text button for the app bar: what it does, in a word or two. */
export function HeaderAction({label, onPress, disabled}: {label: string; onPress: () => void; disabled?: boolean}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      disabled={disabled}
      hitSlop={8}
      onPress={onPress}
      style={{paddingHorizontal: 10, paddingVertical: 6, opacity: disabled ? 0.4 : 1}}>
      <Text style={{color: t.accent, fontWeight: '600', fontSize: 15}}>{label}</Text>
    </Pressable>
  );
}

/**
 * An icon button for the app bar, with a badge for a count (the filters in use). The
 * label is what a screen reader says and what a long press would show.
 */
export function IconAction({
  icon: Icon,
  label,
  onPress,
  badge,
}: {
  icon: LucideIcon;
  label: string;
  onPress: () => void;
  badge?: number;
}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      hitSlop={8}
      onPress={onPress}
      style={{padding: 8}}>
      <Icon color={badge ? t.accent : t.text} size={22} strokeWidth={2} />
      {!!badge && (
        <View
          style={{
            position: 'absolute',
            top: 2,
            right: 0,
            minWidth: 16,
            height: 16,
            borderRadius: 8,
            backgroundColor: t.accent,
            alignItems: 'center',
            justifyContent: 'center',
            paddingHorizontal: 3,
          }}>
          <Text style={{color: t.onAccent, fontSize: 10, fontWeight: '700'}}>{badge}</Text>
        </View>
      )}
    </Pressable>
  );
}

export function Centered({children}: {children: React.ReactNode}) {
  return <View style={styles.centered}>{children}</View>;
}

export function Loading() {
  const t = useTheme();
  return (
    <Centered>
      <ActivityIndicator color={t.accent} />
    </Centered>
  );
}

export function ErrorNote({text, onRetry}: {text: string; onRetry?: () => void}) {
  const t = useTheme();
  return (
    <Centered>
      <Text style={{color: t.error, textAlign: 'center', marginBottom: 12}}>{text}</Text>
      {onRetry && <HeaderAction label="Try again" onPress={onRetry} />}
    </Centered>
  );
}

function CodeBlock({text}: {text: string}) {
  const t = useTheme();
  return (
    <ScrollView
      horizontal
      style={{backgroundColor: t.surfaceHigh, borderRadius: 6, marginVertical: 6}}
      contentContainerStyle={{padding: 10}}>
      <Text selectable style={{color: t.text, fontFamily: 'monospace', fontSize: 12, lineHeight: 17}}>
        {text.replace(/\n$/, '')}
      </Text>
    </ScrollView>
  );
}

/** A reply, rendered as Markdown in the theme's colours. */
/** [small]: the step trail's size; [muted]: a thought, grey and italic. */
export function Md({text, small, muted}: {text: string; small?: boolean; muted?: boolean}) {
  const t = useTheme();
  return (
    <Markdown
      // The chat's: an address written with its scheme is a link.
      markdownit={markdownParser}
      style={{
        body: {
          color: muted ? t.muted : t.text,
          fontSize: small ? 13 : 15,
          lineHeight: small ? 19 : 22,
          fontStyle: muted ? 'italic' : 'normal',
        },
        ...(small ? {paragraph: {marginTop: 0, marginBottom: 6}} : {}),
        // Each heading its own line height: otherwise it inherits the body's 22 px and
        // its larger text is clipped top and bottom.
        heading1: {fontSize: 24, lineHeight: 31, fontWeight: '700', marginTop: 16, marginBottom: 8},
        heading2: {fontSize: 20, lineHeight: 27, fontWeight: '700', marginTop: 16, marginBottom: 6},
        heading3: {fontSize: 17, lineHeight: 24, fontWeight: '600', marginTop: 12, marginBottom: 4},
        heading4: {fontSize: 15, lineHeight: 22, fontWeight: '600', marginTop: 10, marginBottom: 4},
        heading5: {fontSize: 15, lineHeight: 22, fontWeight: '600', marginTop: 8, marginBottom: 2},
        heading6: {fontSize: 14, lineHeight: 20, fontWeight: '600', marginTop: 8, marginBottom: 2},
        code_inline: {backgroundColor: t.surfaceHigh, color: t.text, borderRadius: 4},
        code_block: {backgroundColor: t.surfaceHigh, color: t.text, borderRadius: 6, padding: 8},
        fence: {backgroundColor: t.surfaceHigh, color: t.text, borderRadius: 6, padding: 8},
        link: {color: t.accent},
        blockquote: {backgroundColor: t.surfaceHigh, borderLeftColor: t.line},
        table: {borderColor: t.line},
        tr: {borderColor: t.line},
        hr: {backgroundColor: t.line},
      }}
      // A single newline inside a paragraph is a space in Markdown. This library draws
      // it as a line break, which chops files wrapped at 80 columns mid-sentence.
      rules={{
        softbreak: node => <Text key={node.key}> </Text>,
        // Code keeps its lines: a wrapped tree or table loses its columns. It scrolls
        // sideways instead.
        fence: node => <CodeBlock key={node.key} text={node.content} />,
        code_block: node => <CodeBlock key={node.key} text={node.content} />,
      }}>
      {text}
    </Markdown>
  );
}

/** One message: yours on the right in a bubble, a reply on the left as Markdown. */
export function Bubble({mine, text, failed}: {mine: boolean; text: string; failed?: boolean}) {
  const t = useTheme();
  if (mine) {
    return (
      <View style={[styles.mine, {backgroundColor: t.bubbleMine}]}>
        <Text selectable style={{color: t.text, fontSize: 15, lineHeight: 21}}>
          {text}
        </Text>
      </View>
    );
  }
  return (
    <View style={styles.reply}>
      {failed ? <Text style={{color: t.error}}>{text}</Text> : <Md text={text} />}
    </View>
  );
}

export const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 12,
    paddingBottom: 10,
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  headerButton: {paddingRight: 10},
  icon: {fontSize: 30, lineHeight: 30},
  title: {fontSize: 18, fontWeight: '600'},
  subtitle: {fontSize: 13, marginTop: 1},
  actions: {flexDirection: 'row', alignItems: 'center'},
  centered: {flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24},
  mine: {
    alignSelf: 'flex-end',
    maxWidth: '85%',
    borderRadius: 16,
    paddingHorizontal: 14,
    paddingVertical: 9,
    marginVertical: 4,
  },
  reply: {alignSelf: 'stretch', marginVertical: 4},
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
});
