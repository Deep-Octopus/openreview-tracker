import type { ProgressEvent } from '../types';

export type SupportedLocale = 'zh-CN' | 'en';

export const APP_TIMEZONE = 'Asia/Shanghai';
export const TIMEZONE_STORAGE_KEY = 'orm.timezone';

export const DISPLAY_TIMEZONE_OPTIONS: Array<{ value: string; labelZh: string; labelEn: string }> = [
  { value: 'auto', labelZh: '自动（浏览器本地时区）', labelEn: 'Auto (Browser Local)' },
  { value: 'Asia/Shanghai', labelZh: 'Asia/Shanghai (北京时间 UTC+8)', labelEn: 'Asia/Shanghai (UTC+8)' },
  { value: 'UTC', labelZh: 'UTC (协调世界时)', labelEn: 'UTC (Coordinated Universal Time)' },
  { value: 'America/New_York', labelZh: 'America/New_York (美东时间)', labelEn: 'America/New_York (US Eastern)' },
  { value: 'America/Los_Angeles', labelZh: 'America/Los_Angeles (美西时间)', labelEn: 'America/Los_Angeles (US Pacific)' },
  { value: 'Europe/London', labelZh: 'Europe/London (伦敦时间)', labelEn: 'Europe/London (UK)' },
  { value: 'Europe/Berlin', labelZh: 'Europe/Berlin (中欧时间)', labelEn: 'Europe/Berlin (CET/CEST)' },
  { value: 'Asia/Tokyo', labelZh: 'Asia/Tokyo (东京时间 UTC+9)', labelEn: 'Asia/Tokyo (JST UTC+9)' },
  { value: 'Asia/Singapore', labelZh: 'Asia/Singapore (新加坡时间 UTC+8)', labelEn: 'Asia/Singapore (SGT UTC+8)' },
  { value: 'Australia/Sydney', labelZh: 'Australia/Sydney (悉尼时间)', labelEn: 'Australia/Sydney (AEST/AEDT)' },
];

let currentLocale: SupportedLocale = 'zh-CN';
let currentTimezonePref: string | null = null;

export function setTimeLocale(locale: SupportedLocale): void {
  currentLocale = locale;
}

