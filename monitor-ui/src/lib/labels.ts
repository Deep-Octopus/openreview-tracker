import type { AccountFailoverInfo, AccountInfo, ArchiveOutcome, CheckError, MonitorItem } from '../types';
import { countdown, getTimeLocale, type SupportedLocale } from './time';

export const OUTCOME_OPTIONS: Array<{
  value: Exclude<ArchiveOutcome, null>;
  label: string;
  labelEn: string;
  tone: 'good' | 'danger' | 'muted' | 'info';
}> = [
  { value: 'accepted', label: '已录用', labelEn: 'Accepted', tone: 'good' },
  { value: 'rejected', label: '未录用', labelEn: 'Rejected', tone: 'danger' },
  { value: 'withdrawn', label: '已撤稿', labelEn: 'Withdrawn', tone: 'muted' },
  { value: 'completed', label: '已完成', labelEn: 'Completed', tone: 'info' },
];

export function outcomeOptionsForLocale(locale: SupportedLocale = getTimeLocale()) {
  return OUTCOME_OPTIONS.map((item) => ({
    value: item.value,
    label: locale === 'en' ? item.labelEn : item.label,
    tone: item.tone,
  }));
}

export function outcomeMeta(
  outcome: ArchiveOutcome,
  locale: SupportedLocale = getTimeLocale(),
): { label: string; tone: 'good' | 'danger' | 'muted' | 'info' } {
  const found = OUTCOME_OPTIONS.find((item) => item.value === outcome);
  if (found) {
    return { label: locale === 'en' ? found.labelEn : found.label, tone: found.tone };
  }
  return { label: locale === 'en' ? 'Archived' : '已归档', tone: 'muted' };
}

export function checkFailureText(error: CheckError, locale: SupportedLocale = getTimeLocale()): string {
  const isEn = locale === 'en';
  if (error.category === 'mfa_required') {
    return isEn
      ? 'OpenReview requires two-factor verification · Background logins are paused to avoid rate limits; complete 2FA in Settings.'
      : 'OpenReview 要求完成双因素验证 · 后台已暂停该账号登录请求以避免限流，请前往设置完成 2FA 验证。';
  }
  const parts = [error.summary, error.endpoint];
  if (error.http_status) parts.push(`HTTP ${error.http_status}`);
  if (error.retry_after) {
    parts.push(isEn ? `Retry in ${Math.ceil(error.retry_after)}s` : `建议等待 ${Math.ceil(error.retry_after)} 秒后重试`);
  }
  if (error.category === 'rate_limit') {
    return isEn
      ? `${parts.join(' · ')}; backing off automatically.`
      : `${parts.join(' · ')}；后台已按冷却窗口退避等待。`;
  }
  return isEn
    ? `${parts.join(' · ')}; background retries will continue.`
    : `${parts.join(' · ')}；后台将持续重试。`;
}

const FAILOVER_NOTICE_WINDOW_SECONDS = 7 * 86400;

export function isRecentAccountFailover(
  failover: AccountFailoverInfo | null | undefined,
  now: number,
): failover is AccountFailoverInfo {
  if (!failover || typeof failover.switched_at !== 'number' || !Number.isFinite(failover.switched_at)) {
    return false;
  }
  return now - failover.switched_at <= FAILOVER_NOTICE_WINDOW_SECONDS;
}

export function accountFailoverText(
  failover: AccountFailoverInfo,
  locale: SupportedLocale = getTimeLocale(),
): string {
  const isEn = locale === 'en';
  const from = failover.from_label || (isEn ? 'previous account' : '原账号');
  const to = failover.to_label || (isEn ? 'backup account' : '备用账号');
  if (isEn) {
    if (failover.reason === 'mfa_required') {
      return `Previous account (${from}) needed 2FA; switched automatically to ${to}.`;
    }
    if (failover.reason === 'permission') {
      return `Previous account (${from}) lacked read access; switched automatically to ${to}.`;
    }
    return `Previous account (${from}) session expired; switched automatically to ${to}.`;
  }
  if (failover.reason === 'mfa_required') {
    return `原账号（${from}）需重新验证，已自动切换至 ${to} 继续监控`;
  }
  if (failover.reason === 'permission') {
    return `原账号（${from}）无读取权限，已自动切换至 ${to} 继续监控`;
  }
  return `原账号（${from}）会话失效，已自动切换至 ${to} 继续监控`;
}

export function accountSessionBadge(
  acc: Pick<AccountInfo, 'auth_status' | 'expires_at' | 'mfa_blocked'>,
  now: number,
  locale: SupportedLocale = getTimeLocale(),
): { label: string; tone: 'good' | 'warn' | 'muted' } {
  const isEn = locale === 'en';
  if (acc.auth_status === 'authenticated') {
    const remaining = acc.expires_at ? Math.max(0, acc.expires_at - now) : 0;
    if (remaining >= 86400) {
      const days = Math.max(1, Math.floor(remaining / 86400));
      return { label: isEn ? `Active · ${days}d left` : `会话有效 · 剩余 ${days} 天`, tone: 'good' };
    }
    if (remaining >= 3600) {
      const hours = Math.max(1, Math.floor(remaining / 3600));
      return { label: isEn ? `Active · ${hours}h left` : `会话有效 · 剩余 ${hours} 小时`, tone: 'good' };
    }
    if (remaining > 0) {
      const mins = Math.max(1, Math.ceil(remaining / 60));
      return { label: isEn ? `Expiring · ${mins}m left` : `会话即将过期 · 剩余 ${mins} 分钟`, tone: 'warn' };
    }
    return { label: isEn ? 'Active' : '会话有效', tone: 'good' };
  }
  if (acc.auth_status === 'mfa_required' || acc.mfa_blocked) {
    return {
      label: isEn ? '2FA Required (login paused)' : '需要 2FA 验证（后台已暂停登录）',
      tone: 'warn',
    };
  }
  return { label: isEn ? 'Unverified' : '未验证', tone: 'muted' };
}

