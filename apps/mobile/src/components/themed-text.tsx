import { StyleSheet, Text, type TextProps } from 'react-native';

import { Fonts, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export type ThemedTextProps = TextProps & {
  type?: 'title' | 'heading' | 'default' | 'strong' | 'small' | 'caption' | 'link' | 'code';
  themeColor?: ThemeColor;
};

export function ThemedText({ style, type = 'default', themeColor, ...rest }: ThemedTextProps) {
  const theme = useTheme();
  const color = theme[themeColor ?? (type === 'link' ? 'accent' : 'text')];
  return <Text style={[{ color }, styles[type], style]} {...rest} />;
}

const styles = StyleSheet.create({
  title: { fontSize: 28, lineHeight: 34, fontWeight: 700 },
  heading: { fontSize: 20, lineHeight: 26, fontWeight: 600 },
  default: { fontSize: 16, lineHeight: 22 },
  strong: { fontSize: 16, lineHeight: 22, fontWeight: 600 },
  small: { fontSize: 14, lineHeight: 19 },
  caption: { fontSize: 12, lineHeight: 16 },
  link: { fontSize: 16, lineHeight: 22 },
  code: { fontFamily: Fonts.mono, fontSize: 13 },
});