export function getTimeLocale(): SupportedLocale {
  return currentLocale;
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

export function formatTimeZoneTag(tz: string, locale: SupportedLocale = currentLocale): string {
  if (tz === 'Asia/Shanghai') {
    return locale === 'zh-CN' ? '北京时间' : 'Asia/Shanghai';
  }
  if (tz === 'UTC' || tz === 'Etc/UTC') return 'UTC';
  return tz;
}

export interface TimeFormatOptions {
  timeZone?: string;
  locale?: SupportedLocale;
}

export function formatTime(seconds: number, opts?: TimeFormatOptions): string {
  const locale = opts?.locale ?? currentLocale;
  const tz = opts?.timeZone ? getDisplayTimeZone(opts.timeZone) : getDisplayTimeZone();
  const formatted = new Intl.DateTimeFormat(locale === 'zh-CN' ? 'zh-CN' : 'en-GB', {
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
  return locale === 'zh-CN' ? `${formatted}（${tzLabel}）` : `${formatted} (${tzLabel})`;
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
  const locale = opts?.locale ?? currentLocale;
  if (event.precision === 'timestamp' && typeof event.at === 'number' && Number.isFinite(event.at)) {
    return formatTime(event.at, opts);
  }
  const sourceZoneMap: Record<string, string> =
    locale === 'zh-CN'
      ? { 'Asia/Taipei': 'UTC+8', 'Asia/Shanghai': '北京时间' }
      : { 'Asia/Taipei': 'UTC+8', 'Asia/Shanghai': 'Asia/Shanghai (UTC+8)' };
  const sourceZone = event.timezone ? sourceZoneMap[event.timezone] || event.timezone : '';
  if (locale === 'zh-CN') {
    return `${event.date || ''}${
      sourceZone ? `（来源时区 ${sourceZone}，未注明时刻）` : '（未注明时刻和时区）'
    }`;
  }
  return `${event.date || ''}${
    sourceZone ? ` (source TZ ${sourceZone}, date-only)` : ' (date-only, TZ unspecified)'
  }`;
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
  const locale = opts?.locale ?? currentLocale;
  const displayTz = opts?.timeZone ? getDisplayTimeZone(opts.timeZone) : getDisplayTimeZone();
  const isZh = locale === 'zh-CN';

  if (!event) {
    return {
      state: 'unknown',
      text: isZh ? '时间待公布' : 'TBA',
      hint: isZh ? '补充会议日程后自动显示倒计时。' : 'Add conference milestones to show a countdown.',
      remainingSeconds: null,
    };
  }
  if (event.precision === 'timestamp' && typeof event.at === 'number' && Number.isFinite(event.at)) {
    const remaining = Math.ceil(event.at - now);
    if (remaining <= 0) {
      return {
        state: 'reached',
        text: isZh ? '已到计划时间' : 'Reached',
        hint: isZh
          ? '等待最新进展；请以会议实际公布为准。'
          : 'Planned time reached; refer to official announcements.',
        remainingSeconds: 0,
      };
    }
    const days = Math.floor(remaining / 86400);
    const hours = Math.floor((remaining % 86400) / 3600);
    const minutes = Math.floor((remaining % 3600) / 60);
    const seconds = remaining % 60;
    const pad = (v: number) => String(v).padStart(2, '0');
    const tzLabel = formatTimeZoneTag(displayTz, locale);
    return {
      state: 'upcoming',
      text: isZh
        ? `${days} 天 ${pad(hours)}:${pad(minutes)}:${pad(seconds)}`
        : `${days}d ${pad(hours)}:${pad(minutes)}:${pad(seconds)}`,
      hint: isZh
        ? `时 / 分 / 秒 · ${tzLabel}（${displayTz}）`
        : `HH:MM:SS · ${displayTz}`,
      remainingSeconds: remaining,
    };
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(event.date || '')) {
    return {
      state: 'unknown',
      text: isZh ? '时间待公布' : 'TBA',
      hint: isZh ? '补充会议日程后自动显示倒计时。' : 'Add conference milestones to show a countdown.',
      remainingSeconds: null,
    };
  }
  const today = calendarDate(now, event.timezone || displayTz);
  const days = Math.round(
    (Date.parse(`${event.date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000,
  );
  const tzLabel = formatTimeZoneTag(displayTz, locale);
  const basis = event.timezone
    ? isZh
      ? '按来源时区的日历日期计算'
      : `Based on calendar date in ${event.timezone}`
    : isZh
      ? `未注明时区，按 ${tzLabel} 日期估算`
      : `Timezone unspecified; estimated in ${displayTz}`;
  return {
    state: days < 0 ? 'reached' : days === 0 ? 'today' : 'upcoming',
    text:
      days < 0
        ? isZh
          ? '已过计划日期'
          : 'Date passed'
        : days === 0
          ? isZh
            ? '今天'
            : 'Today'
          : isZh
            ? `还有 ${days} 天`
            : `In ${days}d`,
    hint: isZh ? `仅公布日期，不计时分秒 · ${basis}` : `Date-only milestone · ${basis}`,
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
  const locale = opts?.locale ?? currentLocale;
  const isZh = locale === 'zh-CN';
  if (!timestamp) return isZh ? '尚未成功检查' : 'Not checked yet';
  const seconds = Math.max(0, now - timestamp);
  if (seconds < 60) return isZh ? '刚刚' : 'Just now';
  if (seconds < 3600) {
    const mins = Math.floor(seconds / 60);
    return isZh ? `${mins} 分钟前` : `${mins}m ago`;
  }
  if (seconds < 86400) {
    const hrs = Math.floor(seconds / 3600);
    return isZh ? `${hrs} 小时前` : `${hrs}h ago`;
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

export function displayValue(value: unknown, locale: SupportedLocale = currentLocale): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return locale === 'zh-CN' ? (value ? '是' : '否') : value ? 'Yes' : 'No';
  if (Array.isArray(value)) return value.map((v) => displayValue(v, locale)).join('\n');
  if (typeof value === 'object') return JSON.stringify(value, null, 2);
  return String(value);
}
