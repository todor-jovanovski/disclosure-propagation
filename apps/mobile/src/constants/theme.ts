export const Colors = {
  light: {
    text: '#0B0B0F',
    textSecondary: '#60646C',
    textTertiary: '#8E9299',
    background: '#F2F2F7',
    backgroundElement: '#FFFFFF',
    backgroundSelected: '#E0E1E6',
    separator: '#D8D8DE',
    accent: '#1F6FEB',
    accentSoft: '#E3EDFD',
    notice: '#8A5A00',
    noticeBackground: '#FFF4D6',
    // Ranges: the 80% range strong, the 95% stress range soft, on a neutral track.
    range80: '#4F7FE0',
    range95: '#C7D7F7',
    track: '#ECEDF1',
    upside: '#13854A',
    downside: '#C8352C',
    // How a company relates to the user's: held, watched, or moving with one of those.
    holding: '#1F6FEB',
    watchlist: '#8250DF',
    movesWith: '#6E7781',
    earnings: '#0F8C86',
    material: '#C2620A',
  },
  dark: {
    text: '#FFFFFF',
    textSecondary: '#B0B4BA',
    textTertiary: '#7D8188',
    background: '#000000',
    backgroundElement: '#1C1C1E',
    backgroundSelected: '#2E3135',
    separator: '#38383A',
    accent: '#58A6FF',
    accentSoft: '#13233D',
    notice: '#F5C451',
    noticeBackground: '#3A2E0B',
    range80: '#6E9EFF',
    range95: '#24395F',
    track: '#2A2A2E',
    upside: '#3FCB7E',
    downside: '#FF6B61',
    holding: '#58A6FF',
    watchlist: '#B392F0',
    movesWith: '#8B949E',
    earnings: '#39C5BB',
    material: '#F0973A',
  },
} as const;

export type ThemeColor = keyof typeof Colors.light & keyof typeof Colors.dark;

/** Hues for company monograms, one per company by its CIK, readable under white text. */
export const MonogramHues = [
  '#2F6FDB',
  '#7A4FD6',
  '#0F8C86',
  '#C2620A',
  '#B83280',
  '#2E8540',
  '#8B5A3C',
  '#4A5BC4',
  '#0E7490',
  '#A16207',
  '#BE3455',
  '#57606A',
] as const;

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
  card: 16,
  pill: 999,
} as const;
