import React, {useState} from 'react';
import {Pressable, View} from 'react-native';
import {Check} from 'lucide-react-native';

import {Sheet} from '../components/Sheet';
import {Button, Chips, Heading} from '../loops/loop/form';
import {useTheme} from '../theme';
import {Figure, ShapeIcon} from './Figure';
import {COLORS, drawnLook, FACES, isDark, Look, Part, PARTS, shade} from './look';

const TABS: {value: Part | 'face'; label: string}[] = [
  {value: 'head', label: 'Head'},
  {value: 'face', label: 'Face'},
  {value: 'body', label: 'Body'},
  {value: 'arms', label: 'Arms'},
];

/** DRESSING AN AGENT: one part at a time, its shape and its colour. It applies as you tap. */
export function LookSheet({open, onClose, look, onChange}: {open: boolean; onClose: () => void; look: Look; onChange: (look: Look) => void}) {
  const t = useTheme();
  const [part, setPart] = useState<Part | 'face'>('head');
  // A face is drawn in ink on the head, so what has a colour there is the head.
  const coloured: Part = part === 'face' ? 'head' : part;
  const piece = look[coloured];
  const shapes = part === 'face' ? FACES : PARTS[part];
  const now = part === 'face' ? look.face : look[part].shape;
  const pick = (value: string) => onChange(part === 'face' ? {...look, face: value} : {...look, [part]: {...look[part], shape: value}});
  return (
    <Sheet open={open} onClose={onClose} title="Look">
      <View style={{paddingHorizontal: 16, paddingBottom: 8}}>
        <View style={{alignItems: 'center', marginBottom: 14}}>
          <Figure look={look} width={160} height={151} />
          <Button kind="text" label="Shuffle" onPress={() => onChange(drawnLook(String(Math.random())))} />
        </View>
        <Chips options={TABS} value={part} onChange={setPart} />
        <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 6}}>
          {shapes.map(s => (
            <Pressable
              key={s.value}
              accessibilityRole="radio"
              accessibilityLabel={s.label}
              accessibilityState={{selected: now === s.value}}
              onPress={() => pick(s.value)}
              style={{width: 60, height: 60, borderRadius: 12, alignItems: 'center', justifyContent: 'center', borderWidth: 2, borderColor: now === s.value ? t.accent : 'transparent', backgroundColor: t.surfaceHigh}}>
              <ShapeIcon part={part} piece={part === 'face' ? piece : {...piece, shape: s.value}} face={s.value} size={46} />
            </Pressable>
          ))}
        </View>
        {part !== 'face' && (
          <>
            <Heading text="Colour" />
            <View style={{flexDirection: 'row', flexWrap: 'wrap', gap: 10}}>
              {COLORS.map(c => {
                const on = piece.color.toLowerCase() === c.color;
                return (
                  <Pressable
                    key={c.color}
                    accessibilityRole="radio"
                    accessibilityLabel={c.label}
                    accessibilityState={{selected: on}}
                    onPress={() => onChange({...look, [coloured]: {...piece, color: c.color}})}
                    style={{width: 42, height: 42, borderRadius: 21, backgroundColor: c.color, borderWidth: 2, borderColor: on ? t.text : shade(c.color, 0.75), alignItems: 'center', justifyContent: 'center'}}>
                    {on && <Check color={isDark(c.color) ? '#ffffff' : '#1d1a24'} size={20} strokeWidth={3} />}
                  </Pressable>
                );
              })}
            </View>
          </>
        )}
      </View>
    </Sheet>
  );
}
