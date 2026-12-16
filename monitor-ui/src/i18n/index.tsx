import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { I18nKey, LocaleDictionary } from './locales/en';
import {
  DEFAULT_LOCALE,
  LOCALE_OPTIONS,
  SUPPORTED_LOCALES,
  detectLocaleFromList,
  matchSupportedLocale,
  normalizeLocale,
  type Locale,
  type LocaleOption,
} from './types';
import {
  LOCALE_STORAGE_KEY,
  detectBrowserLocale,
  detectInitialLocale,
  getActiveLocale,
  getSavedLocale,
  isLocaleLoaded,
  loadLocaleDictionary,
  preloadInitialLocale,
  registerLocaleDictionary,
  saveLocalePreference,
  setActiveLocale,
  translate,
} from './store';
import { apiPatch } from '../lib/api';
import { setDesktopLanguage } from '../lib/desktop';
import {
  getDisplayTimeZone,
  getStoredTimeZonePreference,
  setDisplayTimeZone,
} from '../lib/time';

export {
  DEFAULT_LOCALE,
  LOCALE_OPTIONS,
  LOCALE_STORAGE_KEY,
  SUPPORTED_LOCALES,
  detectBrowserLocale,
  detectInitialLocale,
  detectLocaleFromList,
  getActiveLocale,
  getSavedLocale,
  isLocaleLoaded,
  loadLocaleDictionary,
  matchSupportedLocale,
  normalizeLocale,
  preloadInitialLocale,
  registerLocaleDictionary,
  saveLocalePreference,
  setActiveLocale,
  translate,
};
export type { I18nKey, Locale, LocaleDictionary, LocaleOption };

export interface SetLocaleOptions {
  persistBackend?: boolean;
  syncDesktop?: boolean;
}

interface I18nContextValue {
  locale: Locale;
  setLocale: (next: Locale, opts?: SetLocaleOptions) => void;
  syncLocaleFromBackend: (backendLang: string | null | undefined) => void;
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
  const [dictVersion, setDictVersion] = useState(0);
  const [timezonePref, setTimezonePrefState] = useState<string>(() => getStoredTimeZonePreference());
  const userSwitchedRef = useRef(false);
  const syncedDesktopBootRef = useRef(false);
  const backendSyncedRef = useRef(false);

  // Ensure the active locale dictionary is loaded (handles mount without preloadInitialLocale).
  useEffect(() => {
    let cancelled = false;
    setActiveLocale(locale);
    if (typeof document !== 'undefined') {
      document.documentElement.lang = locale;
    }
    if (!isLocaleLoaded(locale)) {
      void loadLocaleDictionary(locale)
        .then(() => {
          if (!cancelled) setDictVersion((v) => v + 1);
        })
        .catch(() => {
          // Keep English fallback
        });
    }
    if (!syncedDesktopBootRef.current) {
      syncedDesktopBootRef.current = true;
      void setDesktopLanguage(locale);
    }
    return () => {
      cancelled = true;
    };
  }, [locale]);

  // Keep multiple desktop windows (main window & tray popover) synchronized on language/timezone changes.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onStorage = (ev: StorageEvent) => {
      if (ev.key === LOCALE_STORAGE_KEY && ev.newValue) {
        const matched = matchSupportedLocale(ev.newValue);
        if (matched) {
          void loadLocaleDictionary(matched)
            .catch(() => undefined)
            .finally(() => {
              setActiveLocale(matched);
              setLocaleState(matched);
              setDictVersion((v) => v + 1);
            });
        }
      } else if (ev.key === 'orm.timezone') {
        const nextTz = getStoredTimeZonePreference();
        setDisplayTimeZone(nextTz);
        setTimezonePrefState(nextTz);
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const setLocale = useCallback((next: Locale, opts?: SetLocaleOptions) => {
    const normalized = normalizeLocale(next);
    userSwitchedRef.current = true;
    saveLocalePreference(normalized);
    void loadLocaleDictionary(normalized)
      .catch(() => undefined)
      .finally(() => {
        setActiveLocale(normalized);
        setLocaleState(normalized);
        setDictVersion((v) => v + 1);
        if (typeof document !== 'undefined') {
          document.documentElement.lang = normalized;
        }
      });
    if (opts?.syncDesktop !== false) {
      void setDesktopLanguage(normalized);
    }
    if (opts?.persistBackend !== false) {
      void apiPatch('settings', { language: normalized }, { suppressUnauthorized: true }).catch(() => {
        // Ignore unauthenticated (AuthPage) or transient network errors; synced once authenticated.
      });
    }
  }, []);

  const syncLocaleFromBackend = useCallback((backendLang: string | null | undefined) => {
    if (backendSyncedRef.current || userSwitchedRef.current) return;
    backendSyncedRef.current = true;
    const savedLocal = getSavedLocale();
    const matchedBackend = matchSupportedLocale(backendLang);

    if (matchedBackend && !savedLocal) {
      saveLocalePreference(matchedBackend);
      void loadLocaleDictionary(matchedBackend)
        .catch(() => undefined)
        .finally(() => {
          setActiveLocale(matchedBackend);
          setLocaleState(matchedBackend);
          setDictVersion((v) => v + 1);
        });
      void setDesktopLanguage(matchedBackend);
      return;
    }

    if (savedLocal && !matchedBackend) {
      void apiPatch('settings', { language: savedLocal }, { suppressUnauthorized: true }).catch(() => {
        // Silent background sync
      });
      void setDesktopLanguage(savedLocal);
      return;
    }

    if (matchedBackend && savedLocal && matchedBackend !== savedLocal) {
      // Respect the explicit local preference if changed before auth, and align backend
      void apiPatch('settings', { language: savedLocal }, { suppressUnauthorized: true }).catch(() => {
        // Silent background sync
      });
      void setDesktopLanguage(savedLocal);
    }
  }, []);

  const setTimezonePref = useCallback((tz: string) => {
    setDisplayTimeZone(tz);
    setTimezonePrefState(tz);
  }, []);

  const t = useCallback(
    (key: I18nKey, params?: Record<string, string | number | null | undefined>) => {
      void dictVersion;
      return translate(key, params, locale);
    },
    [locale, dictVersion],
  );

  const resolvedTimezone = useMemo(
    () => getDisplayTimeZone(timezonePref),
    [timezonePref],
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      setLocale,
      syncLocaleFromBackend,
      t,
      timezonePref,
      resolvedTimezone,
      setTimezonePref,
    }),
    [locale, setLocale, syncLocaleFromBackend, t, timezonePref, resolvedTimezone, setTimezonePref],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    const active = getActiveLocale();
    return {
      locale: active,
      setLocale: (next) => setActiveLocale(next),
      syncLocaleFromBackend: () => undefined,
      t: (key, params) => translate(key, params, active),
      timezonePref: getStoredTimeZonePreference(),
      resolvedTimezone: getDisplayTimeZone(),
      setTimezonePref: setDisplayTimeZone,
    };
  }
  return ctx;
}
