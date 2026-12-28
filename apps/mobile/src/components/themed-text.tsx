import { StyleSheet, Text, type TextProps } from 'react-native';

import { Fonts, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export type ThemedTextProps = TextProps & {
  type?:
    | 'display'
    | 'answer'
    | 'heading'
    | 'value'
    | 'default'
    | 'strong'
    | 'small'
    | 'smallStrong'
    | 'caption'
    | 'quote'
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
  display: {
    fontSize: 40,
    lineHeight: 46,
    fontWeight: 700,
    letterSpacing: -0.8,
    fontVariant: ['tabular-nums'],
  },
  // The sentence a screen answers with.
  answer: { fontSize: 22, lineHeight: 29, fontWeight: 600, letterSpacing: -0.3 },
  heading: { fontSize: 19, lineHeight: 25, fontWeight: 700, letterSpacing: -0.2 },
  value: { fontSize: 17, lineHeight: 22, fontWeight: 600, fontVariant: ['tabular-nums'] },
  default: { fontSize: 16, lineHeight: 23 },
  strong: { fontSize: 16, lineHeight: 22, fontWeight: 600 },
  small: { fontSize: 15, lineHeight: 21 },
  smallStrong: { fontSize: 15, lineHeight: 21, fontWeight: 600 },
  caption: { fontSize: 13, lineHeight: 18 },
  quote: { fontSize: 17, lineHeight: 25, fontFamily: Fonts.quote },
  link: { fontSize: 16, lineHeight: 22, fontWeight: 600 },
  numeric: { fontVariant: ['tabular-nums'] },
});
