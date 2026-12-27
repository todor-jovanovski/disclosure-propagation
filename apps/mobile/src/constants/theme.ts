import { Platform } from 'react-native';

/** The palette. Neutrals lean toward the petrol accent; color beyond them always means something:
 * a range, a direction, or how two companies relate. */
export const Colors = {
  light: {
    text: '#12201F',
    textSecondary: '#55645F',
    textTertiary: '#75837F',
    background: '#F1F4F3',
    backgroundElement: '#FFFFFF',
    backgroundSelected: '#E4EAE8',
    separator: '#DCE3E1',
    accent: '#0B6170',
    accentSoft: '#DCECEE',
    onAccent: '#FFFFFF',
    notice: '#7A5200',
    noticeBackground: '#FBEFD2',
    // Ranges: the 80% range strong, the 95% range soft, on a neutral track.
    range80: '#2C8595',
    range95: '#B5D8DD',
    track: '#E9EEEC',
    upside: '#1B7A4B',
    downside: '#B8402A',
    // How a company relates to the user's: held, watched, linked to one of those, or moving
    // with one.
    holding: '#0B6170',
    watchlist: '#7B4AA0',
    linked: '#A0680B',
    movesWith: '#6A7773',
    earnings: '#0B6170',
    material: '#A6500F',
    // A Link's other firm: a customer, a supplier or a competitor.
    customer: '#946200',
    supplier: '#3E55B5',
    competitor: '#A23475',
  },
  dark: {
    text: '#EDF3F1',
    textSecondary: '#A5B3AF',
    textTertiary: '#7F8D89',
    background: '#0B1211',
    backgroundElement: '#151E1D',
    backgroundSelected: '#22302E',
    separator: '#283634',
    accent: '#6CC5D3',
    accentSoft: '#15343A',
    onAccent: '#06211F',
    notice: '#EFC46A',
    noticeBackground: '#33290F',
    range80: '#4FA9B8',
    range95: '#1F4A52',
    track: '#23302E',
    upside: '#5CC58D',
    downside: '#F0846B',
    holding: '#6CC5D3',
    watchlist: '#C19BE0',
    linked: '#E0AC52',
    movesWith: '#93A19D',
    earnings: '#6CC5D3',
    material: '#EE9A5B',
    customer: '#E0AC52',
    supplier: '#97A8F2',
    competitor: '#EB8CC0',
  },
} as const;

export type ThemeColor = keyof typeof Colors.light & keyof typeof Colors.dark;

/** Hues for company marks, one per company by its CIK: dark enough to read on their own tint, with
 * a lighter twin for dark mode. */
export const MarkHues = [
  { light: '#1F5F8B', dark: '#8CC3E8' },
  { light: '#5B4A9E', dark: '#B9ACEE' },
  { light: '#0E6E66', dark: '#74CFC5' },
  { light: '#9A4E12', dark: '#EDA672' },
  { light: '#96326B', dark: '#E896C4' },
  { light: '#3C6E2B', dark: '#9BCF86' },
  { light: '#7A4B32', dark: '#D3A78E' },
  { light: '#3E4FA3', dark: '#A3B1F0' },
  { light: '#7C6000', dark: '#D9BE5E' },
  { light: '#A03A48', dark: '#EE9AA5' },
] as const;

/** The app speaks in the system's sans; what a filing says is set in its serif, so evidence never
 * looks like the app's own words. */
export const Fonts = Platform.select({
  ios: { quote: 'ui-serif' },
  default: { quote: 'serif' },
})!;

export const Spacing = {
  half: 2,
  one: 4,
  two: 8,
  three: 16,
  four: 24,
  five: 32,
  six: 64,
} as const;

export const Radius = {
  small: 6,
  medium: 10,
  card: 20,
  pill: 999,
} as const;

/** The least height of anything that can be tapped. */
export const TOUCH = 44;
