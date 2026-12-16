import { beforeEach, describe, expect, it } from 'vitest';
import {
  calendarDate,
  countdown,
  dateLabel,
  eventState,
  formatTime,
  getDisplayTimeZone,
  sameEvent,
  setDisplayTimeZone,
  setTimeLocale,
} from '../time';
import {
  accountFailoverText,
  accountSessionBadge,
  checkFailureText,
  filterActiveMonitors,
  isRecentAccountFailover,
  sortMonitors,
} from '../labels';
import { extractErrorMessage, parseApiErrorMetadata } from '../api';
import { registerLocaleDictionary, translate } from '../../i18n';
import { zhCN } from '../../i18n/locales/zh-CN';
import { en } from '../../i18n/locales/en';
import type { MonitorItem } from '../../types';

const ts = (iso: string) => Date.parse(iso) / 1000;

beforeEach(() => {
  registerLocaleDictionary('zh-CN', zhCN);
  setTimeLocale('zh-CN');
  setDisplayTimeZone('Asia/Shanghai');
});

describe('time and countdown rules', () => {
  it('counts exact timestamps across days and stops at reached', () => {
    const now = ts('2026-11-03T00:00:00Z');
    const ev = { key: 'response_end', label: '作者回复截止', precision: 'timestamp' as const, at: now + 90061 };
    expect(countdown(ev, now).text).toBe('1 天 01:01:01');
    expect(countdown(ev, ev.at).state).toBe('reached');
    expect(countdown(ev, ev.at + 5).text).toBe('已到计划时间');
  });

  it('keeps date-only milestones on calendar days without inventing midnight deadlines', () => {
    const ev = { key: 'decision', label: '录用结果公布', precision: 'date' as const, date: '2026-11-04', timezone: 'Asia/Shanghai' };
    expect(countdown(ev, ts('2026-11-03T15:59:59Z')).text).toBe('还有 1 天');
    expect(countdown(ev, ts('2026-11-03T16:00:00Z')).text).toBe('今天');
    expect(countdown(ev, ts('2026-11-04T16:00:00Z')).state).toBe('reached');
    expect(dateLabel(ev)).toContain('未注明时刻');
  });

  it('respects AoE, UTC offsets, daylight saving, and unknown source timezones', () => {
    const aoeEv = { key: 'decision', label: '决定', precision: 'date' as const, date: '2026-11-03', timezone: 'AoE' };
    expect(countdown(aoeEv, ts('2026-11-03T01:00:00Z')).text).toBe('还有 1 天');
    expect(countdown(aoeEv, ts('2026-11-03T12:00:00Z')).text).toBe('今天');
    expect(calendarDate(ts('2026-11-03T01:00:00Z'), 'AoE')).toBe('2026-11-02');
    expect(calendarDate(ts('2026-11-03T19:00:00Z'), 'UTC+05:30')).toBe('2026-11-04');
    expect(calendarDate(ts('2026-11-03T17:00:00Z'), 'UTC+8:00')).toBe('2026-11-04');
    expect(calendarDate(ts('2026-11-03T04:00:00Z'), 'UTC-05:00')).toBe('2026-11-02');

    const dst = { key: 'decision', label: '决定', precision: 'date' as const, date: '2026-11-02', timezone: 'America/New_York' };
    expect(countdown(dst, ts('2026-11-01T04:00:00Z')).text).toBe('还有 1 天');
    expect(countdown(dst, ts('2026-11-02T05:00:00Z')).text).toBe('今天');

    const unknownTz = { key: 'decision', label: '决定', precision: 'date' as const, date: '2026-11-04' };
    const result = countdown(unknownTz, ts('2026-11-03T16:00:00Z'));
    expect(result.text).toBe('今天');
    expect(result.hint).toMatch(/未注明时区.*北京时间.*估算/);
    expect(dateLabel(unknownTz)).toMatch(/未注明时刻和时区/);
    expect(countdown({ key: 'x', label: 'x', precision: 'date' }, ts('2026-11-03T00:00:00Z')).state).toBe('unknown');
    expect(formatTime(ts('2026-11-03T16:00:00Z'))).toContain('2026/11/04 00:00:00（北京时间）');
  });

  it('computes timeline event states consistently', () => {
    const next = { key: 'decision', label: '决定', precision: 'timestamp' as const, at: 2000 };
    const past = { key: 'review_end', label: '审稿', precision: 'timestamp' as const, at: 1000 };
    expect(eventState(past, next, 1500)).toBe('past');
    expect(eventState(next, next, 1500)).toBe('next');
    expect(eventState(next, null, 1500)).toBe('future');
    expect(eventState(next, next, 2001)).toBe('past');
    expect(sameEvent(past, next)).toBe(false);
  });
});

