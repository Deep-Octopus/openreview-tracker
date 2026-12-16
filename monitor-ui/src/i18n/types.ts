export const SUPPORTED_LOCALES = ['zh-CN', 'zh-TW', 'en', 'ja', 'ko', 'de'] as const;

export type Locale = (typeof SUPPORTED_LOCALES)[number];

export const DEFAULT_LOCALE: Locale = 'en';

export interface LocaleOption {
  code: Locale;
  label: string;
  shortLabel: string;
}

export const LOCALE_OPTIONS: readonly LocaleOption[] = [
  { code: 'zh-CN', label: '简体中文', shortLabel: '简中' },
  { code: 'zh-TW', label: '繁體中文', shortLabel: '繁中' },
  { code: 'en', label: 'English', shortLabel: 'EN' },
  { code: 'ja', label: '日本語', shortLabel: '日本語' },
  { code: 'ko', label: '한국어', shortLabel: '한국어' },
  { code: 'de', label: 'Deutsch', shortLabel: 'DE' },
] as const;

const TRADITIONAL_CHINESE_SUBTAGS = new Set(['tw', 'hk', 'mo', 'hant']);

function cleanLocaleTag(raw: string | null | undefined): string {
  if (!raw) return '';
  let text = String(raw).trim();
  if (!text) return '';
  for (const sep of ['.', '@', ';']) {
    const idx = text.indexOf(sep);
    if (idx !== -1) text = text.slice(0, idx);
  }
  return text.trim().replaceAll('_', '-').toLowerCase();
}

/** Map a single BCP-47 / POSIX tag to one of the 6 supported locales, or null if unsupported. */
export function matchSupportedLocale(raw: string | null | undefined): Locale | null {
  const tag = cleanLocaleTag(raw);
  if (!tag || tag === 'c' || tag === 'posix' || tag === 'auto' || tag === 'default') {
    return null;
  }
  const parts = tag.split('-').filter(Boolean);
  if (parts.length === 0) return null;
  const primary = parts[0];
  if (primary === 'zh') {
    if (parts.slice(1).some((sub) => TRADITIONAL_CHINESE_SUBTAGS.has(sub))) {
      return 'zh-TW';
    }
    return 'zh-CN';
  }
  if (primary === 'en') return 'en';
  if (primary === 'ja') return 'ja';
  if (primary === 'ko') return 'ko';
  if (primary === 'de') return 'de';
  return null;
}

/** Normalize any locale string to a supported Locale, strictly falling back to 'en'. */
export function normalizeLocale(raw: string | null | undefined): Locale {
  return matchSupportedLocale(raw) ?? DEFAULT_LOCALE;
}

/** Detect the best supported locale from a browser/OS preference list, falling back strictly to 'en'. */
export function detectLocaleFromList(languages: readonly (string | null | undefined)[] | null | undefined): Locale {
  if (languages && languages.length > 0) {
    for (const candidate of languages) {
      const matched = matchSupportedLocale(candidate);
      if (matched !== null) return matched;
    }
  }
  return DEFAULT_LOCALE;
}
