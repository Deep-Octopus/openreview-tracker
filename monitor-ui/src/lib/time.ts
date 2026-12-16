import type { ProgressEvent } from '../types';
import type { I18nKey } from '../i18n/locales/en';
import { getActiveLocale, setActiveLocale, translate } from '../i18n/store';
import type { Locale } from '../i18n/types';

export type SupportedLocale = Locale;

export const APP_TIMEZONE = 'Asia/Shanghai';
export const TIMEZONE_STORAGE_KEY = 'orm.timezone';

export const DISPLAY_TIMEZONE_OPTIONS: Array<{ value: string; labelKey: I18nKey }> = [
  { value: 'auto', labelKey: 'tz.auto' },
  { value: 'Asia/Shanghai', labelKey: 'tz.shanghai' },
  { value: 'UTC', labelKey: 'tz.utc' },
  { value: 'America/New_York', labelKey: 'tz.newYork' },
  { value: 'America/Los_Angeles', labelKey: 'tz.losAngeles' },
  { value: 'Europe/London', labelKey: 'tz.london' },
  { value: 'Europe/Berlin', labelKey: 'tz.berlin' },
  { value: 'Asia/Tokyo', labelKey: 'tz.tokyo' },
  { value: 'Asia/Singapore', labelKey: 'tz.singapore' },
  { value: 'Australia/Sydney', labelKey: 'tz.sydney' },
];

let currentTimezonePref: string | null = null;

export function setTimeLocale(locale: SupportedLocale): void {
  setActiveLocale(locale);
}

export function getTimeLocale(): SupportedLocale {
  return getActiveLocale();
}

export function getBrowserTimeZone(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (tz && typeof tz === 'string') return tz;
  } catch {
    // Fallback below
  }
  return APP_TIMEZONE;
}

export function getStoredTimeZonePreference(): string {
  if (currentTimezonePref !== null) return currentTimezonePref;
  if (typeof window !== 'undefined') {
    try {
      const saved = window.localStorage.getItem(TIMEZONE_STORAGE_KEY);
      if (saved && saved.trim()) {
        currentTimezonePref = saved.trim();
        return currentTimezonePref;
      }
    } catch {
      // Ignore storage access errors
    }
  }
  currentTimezonePref = 'auto';
  return currentTimezonePref;
}

export function setDisplayTimeZone(tz: string): void {
  const cleaned = tz && tz.trim() ? tz.trim() : 'auto';
  currentTimezonePref = cleaned;
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(TIMEZONE_STORAGE_KEY, cleaned);
    } catch {
      // Ignore storage errors
    }
  }
}

export function getDisplayTimeZone(prefOverride?: string): string {
  const pref = prefOverride ?? getStoredTimeZonePreference();
  if (!pref || pref === 'auto') {
    return getBrowserTimeZone();
  }
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: pref });
    return pref;
  } catch {
    return getBrowserTimeZone();
  }
}

export function formatTimeZoneTag(tz: string, locale: SupportedLocale = getTimeLocale()): string {
  if (tz === 'Asia/Shanghai') {
    return translate('tz.tagShanghai', undefined, locale);
  }
  if (tz === 'UTC' || tz === 'Etc/UTC') return 'UTC';
  return tz;
}

export interface TimeFormatOptions {
  timeZone?: string;
  locale?: SupportedLocale;
}

function intlLocaleTag(locale: SupportedLocale): string {
  switch (locale) {
    case 'zh-CN':
      return 'zh-CN';
    case 'zh-TW':
      return 'zh-TW';
    case 'ja':
      return 'ja-JP';
    case 'ko':
      return 'ko-KR';
    case 'de':
      return 'de-DE';
    default:
      return 'en-GB';
  }
}

