import React, {useState} from 'react';
import {ActivityIndicator, Pressable, Switch, Text, TextInput, TextInputProps, View} from 'react-native';
import {ChevronDown, ChevronRight, LucideIcon} from 'lucide-react-native';

import {Sheet, SheetRow} from '../../components/Sheet';
import {useTheme} from '../../theme';

/**
 * The pieces the loop pages are built from: section headings, one-line notes, text
 * fields, schedule chips, a dropdown that opens a sheet, switches, buttons, and the
 * settings menu's rows. Every text that sits in a row can shrink and ellipsize, so
 * nothing overflows a 340 px screen at 1.3x text.
 */

export function Heading({text, first}: {text: string; first?: boolean}) {
  const t = useTheme();
  return (
    <Text
      style={{
        color: t.muted,
        fontSize: 12,
        fontWeight: '700',
        letterSpacing: 0.6,
        marginTop: first ? 4 : 22,
        marginBottom: 8,
      }}>
      {text.toUpperCase()}
    </Text>
  );
}

export function Note({text, error}: {text: string; error?: boolean}) {
  const t = useTheme();
  return <Text style={{color: error ? t.error : t.muted, fontSize: 13, marginTop: 6, lineHeight: 18}}>{text}</Text>;
}

export function Field({label, style, ...props}: TextInputProps & {label?: string}) {
  const t = useTheme();
  return (
    <View>
      {!!label && <Text style={{color: t.muted, fontSize: 13, marginBottom: 4}}>{label}</Text>}
      <TextInput
        placeholderTextColor={t.faint}
        {...props}
        accessibilityLabel={props.accessibilityLabel ?? label}
        style={[
          {
            color: t.text,
            backgroundColor: t.surfaceHigh,
            borderRadius: 10,
            paddingHorizontal: 12,
            paddingVertical: 10,
            fontSize: 15,
            textAlignVertical: props.multiline ? 'top' : 'center',
            minHeight: props.multiline ? 110 : undefined,
          },
          style,
        ]}
      />
    </View>
  );
}

/** One chip of a set; single choice unless the caller toggles. */
export function Chip({label, on, onPress, disabled}: {label: string; on: boolean; onPress: () => void; disabled?: boolean}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{selected: on, disabled}}
      accessibilityLabel={label}
      disabled={disabled}
      onPress={onPress}
      style={{
        paddingHorizontal: 14,
        paddingVertical: 8,
        borderRadius: 18,
        marginRight: 8,
        marginBottom: 8,
        borderWidth: 1,
        opacity: disabled ? 0.5 : 1,
        borderColor: on ? t.accent : t.line,
        backgroundColor: on ? t.accentSoft : 'transparent',
      }}>
      <Text style={{color: on ? t.accent : t.text, fontWeight: on ? '600' : '400'}}>{label}</Text>
    </Pressable>
  );
}

export function Chips<T extends string | number>({
  options,
  value,
  onChange,
  disabled,
}: {
  options: {value: T; label: string}[];
  value: T;
  onChange: (v: T) => void;
  disabled?: boolean;
}) {
  return (
    <View style={{flexDirection: 'row', flexWrap: 'wrap'}}>
      {options.map(o => (
        <Chip key={String(o.value)} label={o.label} on={o.value === value} disabled={disabled} onPress={() => onChange(o.value)} />
      ))}
    </View>
  );
}

/** A single choice: a field showing the current value that opens a sheet of options. */
export function Select<T extends string | number>({
  label,
  title,
  value,
  options,
  onChange,
  disabled,
  placeholder,
}: {
  label?: string;
  title: string;
  value: T | null;
  options: {value: T; label: string; detail?: string; disabled?: boolean}[];
  onChange: (v: T) => void;
  disabled?: boolean;
  placeholder?: string;
}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const current = options.find(o => o.value === value);
  return (
    <View>
      {!!label && <Text style={{color: t.muted, fontSize: 13, marginBottom: 4}}>{label}</Text>}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={title}
        disabled={disabled}
        onPress={() => setOpen(true)}
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          backgroundColor: t.surfaceHigh,
          borderRadius: 10,
          paddingHorizontal: 12,
          paddingVertical: 11,
          opacity: disabled ? 0.5 : 1,
        }}>
        <Text numberOfLines={1} style={{flex: 1, color: current ? t.text : t.faint, fontSize: 15}}>
          {current?.label ?? (value != null && value !== '' ? String(value) : placeholder ?? 'Choose')}
        </Text>
        <ChevronDown color={t.muted} size={18} />
      </Pressable>
      <Sheet open={open} onClose={() => setOpen(false)} title={title}>
        {options.map(o => (
          <SheetRow
            key={String(o.value)}
            label={o.label}
            detail={o.detail}
            disabled={o.disabled}
            selected={o.value === value}
            onPress={() => {
              setOpen(false);
              if (o.value !== value) onChange(o.value);
            }}
          />
        ))}
      </Sheet>
    </View>
  );
}

