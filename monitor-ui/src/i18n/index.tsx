import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { zh, type I18nKey } from './zh';
import { en } from './en';
import {
  getDisplayTimeZone,
  getStoredTimeZonePreference,
  setDisplayTimeZone,
  setTimeLocale,
  type SupportedLocale,
} from '../lib/time';

export type Locale = SupportedLocale;
export type { I18nKey };

const LOCALE_STORAGE_KEY = 'orm.locale';

const DICTIONARIES: Record<Locale, Record<I18nKey, string>> = {
  'zh-CN': zh,
  en,
};

let activeLocale: Locale = 'zh-CN';

export function detectInitialLocale(): Locale {
  if (typeof window !== 'undefined') {
    try {
      const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
      if (saved === 'zh-CN' || saved === 'en') {
        return saved;
      }
    } catch {
      // Ignore storage access errors
    }
    const navLang = (window.navigator?.language || '').toLowerCase();
    if (navLang.startsWith('zh')) return 'zh-CN';
    if (navLang) return 'en';
  }
  return 'zh-CN';
}

export function getActiveLocale(): Locale {
  return activeLocale;
}

export function setActiveLocale(next: Locale): void {
  activeLocale = next;
  setTimeLocale(next);
}

export function translate(
  key: I18nKey,
  params?: Record<string, string | number | null | undefined>,
  locale: Locale = activeLocale,
): string {
  const dict = DICTIONARIES[locale] ?? zh;
  let template = dict[key] ?? zh[key] ?? key;
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      template = template.replaceAll(`{${k}}`, v === null || v === undefined ? '' : String(v));
    }
  }
  return template;
}

interface I18nContextValue {
  locale: Locale;
  isZh: boolean;
  setLocale: (next: Locale) => void;
  toggleLocale: () => void;
  t: (key: I18nKey, params?: Record<string, string | number | null | undefined>) => string;
  timezonePref: string;
  resolvedTimezone: string;
  setTimezonePref: (tz: string) => void;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => {
    const initial = detectInitialLocale();
    setActiveLocale(initial);
    return initial;
  });
  const [timezonePref, setTimezonePrefState] = useState<string>(() => getStoredTimeZonePreference());

  useEffect(() => {
    setActiveLocale(locale);
    if (typeof document !== 'undefined') {
      document.documentElement.lang = locale;
    }
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
    } catch {
      // Ignore storage errors
    }
  }, [locale]);

  // Keep multiple desktop windows (main window & tray popover) synchronized on language/timezone changes.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onStorage = (ev: StorageEvent) => {
      if (ev.key === LOCALE_STORAGE_KEY && (ev.newValue === 'zh-CN' || ev.newValue === 'en')) {
        setActiveLocale(ev.newValue);
        setLocaleState(ev.newValue);
      } else if (ev.key === 'orm.timezone') {
        const nextTz = getStoredTimeZonePreference();
        setDisplayTimeZone(nextTz);
        setTimezonePrefState(nextTz);
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const setLocale = useCallback((next: Locale) => {
    setActiveLocale(next);
    setLocaleState(next);
  }, []);

  const toggleLocale = useCallback(() => {
    setLocale(locale === 'zh-CN' ? 'en' : 'zh-CN');
  }, [locale, setLocale]);

  const setTimezonePref = useCallback((tz: string) => {
    setDisplayTimeZone(tz);
    setTimezonePrefState(tz);
  }, []);

  const t = useCallback(
    (key: I18nKey, params?: Record<string, string | number | null | undefined>) =>
      translate(key, params, locale),
    [locale],
  );

  const resolvedTimezone = useMemo(
    () => getDisplayTimeZone(timezonePref),
    [timezonePref],
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      isZh: locale === 'zh-CN',
      setLocale,
      toggleLocale,
      t,
      timezonePref,
      resolvedTimezone,
      setTimezonePref,
    }),
    [locale, setLocale, toggleLocale, t, timezonePref, resolvedTimezone, setTimezonePref],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    return {
      locale: activeLocale,
      isZh: activeLocale === 'zh-CN',
      setLocale: setActiveLocale,
      toggleLocale: () => setActiveLocale(activeLocale === 'zh-CN' ? 'en' : 'zh-CN'),
      t: (key, params) => translate(key, params, activeLocale),
      timezonePref: getStoredTimeZonePreference(),
      resolvedTimezone: getDisplayTimeZone(),
      setTimezonePref: setDisplayTimeZone,
    };
  }
  return ctx;
}
