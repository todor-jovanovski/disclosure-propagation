import { Pressable, StyleSheet, TextInput, View, type TextInputProps } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A labelled text field for a Section. */
export function Field({ label, ...input }: TextInputProps & { label: string }) {
  const theme = useTheme();
  return (
    <View style={styles.field}>
      <ThemedText type="caption" themeColor="textSecondary">
        {label}
      </ThemedText>
      <TextInput
        autoCapitalize="none"
        autoCorrect={false}
        placeholderTextColor={theme.textSecondary}
        style={[styles.input, { color: theme.text }]}
        {...input}
      />
    </View>
  );
}

/** A full-width button row for a Section. */
export function ActionButton({
  title,
  onPress,
  disabled = false,
}: {
  title: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        pressed && { backgroundColor: theme.backgroundSelected },
      ]}>
      <ThemedText type="link" themeColor={disabled ? 'textSecondary' : 'accent'}>
        {title}
      </ThemedText>
    </Pressable>
  );
}

/** A labelled choice among a few options for a Section, the chosen one highlighted. */
export function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  const theme = useTheme();
  return (
    <View style={styles.field}>
      <ThemedText type="caption" themeColor="textSecondary">
        {label}
      </ThemedText>
      <View style={styles.options} accessibilityRole="radiogroup">
        {options.map((option) => {
          const chosen = option.value === value;
          return (
            <Pressable
              key={option.value}
              accessibilityRole="radio"
              accessibilityState={{ checked: chosen }}
              onPress={() => onChange(option.value)}
              style={[
                styles.option,
                { backgroundColor: chosen ? theme.accentSoft : theme.backgroundSelected },
              ]}>
              <ThemedText type="small" themeColor={chosen ? 'accent' : 'text'}>
                {option.label}
              </ThemedText>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  field: { paddingHorizontal: Spacing.three, paddingVertical: Spacing.two, gap: Spacing.one },
  input: { fontSize: 16, paddingVertical: Spacing.one },
  button: { paddingHorizontal: Spacing.three, paddingVertical: Spacing.three },
  options: { flexDirection: 'row', flexWrap: 'wrap', gap: Spacing.two, paddingTop: Spacing.one },
  option: {
    borderRadius: Radius.pill,
    paddingHorizontal: Spacing.three,
    paddingVertical: Spacing.one + Spacing.half,
  },
});
