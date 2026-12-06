import React from 'react';
import {View} from 'react-native';
import {
  BookOpen,
  Box,
  Brain,
  Bug,
  Camera,
  ChartLine,
  Cloud,
  Code,
  Coffee,
  Cpu,
  Database,
  DollarSign,
  Dumbbell,
  Flame,
  FlaskConical,
  Gamepad2,
  Globe,
  Heart,
  Leaf,
  Lock,
  LucideIcon,
  Mail,
  Music,
  Palette,
  PawPrint,
  Phone,
  Pill,
  Printer,
  Rocket,
  ShoppingCart,
  Trophy,
  Users,
  Wrench,
  Zap,
} from 'lucide-react-native';

import {useTheme} from '../theme';

/**
 * A LOOP'S AVATAR (2026-11-21): an icon and a colour, the same names and palette as
 * a project's look in Gus (project_look.dart), so a project's look carries over. The
 * server sends the loop's own, else its project's; blank draws the default.
 */
export const ICONS: Record<string, LucideIcon> = {
  box: Box,
  globe: Globe,
  phone: Phone,
  pill: Pill,
  flask: FlaskConical,
  dumbbell: Dumbbell,
  printer: Printer,
  cart: ShoppingCart,
  code: Code,
  trophy: Trophy,
  rocket: Rocket,
  wrench: Wrench,
  brain: Brain,
  heart: Heart,
  leaf: Leaf,
  camera: Camera,
  music: Music,
  book: BookOpen,
  chart: ChartLine,
  dollar: DollarSign,
  lock: Lock,
  cloud: Cloud,
  bug: Bug,
  zap: Zap,
  flame: Flame,
  coffee: Coffee,
  palette: Palette,
  users: Users,
  mail: Mail,
  cpu: Cpu,
  database: Database,
  gamepad: Gamepad2,
  paw: PawPrint,
};

export const COLORS: {name: string; hex: string}[] = [
  {name: 'Slate', hex: '#64748b'},
  {name: 'Red', hex: '#ef4444'},
  {name: 'Orange', hex: '#f97316'},
  {name: 'Amber', hex: '#f59e0b'},
  {name: 'Lime', hex: '#84cc16'},
  {name: 'Green', hex: '#22c55e'},
  {name: 'Teal', hex: '#14b8a6'},
  {name: 'Cyan', hex: '#06b6d4'},
  {name: 'Blue', hex: '#3b82f6'},
  {name: 'Indigo', hex: '#6366f1'},
  {name: 'Violet', hex: '#8b5cf6'},
  {name: 'Fuchsia', hex: '#d946ef'},
  {name: 'Pink', hex: '#ec4899'},
  {name: 'Rose', hex: '#f43f5e'},
];

const DEFAULT_COLOR = '#64748b';
const valid = (hex?: string | null) => (/^#[0-9a-f]{6}$/i.test(hex ?? '') ? hex! : null);

export function LoopAvatar({
  icon,
  color,
  size = 40,
  muted,
}: {
  icon?: string | null;
  color?: string | null;
  size?: number;
  /** A paused loop: drawn in the theme's grey. */
  muted?: boolean;
}) {
  const t = useTheme();
  const c = muted ? t.faint : valid(color) ?? DEFAULT_COLOR;
  const Icon = ICONS[icon ?? ''] ?? Box;
  return (
    <View
      style={{
        width: size,
        height: size,
        borderRadius: size * 0.28,
        backgroundColor: c + '2e',
        alignItems: 'center',
        justifyContent: 'center',
      }}>
      <Icon color={c} size={size * 0.55} strokeWidth={2} />
    </View>
  );
}