function mockMonitor(overrides: Partial<MonitorItem>): MonitorItem {
  return {
    id: 'p1',
    title: 'Paper One',
    venue: 'ICLR 2027',
    venue_id: 'ICLR.cc/2027/Conference',
    account_id: null,
    last_success: 1000,
    failures: 0,
    has_baseline: true,
    visible_notes: 4,
    score_summary: { average: null, scored_count: 0, review_count: 0, groups: [], reviewers: [] },
    progress: {
      state: 'under_review',
      label: '评审中',
      detail: '',
      next_event: null,
      next_announcement: null,
      timeline: [],
      sources: [],
      observed: { review: 0, response: 0, meta_review: 0 },
    },
    last_error: null,
    status: 'active',
    archived_at: null,
    outcome: null,
    archive_note: '',
    archived_by: null,
    snapshot_summary: null,
    account_removed: false,
    silent_resync_pending: false,
    archive_suggested: false,
    suggested_outcome: null,
    archive_suggestion_reason: null,
    ...overrides,
  };
}

describe('dashboard filters and sorting', () => {
  const items: MonitorItem[] = [
    mockMonitor({
      id: 'arr1',
      title: 'ARR Multi-Dim Paper',
      venue: 'ACL ARR Oct 2026',
      venue_id: 'aclweb.org/ACL/ARR/2026/October',
      last_success: 2000,
      score_summary: {
        average: 4.25,
        scale: 5,
        scored_count: 2,
        review_count: 2,
        groups: [{ field: 'overall_assessment', label: '综合评估', scale: 5, count: 2, average: 4.25 }],
        reviewers: [],
      },
    }),
    mockMonitor({
      id: 'iclr1',
      title: 'ICLR Terminal Paper',
      venue: 'ICLR 2027',
      venue_id: 'ICLR.cc/2027/Conference',
      last_success: 3000,
      archive_suggested: true,
      suggested_outcome: 'accepted',
      score_summary: {
        average: 7.0,
        scale: 10,
        scored_count: 3,
        review_count: 3,
        groups: [{ field: 'rating', label: '评分', scale: 10, count: 3, average: 7.0 }],
        reviewers: [],
      },
    }),
    mockMonitor({
      id: 'err1',
      title: 'Failing Paper',
      failures: 2,
      last_success: 500,
    }),
    mockMonitor({
      id: 'arch1',
      title: 'Archived Paper',
      status: 'archived',
      outcome: 'accepted',
    }),
  ];

  it('excludes archived papers and filters by status/query', () => {
    expect(filterActiveMonitors(items, '', 'all', 'all').map((m) => m.id)).toEqual([
      'arr1',
      'iclr1',
      'err1',
    ]);
    expect(filterActiveMonitors(items, '', 'all', 'archive_suggested').map((m) => m.id)).toEqual(['iclr1']);
    expect(filterActiveMonitors(items, '', 'all', 'error').map((m) => m.id)).toEqual(['err1']);
    expect(filterActiveMonitors(items, 'multi-dim', 'all', 'all').map((m) => m.id)).toEqual(['arr1']);
  });

  it('sorts by primary average descending with unscored last', () => {
    const active = filterActiveMonitors(items, '', 'all', 'all');
    expect(sortMonitors(active, 'score_desc', 1000).map((m) => m.id)).toEqual(['iclr1', 'arr1', 'err1']);
    expect(sortMonitors(active, 'updated', 1000).map((m) => m.id)).toEqual(['iclr1', 'arr1', 'err1']);
  });

  it('does not treat resolved last_error as an active check error', () => {
    const recovered = mockMonitor({
      id: 'rec1',
      title: 'Recovered Paper',
      failures: 0,
      last_error: {
        category: 'rate_limit',
        summary: 'OpenReview 暂时限流',
        endpoint: '/login',
        http_status: 429,
        resolved_at: 1500,
      },
    });
    const activeErr = mockMonitor({
      id: 'act1',
      title: 'Active Error Paper',
      failures: 0,
      last_error: {
        category: 'mfa_required',
        summary: 'OpenReview 要求完成双因素验证',
        endpoint: '/login',
        http_status: 200,
        resolved_at: null,
      },
    });
    expect(filterActiveMonitors([recovered, activeErr], '', 'all', 'error').map((m) => m.id)).toEqual([
      'act1',
    ]);
  });
});

