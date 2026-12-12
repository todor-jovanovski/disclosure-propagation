import { StyleSheet, Text, type TextProps } from 'react-native';

import type { ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export type ThemedTextProps = TextProps & {
  type?:
    | 'display'
    | 'title'
    | 'heading'
    | 'value'
    | 'default'
    | 'strong'
    | 'small'
    | 'smallStrong'
    | 'caption'
    | 'link';
  themeColor?: ThemeColor;
  /** Figures of equal width, so numbers line up and do not shift as they change. */
  numeric?: boolean;
};

export function ThemedText({
  style,
  type = 'default',
  themeColor,
  numeric = false,
  ...rest
}: ThemedTextProps) {
  const theme = useTheme();
  const color = theme[themeColor ?? (type === 'link' ? 'accent' : 'text')];
  return <Text style={[{ color }, styles[type], numeric && styles.numeric, style]} {...rest} />;
}

const styles = StyleSheet.create({
  display: { fontSize: 34, lineHeight: 41, fontWeight: 700, fontVariant: ['tabular-nums'] },
  title: { fontSize: 28, lineHeight: 34, fontWeight: 700 },
  heading: { fontSize: 20, lineHeight: 26, fontWeight: 600 },
  value: { fontSize: 17, lineHeight: 22, fontWeight: 600, fontVariant: ['tabular-nums'] },
  default: { fontSize: 16, lineHeight: 22 },
  strong: { fontSize: 16, lineHeight: 22, fontWeight: 600 },
  small: { fontSize: 14, lineHeight: 19 },
  smallStrong: { fontSize: 14, lineHeight: 19, fontWeight: 600 },
  caption: { fontSize: 12, lineHeight: 16 },
  link: { fontSize: 16, lineHeight: 22 },
  numeric: { fontVariant: ['tabular-nums'] },
});
