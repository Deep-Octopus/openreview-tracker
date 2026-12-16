import { en, type I18nKey, type LocaleDictionary } from './locales/en';
import {
  DEFAULT_LOCALE,
  detectLocaleFromList,
  matchSupportedLocale,
  normalizeLocale,
  type Locale,
} from './types';

export const LOCALE_STORAGE_KEY = 'orm.locale';

const LOADED_DICTIONARIES: Partial<Record<Locale, LocaleDictionary>> = {
  en,
};

const INFLIGHT_LOADS: Partial<Record<Locale, Promise<LocaleDictionary>>> = {};

const LOCALE_LOADERS: Record<Exclude<Locale, 'en'>, () => Promise<LocaleDictionary>> = {
  'zh-CN': () => import('./locales/zh-CN').then((m) => m.zhCN),
  'zh-TW': () => import('./locales/zh-TW').then((m) => m.zhTW),
  ja: () => import('./locales/ja').then((m) => m.ja),
  ko: () => import('./locales/ko').then((m) => m.ko),
  de: () => import('./locales/de').then((m) => m.de),
};

let activeLocale: Locale = DEFAULT_LOCALE;

export function getSavedLocale(): Locale | null {
  if (typeof window === 'undefined') return null;
  try {
    const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (!saved) return null;
    const matched = matchSupportedLocale(saved);
    if (matched) {
      if (saved !== matched) {
        window.localStorage.setItem(LOCALE_STORAGE_KEY, matched);
      }
      return matched;
    }
  } catch {
    // Ignore storage access errors
  }
  return null;
}

export function saveLocalePreference(locale: Locale): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
  } catch {
    // Ignore storage errors
  }
}

export function detectBrowserLocale(nav?: { languages?: readonly string[]; language?: string } | null): Locale {
  const source = nav !== undefined ? nav : typeof window !== 'undefined' ? window.navigator : null;
  if (!source) return DEFAULT_LOCALE;
  if (Array.isArray(source.languages) && source.languages.length > 0) {
    return detectLocaleFromList(source.languages);
  }
  if (source.language) {
    return detectLocaleFromList([source.language]);
  }
  return DEFAULT_LOCALE;
}

export function detectInitialLocale(): Locale {
  const saved = getSavedLocale();
  if (saved) return saved;
  return detectBrowserLocale();
}

export function getActiveLocale(): Locale {
  return activeLocale;
}

export function setActiveLocale(next: Locale): void {
  activeLocale = normalizeLocale(next);
}

export function isLocaleLoaded(locale: Locale): boolean {
  return Boolean(LOADED_DICTIONARIES[locale]);
}

export function registerLocaleDictionary(locale: Locale, dict: LocaleDictionary): void {
  LOADED_DICTIONARIES[locale] = dict;
}

export async function loadLocaleDictionary(locale: Locale): Promise<LocaleDictionary> {
  const normalized = normalizeLocale(locale);
  const cached = LOADED_DICTIONARIES[normalized];
  if (cached) return cached;
  if (normalized === 'en') return en;

  const inflight = INFLIGHT_LOADS[normalized];
  if (inflight) return inflight;

  const promise = LOCALE_LOADERS[normalized]()
    .then((dict) => {
      LOADED_DICTIONARIES[normalized] = dict;
      delete INFLIGHT_LOADS[normalized];
      return dict;
    })
    .catch((err) => {
      delete INFLIGHT_LOADS[normalized];
      throw err;
    });
  INFLIGHT_LOADS[normalized] = promise;
  return promise;
}

export async function preloadInitialLocale(): Promise<Locale> {
  const initial = detectInitialLocale();
  setActiveLocale(initial);
  if (typeof document !== 'undefined') {
    document.documentElement.lang = initial;
  }
  try {
    await loadLocaleDictionary(initial);
  } catch {
    // Keep English fallback safely if dynamic chunk load fails
  }
  return initial;
}

export function translate(
  key: I18nKey,
  params?: Record<string, string | number | null | undefined>,
  locale: Locale = activeLocale,
): string {
  const dict = LOADED_DICTIONARIES[locale] ?? en;
  let template = dict[key] ?? en[key] ?? key;
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      template = template.replaceAll(`{${k}}`, v === null || v === undefined ? '' : String(v));
    }
  }
  return template;
}