export function formatTime(seconds: number, opts?: TimeFormatOptions): string {
  const locale = opts?.locale ?? getTimeLocale();
  const tz = opts?.timeZone ? getDisplayTimeZone(opts.timeZone) : getDisplayTimeZone();
  const formatted = new Intl.DateTimeFormat(intlLocaleTag(locale), {
    timeZone: tz,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).format(new Date(seconds * 1000));
  const tzLabel = formatTimeZoneTag(tz, locale);
  const fullWidth = locale === 'zh-CN' || locale === 'zh-TW' || locale === 'ja';
  return fullWidth ? `${formatted}（${tzLabel}）` : `${formatted} (${tzLabel})`;
}

export function formatClockInZone(seconds: number, timeZone?: string): string {
  const tz = timeZone ? getDisplayTimeZone(timeZone) : getDisplayTimeZone();
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: tz,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(new Date(seconds * 1000));
}

export function formatClockShanghai(seconds: number): string {
  return formatClockInZone(seconds, APP_TIMEZONE);
}

export function calendarDate(seconds: number, timezone?: string): string {
  const tz = timezone || getDisplayTimeZone();
  let offset: number | undefined;
  if (tz === 'AoE') {
    offset = -12 * 60;
  } else {
    const match = /^UTC([+-])(\d{1,2}):?(\d{2})$/.exec(tz);
    if (match) {
      offset = (match[1] === '-' ? -1 : 1) * (Number(match[2]) * 60 + Number(match[3]));
    }
  }
  if (offset !== undefined) {
    return new Date((seconds + offset * 60) * 1000).toISOString().slice(0, 10);
  }
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: tz,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date(seconds * 1000));
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

export function dateLabel(event: ProgressEvent, opts?: TimeFormatOptions): string {
  const locale = opts?.locale ?? getTimeLocale();
  if (event.precision === 'timestamp' && typeof event.at === 'number' && Number.isFinite(event.at)) {
    return formatTime(event.at, opts);
  }
  const sourceZone = event.timezone
    ? event.timezone === 'Asia/Shanghai'
      ? formatTimeZoneTag('Asia/Shanghai', locale)
      : event.timezone === 'Asia/Taipei'
        ? 'UTC+8'
        : event.timezone
    : '';
  if (sourceZone) {
    return translate('time.dateOnlySource', { date: event.date || '', zone: sourceZone }, locale);
  }
  return translate('time.dateOnlyUnknown', { date: event.date || '' }, locale);
}

export interface CountdownResult {
  state: 'reached' | 'today' | 'upcoming' | 'unknown';
  text: string;
  hint: string;
  remainingSeconds: number | null;
}

export function countdown(
  event: ProgressEvent | null | undefined,
  now: number,
  opts?: TimeFormatOptions,
): CountdownResult {
  const locale = opts?.locale ?? getTimeLocale();
  const displayTz = opts?.timeZone ? getDisplayTimeZone(opts.timeZone) : getDisplayTimeZone();

  if (!event) {
    return {
      state: 'unknown',
      text: translate('time.tba', undefined, locale),
      hint: translate('time.tbaHint', undefined, locale),
      remainingSeconds: null,
    };
  }
  if (event.precision === 'timestamp' && typeof event.at === 'number' && Number.isFinite(event.at)) {
    const remaining = Math.ceil(event.at - now);
    if (remaining <= 0) {
      return {
        state: 'reached',
        text: translate('time.reached', undefined, locale),
        hint: translate('time.reachedHint', undefined, locale),
        remainingSeconds: 0,
      };
    }
    const days = Math.floor(remaining / 86400);
    const hours = Math.floor((remaining % 86400) / 3600);
    const minutes = Math.floor((remaining % 3600) / 60);
    const seconds = remaining % 60;
    const pad = (v: number) => String(v).padStart(2, '0');
    const hms = `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
    const tzTag = formatTimeZoneTag(displayTz, locale);
    const tzDisplay = tzTag !== displayTz ? `${tzTag} (${displayTz})` : displayTz;
    return {
      state: 'upcoming',
      text: translate('time.countdownText', { days, hms }, locale),
      hint: translate('time.countdownHint', { tz: tzDisplay }, locale),
      remainingSeconds: remaining,
    };
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(event.date || '')) {
    return {
      state: 'unknown',
      text: translate('time.tba', undefined, locale),
      hint: translate('time.tbaHint', undefined, locale),
      remainingSeconds: null,
    };
  }
  const today = calendarDate(now, event.timezone || displayTz);
  const days = Math.round(
    (Date.parse(`${event.date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000,
  );
  const tzLabel = formatTimeZoneTag(displayTz, locale);
  const basis = event.timezone
    ? translate('time.basisSource', { tz: event.timezone }, locale)
    : translate('time.basisEstimated', { tz: tzLabel }, locale);
  return {
    state: days < 0 ? 'reached' : days === 0 ? 'today' : 'upcoming',
    text:
      days < 0
        ? translate('time.datePassed', undefined, locale)
        : days === 0
          ? translate('time.today', undefined, locale)
          : translate('time.inDays', { days }, locale),
    hint: translate('time.dateOnlyHint', { basis }, locale),
    remainingSeconds: days < 0 ? 0 : days * 86400,
  };
}

export function sameEvent(a: ProgressEvent | null | undefined, b: ProgressEvent | null | undefined): boolean {
  return !!a && !!b && a.key === b.key && a.at === b.at && a.date === b.date;
}

export function eventState(
  event: ProgressEvent,
  next: ProgressEvent | null | undefined,
  now: number,
  opts?: TimeFormatOptions,
): 'past' | 'next' | 'future' {
  if (countdown(event, now, opts).state === 'reached') return 'past';
  return sameEvent(event, next) ? 'next' : 'future';
}

export function timeAgo(timestamp: number | null | undefined, now: number, opts?: TimeFormatOptions): string {
  const locale = opts?.locale ?? getTimeLocale();
  if (!timestamp) return translate('time.notChecked', undefined, locale);
  const seconds = Math.max(0, now - timestamp);
  if (seconds < 60) return translate('time.justNow', undefined, locale);
  if (seconds < 3600) {
    const mins = Math.floor(seconds / 60);
    return translate('time.minsAgo', { count: mins }, locale);
  }
  if (seconds < 86400) {
    const hrs = Math.floor(seconds / 3600);
    return translate('time.hrsAgo', { count: hrs }, locale);
  }
  return calendarDate(timestamp, opts?.timeZone);
}

export function formatShortDate(timestamp: number | null | undefined, timeZone?: string): string {
  if (!timestamp) return '—';
  return calendarDate(timestamp, timeZone);
}

export function formatAverage(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  return Number(value).toFixed(2);
}

export function displayValue(value: unknown, locale: SupportedLocale = getTimeLocale()): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return translate(value ? 'common.yes' : 'common.no', undefined, locale);
  if (Array.isArray(value)) return value.map((v) => displayValue(v, locale)).join('\n');
  if (typeof value === 'object') return JSON.stringify(value, null, 2);
  return String(value);
}