/** One or more of a list: the field names them, and its sheet stays open while they are
 * ticked. The last one left cannot be unticked. */
export function SelectMany<T extends string | number>({
  label,
  title,
  note,
  none,
  values,
  options,
  onChange,
}: {
  label?: string;
  title: string;
  note?: string;
  /** What it says with nothing picked. Without it, the last one cannot be taken away. */
  none?: string;
  values: T[];
  options: {value: T; label: string; detail?: string; disabled?: boolean}[];
  onChange: (v: T[]) => void;
}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const named = values.map(v => options.find(o => o.value === v)?.label ?? String(v));
  const toggle = (v: T) => {
    const next = values.includes(v) ? values.filter(x => x !== v) : [...values, v];
    if (next.length || none) onChange(next);
  };
  return (
    <View>
      {!!label && <Text style={{color: t.muted, fontSize: 13, marginBottom: 4}}>{label}</Text>}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={title}
        onPress={() => setOpen(true)}
        style={{flexDirection: 'row', alignItems: 'center', backgroundColor: t.surfaceHigh, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 11}}>
        <Text numberOfLines={2} style={{flex: 1, color: named.length ? t.text : t.faint, fontSize: 15}}>
          {named.join(', ') || none}
        </Text>
        <ChevronDown color={t.muted} size={18} />
      </Pressable>
      <Sheet open={open} onClose={() => setOpen(false)} title={title}>
        {!!note && <Text style={{color: t.muted, fontSize: 13, lineHeight: 18, paddingHorizontal: 16, paddingBottom: 6}}>{note}</Text>}
        {options.map(o => (
          <SheetRow key={String(o.value)} label={o.label} detail={o.detail} disabled={o.disabled} selected={values.includes(o.value)} onPress={() => toggle(o.value)} />
        ))}
      </Sheet>
    </View>
  );
}

export function Toggle({
  title,
  detail,
  value,
  onChange,
  disabled,
}: {
  title: string;
  detail?: string;
  value: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityState={{checked: value, disabled}}
      accessibilityLabel={title}
      disabled={disabled}
      onPress={() => onChange(!value)}
      style={{flexDirection: 'row', alignItems: 'center', paddingVertical: 10}}>
      <View style={{flex: 1, marginRight: 12}}>
        <Text style={{color: t.text, fontSize: 16}}>{title}</Text>
        {!!detail && <Text style={{color: t.muted, fontSize: 13, marginTop: 2}}>{detail}</Text>}
      </View>
      <Switch
        value={value}
        disabled={disabled}
        onValueChange={onChange}
        trackColor={{true: t.accent, false: t.line}}
        thumbColor={t.surface}
      />
    </Pressable>
  );
}

export function Button({
  label,
  onPress,
  disabled,
  busy,
  kind = 'filled',
  danger,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  busy?: boolean;
  kind?: 'filled' | 'outline' | 'text';
  danger?: boolean;
}) {
  const t = useTheme();
  const filled = kind === 'filled';
  const color = danger ? t.error : t.accent;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{disabled: disabled || busy}}
      disabled={disabled || busy}
      onPress={onPress}
      style={({pressed}) => ({
        alignItems: 'center',
        justifyContent: 'center',
        paddingHorizontal: 16,
        paddingVertical: 11,
        borderRadius: 22,
        borderWidth: kind === 'outline' ? 1 : 0,
        borderColor: color,
        backgroundColor: filled ? color : 'transparent',
        opacity: disabled ? 0.45 : pressed ? 0.8 : 1,
      })}>
      {busy ? (
        <ActivityIndicator color={filled ? t.onAccent : color} />
      ) : (
        <Text numberOfLines={1} style={{color: filled ? t.onAccent : color, fontWeight: '600', fontSize: 15}}>
          {label}
        </Text>
      )}
    </Pressable>
  );
}

/** A row of the settings menu: what it is, what it is set to now, and a chevron. */
export function MenuRow({
  icon: Icon,
  title,
  value,
  onPress,
  danger,
  tone,
}: {
  icon: LucideIcon;
  title: string;
  value?: string;
  onPress: () => void;
  danger?: boolean;
  tone?: string;
}) {
  const t = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={title}
      onPress={onPress}
      style={({pressed}) => ({
        flexDirection: 'row',
        alignItems: 'center',
        paddingHorizontal: 16,
        paddingVertical: 12,
        backgroundColor: pressed ? t.surfaceHigh : 'transparent',
      })}>
      <Icon color={danger ? t.error : tone ?? t.muted} size={22} strokeWidth={2} />
      <View style={{flex: 1, marginLeft: 16}}>
        <Text numberOfLines={1} style={{color: danger ? t.error : t.text, fontSize: 16}}>
          {title}
        </Text>
        {!!value && (
          <Text numberOfLines={2} style={{color: t.muted, fontSize: 13, marginTop: 2}}>
            {value}
          </Text>
        )}
      </View>
      {!danger && <ChevronRight color={t.faint} size={20} />}
    </Pressable>
  );
}