export function progressBasisLabel(basis?: string, locale: SupportedLocale = getTimeLocale()): string {
  const map: Record<string, { zh: string; en: string }> = {
    openreview: { zh: 'OpenReview 窗口', en: 'OpenReview Window' },
    official: { zh: '官方日程推算', en: 'Official Schedule' },
    manual: { zh: '手动日程推算', en: 'Manual Schedule' },
    records: { zh: '可见记录', en: 'Visible Notes' },
  };
  const found = basis ? map[basis] : undefined;
  if (found) return locale === 'en' ? found.en : found.zh;
  return locale === 'en' ? 'Stage Pending' : '阶段待确认';
}

export function canonicalVenueId(monitor: Pick<MonitorItem, 'venue_id' | 'progress'>): string {
  const raw = monitor.progress?.venue_id || monitor.venue_id || '';
  return raw.replace(/\/(Submission|Blind_Submission)$/, '');
}

export function primaryScoreAverage(monitor: MonitorItem): number | null {
  const summary = monitor.score_summary;
  if (!summary) return null;
  if (typeof summary.average === 'number' && Number.isFinite(summary.average)) {
    return summary.average;
  }
  if (summary.groups?.length === 1 && typeof summary.groups[0].average === 'number') {
    return summary.groups[0].average;
  }
  return null;
}

export function primaryScoreScale(monitor: MonitorItem): number | null {
  const summary = monitor.score_summary;
  if (!summary) return null;
  if (typeof summary.scale === 'number') return summary.scale;
  if (summary.groups?.length === 1 && typeof summary.groups[0].scale === 'number') {
    return summary.groups[0].scale;
  }
  return null;
}

export type ActiveStatusFilter = 'all' | 'scored' | 'unscored' | 'error' | 'archive_suggested';
export type DashboardSort = 'venue' | 'updated' | 'score_desc' | 'next_event';

export function filterActiveMonitors(
  monitors: MonitorItem[],
  query: string,
  venueFilter: string,
  statusFilter: ActiveStatusFilter,
): MonitorItem[] {
  const q = query.trim().toLowerCase();
  return monitors.filter((m) => {
    if (m.status === 'archived') return false;
    if (venueFilter !== 'all' && (m.venue_id || m.venue) !== venueFilter) return false;
    if (q) {
      const hay = `${m.title} ${m.venue} ${m.id} ${m.submission_number ?? ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (statusFilter === 'scored') {
      const hasAnyScore =
        (m.score_summary?.scored_count ?? 0) > 0 ||
        (m.score_summary?.subscore_averages?.length ?? 0) > 0;
      return hasAnyScore;
    }
    if (statusFilter === 'unscored') {
      const hasAnyScore =
        (m.score_summary?.scored_count ?? 0) > 0 ||
        (m.score_summary?.subscore_averages?.length ?? 0) > 0;
      return !hasAnyScore;
    }
    if (statusFilter === 'error') {
      return m.failures > 0 || Boolean(m.last_error && !m.last_error.resolved_at);
    }
    if (statusFilter === 'archive_suggested') {
      return Boolean(m.archive_suggested);
    }
    return true;
  });
}

export function sortMonitors(monitors: MonitorItem[], sortBy: DashboardSort, now: number): MonitorItem[] {
  const copy = [...monitors];
  if (sortBy === 'updated') {
    return copy.sort((a, b) => (b.last_success ?? 0) - (a.last_success ?? 0) || a.title.localeCompare(b.title));
  }
  if (sortBy === 'score_desc') {
    return copy.sort((a, b) => {
      const sa = primaryScoreAverage(a);
      const sb = primaryScoreAverage(b);
      if (sa === null && sb === null) return a.title.localeCompare(b.title);
      if (sa === null) return 1;
      if (sb === null) return -1;
      return sb - sa || a.title.localeCompare(b.title);
    });
  }
  if (sortBy === 'next_event') {
    const scoreOf = (m: MonitorItem) => {
      const ev = m.progress?.next_event;
      if (!ev) return Number.POSITIVE_INFINITY;
      const cd = countdown(ev, now);
      if (cd.remainingSeconds === null) return Number.POSITIVE_INFINITY;
      return cd.state === 'reached' ? Number.MAX_SAFE_INTEGER - 1 : cd.remainingSeconds;
    };
    return copy.sort((a, b) => scoreOf(a) - scoreOf(b) || a.title.localeCompare(b.title));
  }
  return copy.sort((a, b) => a.venue.localeCompare(b.venue) || a.title.localeCompare(b.title));
}