describe('2FA error messaging, session badges, and structured 429 parsing', () => {
  it('formats mfa_required failure without misleading background retry copy', () => {
    const text = checkFailureText({
      category: 'mfa_required',
      summary: 'OpenReview 要求完成双因素验证',
      endpoint: '/login',
      http_status: 200,
    });
    expect(text).toContain('暂停该账号登录请求');
    expect(text).not.toContain('后台将持续重试');
  });

  it('formats account session status badges accurately', () => {
    const now = 10000;
    expect(
      accountSessionBadge({ auth_status: 'authenticated', expires_at: now + 3 * 86400 + 100 }, now),
    ).toEqual({ label: '会话有效 · 剩余 3 天', tone: 'good' });
    expect(
      accountSessionBadge({ auth_status: 'unverified', mfa_blocked: true }, now),
    ).toEqual({ label: '需要 2FA 验证（后台已暂停登录）', tone: 'warn' });
    expect(accountSessionBadge({ auth_status: 'unverified', mfa_blocked: false }, now)).toEqual({
      label: '未验证',
      tone: 'muted',
    });
  });

  it('parses structured 429 metadata and Retry-After fallback cleanly', () => {
    const meta = parseApiErrorMetadata(
      {
        detail: 'OpenReview 暂时限流（/login，本地冷却保护），请在 42 秒后重试',
        code: 'rate_limit',
        endpoint: '/login',
        retry_after: 42,
        retry_at: 2042,
        source: 'local_cooldown',
      },
      '42',
      2000,
    );
    expect(meta).toEqual({
      code: 'rate_limit',
      endpoint: '/login',
      retryAfter: 42,
      retryAt: 2042,
      source: 'local_cooldown',
    });
    expect(extractErrorMessage(429, { detail: { message: '结构化限流提示' } })).toBe('结构化限流提示');
    const fallbackMeta = parseApiErrorMetadata({}, '75', 3000);
    expect(fallbackMeta.retryAfter).toBe(75);
    expect(fallbackMeta.retryAt).toBe(3075);
  });

  it('formats recent account failover notice and expires stale ones', () => {
    const now = 2_000_000;
    const recent = {
      from_account_id: 'a1',
      to_account_id: 'a2',
      from_label: 'alice@example.org',
      to_label: 'bob@example.org',
      switched_at: now - 3600,
      reason: 'mfa_required',
    };
    expect(isRecentAccountFailover(recent, now)).toBe(true);
    expect(accountFailoverText(recent)).toContain('alice@example.org');
    expect(accountFailoverText(recent)).toContain('bob@example.org');
    expect(
      accountFailoverText({ ...recent, reason: 'authentication', to_account_id: null, to_label: '公开访问' }),
    ).toContain('已自动切换至 公开访问');
    expect(isRecentAccountFailover({ ...recent, switched_at: now - 8 * 86400 }, now)).toBe(false);
    expect(isRecentAccountFailover(null, now)).toBe(false);
  });
});

describe('i18n dictionaries and configurable local timezones', () => {
  it('keeps zh-CN and en dictionaries 100% aligned with interpolation', () => {
    const zhKeys = Object.keys(zhCN).sort();
    const enKeys = Object.keys(en).sort();
    expect(enKeys).toEqual(zhKeys);
    expect(translate('dash.activeQuota', { active: 3, limit: 50 }, 'zh-CN')).toBe('活跃配额 3/50');
    expect(translate('dash.activeQuota', { active: 3, limit: 50 }, 'en')).toBe('Active 3/50');
  });

  it('formats timestamps and countdowns in user-configured timezones and English without hardcoding Beijing time', () => {
    const t = ts('2026-11-03T16:00:00Z');
    const utcFormatted = formatTime(t, { timeZone: 'UTC', locale: 'en' });
    expect(utcFormatted).toContain('03/11/2026');
    expect(utcFormatted).toContain('16:00:00');
    expect(utcFormatted).toContain('(UTC)');
    expect(utcFormatted).not.toContain('北京时间');

    const nyFormatted = formatTime(t, { timeZone: 'America/New_York', locale: 'en' });
    expect(nyFormatted).toContain('11:00:00');
    expect(nyFormatted).toContain('America/New_York');

    const ev = { key: 'response_end', label: 'Rebuttal Due', precision: 'timestamp' as const, at: t + 90061 };
    const enCd = countdown(ev, t, { timeZone: 'UTC', locale: 'en' });
    expect(enCd.text).toBe('1d 01:01:01');
    expect(enCd.hint).toContain('UTC');

    setDisplayTimeZone('Asia/Tokyo');
    expect(getDisplayTimeZone()).toBe('Asia/Tokyo');
    expect(formatTime(t, { locale: 'en' })).toContain('01:00:00');

    setDisplayTimeZone('auto');
    expect(getDisplayTimeZone().length).toBeGreaterThan(0);
  });

  it('produces English session badges and failover copy when locale is en', () => {
    expect(accountSessionBadge({ auth_status: 'unverified', mfa_blocked: true }, 1000, 'en').label).toBe(
      '2FA Required (login paused)',
    );
    expect(
      accountFailoverText(
        {
          from_account_id: 'a1',
          to_account_id: 'a2',
          from_label: 'alice@example.org',
          to_label: 'bob@example.org',
          switched_at: 1000,
          reason: 'mfa_required',
        },
        'en',
      ),
    ).toContain('switched automatically to bob@example.org');
  });
});
