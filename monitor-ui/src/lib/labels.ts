import type { AccountFailoverInfo, AccountInfo, ArchiveOutcome, CheckError, MonitorItem } from '../types';
import type { I18nKey } from '../i18n/locales/en';
import { translate } from '../i18n/store';
import { countdown, getTimeLocale, type SupportedLocale } from './time';

export const OUTCOME_OPTIONS: Array<{
  value: Exclude<ArchiveOutcome, null>;
  labelKey: I18nKey;
  tone: 'good' | 'danger' | 'muted' | 'info';
}> = [
  { value: 'accepted', labelKey: 'outcome.accepted', tone: 'good' },
  { value: 'rejected', labelKey: 'outcome.rejected', tone: 'danger' },
  { value: 'withdrawn', labelKey: 'outcome.withdrawn', tone: 'muted' },
  { value: 'completed', labelKey: 'outcome.completed', tone: 'info' },
];

export function outcomeOptionsForLocale(locale: SupportedLocale = getTimeLocale()) {
  return OUTCOME_OPTIONS.map((item) => ({
    value: item.value,
    label: translate(item.labelKey, undefined, locale),
    tone: item.tone,
  }));
}

export function outcomeMeta(
  outcome: ArchiveOutcome,
  locale: SupportedLocale = getTimeLocale(),
): { label: string; tone: 'good' | 'danger' | 'muted' | 'info' } {
  const found = OUTCOME_OPTIONS.find((item) => item.value === outcome);
  if (found) {
    return { label: translate(found.labelKey, undefined, locale), tone: found.tone };
  }
  return { label: translate('outcome.archived', undefined, locale), tone: 'muted' };
}

const CHECK_CATEGORY_KEYS: Record<string, I18nKey> = {
  permission: 'check.cat.permission',
  not_found: 'check.cat.not_found',
  authentication: 'check.cat.authentication',
  rate_limit: 'check.cat.rate_limit',
  timeout: 'check.cat.timeout',
  client_version: 'check.cat.client_version',
  network: 'check.cat.network',
  upstream: 'check.cat.upstream',
  invalid_data: 'check.cat.invalid_data',
  internal: 'check.cat.internal',
};

const DIMENSION_KEYS: Record<string, I18nKey> = {
  rating: 'dim.rating',
  score: 'dim.rating',
  overall_assessment: 'dim.overallAssessment',
  overall_evaluation: 'dim.overallEvaluation',
  overall_rating: 'dim.overallRating',
  overall_score: 'dim.overallRating',
  overall_recommendation: 'dim.recommendation',
  recommendation: 'dim.recommendation',
  final_rating: 'dim.finalRating',
  final_score: 'dim.finalRating',
  final_assessment: 'dim.finalRating',
  confidence: 'dim.confidence',
  reviewer_confidence: 'dim.confidence',
  confidence_score: 'dim.confidence',
  expertise: 'dim.expertise',
  reviewer_expertise: 'dim.expertise',
  familiarity: 'dim.familiarity',
  soundness: 'dim.soundness',
  excitement: 'dim.excitement',
  presentation: 'dim.presentation',
  contribution: 'dim.contribution',
  quality: 'dim.quality',
  clarity: 'dim.clarity',
  significance: 'dim.significance',
  originality: 'dim.originality',
  technical_quality: 'dim.technicalQuality',
  novelty: 'dim.novelty',
  impact: 'dim.impact',
  reproducibility: 'dim.reproducibility',
  empirical_rigor: 'dim.empiricalRigor',
};

export function scoreDimensionLabel(
  field: string | null | undefined,
  fallback?: string | null,
  locale: SupportedLocale = getTimeLocale(),
): string {
  const norm = String(field || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_');
  const key = DIMENSION_KEYS[norm];
  if (key) {
    return translate(key, undefined, locale);
  }
  return (fallback && fallback.trim()) || String(field || '').replace(/_/g, ' ').trim();
}

export function checkFailureText(error: CheckError, locale: SupportedLocale = getTimeLocale()): string {
  if (error.category === 'mfa_required') {
    return translate('check.mfaRequired', undefined, locale);
  }
  const catKey = error.category ? CHECK_CATEGORY_KEYS[error.category] : undefined;
  const localizedSummary = catKey ? translate(catKey, undefined, locale) : error.summary;
  const parts = [localizedSummary, error.endpoint];
  if (error.http_status) parts.push(`HTTP ${error.http_status}`);
  if (error.retry_after) {
    parts.push(translate('check.retryAfter', { seconds: Math.ceil(error.retry_after) }, locale));
  }
  const details = parts.join(' · ');
  if (error.category === 'rate_limit') {
    return translate('check.rateLimitSuffix', { details }, locale);
  }
  return translate('check.retrySuffix', { details }, locale);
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
  const from = failover.from_label || translate('failover.prevAccount', undefined, locale);
  const to = failover.to_label || translate('failover.backupAccount', undefined, locale);
  if (failover.reason === 'mfa_required') {
    return translate('failover.mfa', { from, to }, locale);
  }
  if (failover.reason === 'permission') {
    return translate('failover.permission', { from, to }, locale);
  }
  return translate('failover.session', { from, to }, locale);
}

export function accountSessionBadge(
  acc: Pick<AccountInfo, 'auth_status' | 'expires_at' | 'mfa_blocked'>,
  now: number,
  locale: SupportedLocale = getTimeLocale(),
): { label: string; tone: 'good' | 'warn' | 'muted' } {
  if (acc.auth_status === 'authenticated') {
    const remaining = acc.expires_at ? Math.max(0, acc.expires_at - now) : 0;
    if (remaining >= 86400) {
      const days = Math.max(1, Math.floor(remaining / 86400));
      return { label: translate('session.activeDays', { days }, locale), tone: 'good' };
    }
    if (remaining >= 3600) {
      const hours = Math.max(1, Math.floor(remaining / 3600));
      return { label: translate('session.activeHours', { hours }, locale), tone: 'good' };
    }
    if (remaining > 0) {
      const mins = Math.max(1, Math.ceil(remaining / 60));
      return { label: translate('session.expiringMins', { mins }, locale), tone: 'warn' };
    }
    return { label: translate('session.active', undefined, locale), tone: 'good' };
  }
  if (acc.auth_status === 'mfa_required' || acc.mfa_blocked) {
    return {
      label: translate('session.mfaRequired', undefined, locale),
      tone: 'warn',
    };
  }
  return { label: translate('session.unverified', undefined, locale), tone: 'muted' };
}

export function progressBasisLabel(basis?: string, locale: SupportedLocale = getTimeLocale()): string {
  const map: Record<string, I18nKey> = {
    openreview: 'progress.basisOpenreview',
    official: 'progress.basisOfficial',
    manual: 'progress.basisManual',
    records: 'progress.basisRecords',
  };
  const key = basis ? map[basis] : undefined;
  return translate(key ?? 'progress.basisPending', undefined, locale);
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
