import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Archive,
  ArrowRight,
  Clock,
  MoreVertical,
  RefreshCw,
  Trash2,
  UserCog,
  AlertTriangle,
  Sparkles,
  X,
} from 'lucide-react';
import type { MonitorItem } from '../types';
import { useI18n } from '../i18n';
import {
  accountFailoverText,
  checkFailureText,
  isRecentAccountFailover,
  primaryScoreAverage,
  primaryScoreScale,
  scoreDimensionLabel,
} from '../lib/labels';
import {
  countdown,
  dateLabel,
  displayValue,
  formatAverage,
  formatTime,
  timeAgo,
} from '../lib/time';

interface PaperCardProps {
  monitor: MonitorItem;
  now: number;
  globalEnabled: boolean;
  syncing: boolean;
  suggestionDismissed: boolean;
  onDismissSuggestion: (id: string) => void;
  onSync: (monitor: MonitorItem) => void;
  onArchive: (monitor: MonitorItem) => void;
  onTransferAccount: (monitor: MonitorItem) => void;
  onRemove: (monitor: MonitorItem) => void;
}

export function PaperCard({
  monitor,
  now,
  globalEnabled,
  syncing,
  suggestionDismissed,
  onDismissSuggestion,
  onSync,
  onArchive,
  onTransferAccount,
  onRemove,
}: PaperCardProps) {
  const { t, locale, resolvedTimezone } = useI18n();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const timeOpts = { timeZone: resolvedTimezone, locale };

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  const summary = monitor.score_summary;
  const primaryAvg = primaryScoreAverage(monitor);
  const primaryScale = primaryScoreScale(monitor);
  const subscores = summary?.subscore_averages ?? [];
  const reviewers = summary?.reviewers ?? [];
  const hasPrimary = primaryAvg !== null || (summary?.groups?.length ?? 0) > 0;
  const isMultiAxisOnly = !hasPrimary && subscores.length > 0;
  const recentDelta = monitor.recent_score_delta;

  const nextEvent = monitor.progress?.next_event ?? null;
  const cd = nextEvent ? countdown(nextEvent, now, timeOpts) : null;

  const healthBadge = (() => {
    if (!globalEnabled) return { label: t('card.paused'), tone: 'muted' as const };
    if (monitor.failures > 0) return { label: t('card.failedCount', { count: monitor.failures }), tone: 'warn' as const };
    if (monitor.silent_resync_pending) return { label: t('card.silentResync'), tone: 'info' as const };
    if (!monitor.has_baseline) return { label: t('card.awaitingBaseline'), tone: 'muted' as const };
    return { label: monitor.progress?.label || t('card.monitoring'), tone: 'good' as const };
  })();

  const renderDeltaBadge = () => {
    if (!recentDelta || !recentDelta.delta) return null;
    const isUp = recentDelta.delta > 0;
    const formatted = `${isUp ? '↑ +' : '↓ -'}${Math.abs(recentDelta.delta)}`;
    return (
      <span
        className={`score-delta-badge ${isUp ? 'score-delta-badge--up' : 'score-delta-badge--down'} tabular-nums`}
        title={t('card.recentDeltaTitle', {
          reviewer: recentDelta.reviewer,
          old: recentDelta.old_numeric,
          new: recentDelta.new_numeric,
        })}
      >
        {formatted}
      </span>
    );
  };

  return (
    <article className={`paper-card ${syncing ? 'is-syncing' : ''}`}>
      {/* 1. Header */}
      <div className="paper-card-head">
        <div className="paper-card-title-group">
          <div className="paper-card-kicker">
            <span className="venue-chip">{monitor.venue}</span>
            {monitor.submission_number && (
              <span className="mono-meta tabular-nums">#{monitor.submission_number}</span>
            )}
            <code className="mono-id">{monitor.id}</code>
            <span
              className="muted-meta"
              title={
                monitor.last_success
                  ? t('card.lastCheckedTitle', { time: formatTime(monitor.last_success, timeOpts) })
                  : t('card.awaitingFirstRead')
              }
            >
              · {timeAgo(monitor.last_success, now, timeOpts)}
            </span>
          </div>
          <h3 className="paper-card-title">
            <Link to={`/papers/${encodeURIComponent(monitor.id)}`}>{monitor.title || monitor.id}</Link>
          </h3>
        </div>

        <div className="paper-card-badges">
          <span className={`pill pill--${healthBadge.tone}`}>{healthBadge.label}</span>
        </div>
      </div>

      {/* Gentle terminal archive suggestion */}
      {monitor.archive_suggested && !suggestionDismissed && (
        <div className="archive-suggest-bar" role="region" aria-label={t('card.archiveSuggestionAria')}>
          <div className="archive-suggest-copy">
            <Sparkles size={14} aria-hidden="true" />
            <span>{monitor.archive_suggestion_reason || t('card.archiveSuggestionDefault')}</span>
          </div>
          <div className="archive-suggest-actions">
            <button
              type="button"
              className="btn btn-primary btn-xs"
              onClick={() => onArchive(monitor)}
            >
              {t('card.completeAndArchive')}
            </button>
            <button
              type="button"
              className="icon-btn icon-btn--xs"
              aria-label={t('card.dismissSuggestionAria')}
              onClick={() => onDismissSuggestion(monitor.id)}
            >
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {/* 2. Middle Data Band: Scores (left) + Compact Next Milestone (right) */}
      <div className="paper-card-data">
        <div className="score-band">
          {!summary || summary.review_count === 0 ? (
            <div className="score-empty">{t('card.noVisibleReviews')}</div>
          ) : isMultiAxisOnly ? (
            <div className="score-multiaxis">
              <div className="score-multiaxis-head">
                <span className="score-caption">
                  {t('card.multiAxisAvg', { count: summary.review_count })}
                </span>
                {renderDeltaBadge()}
              </div>
              <div className="subscore-row">
                {subscores.map((sub) => (
                  <span key={sub.field} className="subscore-pill subscore-pill--prominent tabular-nums">
                    <span className="subscore-label">{scoreDimensionLabel(sub.field, sub.label, locale)}</span>
                    <strong>{formatAverage(sub.average)}</strong>
                    {sub.scale != null && <span className="subscore-scale">/{sub.scale}</span>}
                  </span>
                ))}
              </div>
            </div>
          ) : (
            <>
              <div className="score-primary-line">
                <div className="score-avg-box tabular-nums">
                  {summary.groups.length === 1 ? (
                    <>
                      <span className="score-avg-label">
                        {scoreDimensionLabel(summary.groups[0].field, summary.groups[0].label, locale) || t('card.avg')}
                      </span>
                      <strong className="score-avg-value">{formatAverage(summary.groups[0].average)}</strong>
                      {summary.groups[0].scale != null && (
                        <span className="score-avg-scale">/ {summary.groups[0].scale}</span>
                      )}
                      {renderDeltaBadge()}
                    </>
                  ) : summary.groups.length > 1 ? (
                    <div className="score-multi-group">
                      {summary.groups.map((g) => (
                        <span key={`${g.field}-${g.scale}`} className="subscore-pill subscore-pill--prominent tabular-nums">
                          <span>{scoreDimensionLabel(g.field, g.label, locale)}</span>
                          <strong>{formatAverage(g.average)}</strong>
                          {g.scale != null && <span className="subscore-scale">/{g.scale}</span>}
                        </span>
                      ))}
                      {renderDeltaBadge()}
                    </div>
                  ) : primaryAvg !== null ? (
                    <>
                      <span className="score-avg-label">{t('card.avg')}</span>
                      <strong className="score-avg-value">{formatAverage(primaryAvg)}</strong>
                      {primaryScale != null && <span className="score-avg-scale">/ {primaryScale}</span>}
                      {renderDeltaBadge()}
                    </>
                  ) : (
                    <span className="score-empty">
                      {t('card.noNumericAvg', { count: summary.review_count })}
                    </span>
                  )}
                </div>

                {reviewers.length > 0 && (
                  <div className="reviewer-chips" aria-label={t('card.reviewerScoresAria')}>
                    {reviewers.map((r) => {
                      const rawStr = r.score ? displayValue(r.score.raw, locale) : t('common.notProvided');
                      const val =
                        r.score && r.score.numeric !== null && r.score.numeric !== undefined
                          ? String(r.score.numeric)
                          : r.score
                            ? rawStr.slice(0, 12)
                            : '—';
                      return (
                        <span
                          key={r.review_id}
                          className="reviewer-chip tabular-nums"
                          title={`${r.reviewer}: ${rawStr}${r.score?.label ? ` (${r.score.label})` : ''}`}
                        >
                          <span className="reviewer-chip-name">{r.reviewer}</span>
                          <strong>{val}</strong>
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>

              {subscores.length > 0 && (
                <div className="subscore-row" aria-label={t('card.subscoresAria')}>
                  {subscores.map((sub) => {
                    const dimLabel = scoreDimensionLabel(sub.field, sub.label, locale);
                    return (
                      <span
                        key={sub.field}
                        className="subscore-pill tabular-nums"
                        title={t('card.subscoreTitle', { label: dimLabel, count: sub.count })}
                      >
                        <span className="subscore-label">{dimLabel}</span>
                        <strong>{formatAverage(sub.average)}</strong>
                        {sub.scale != null && <span className="subscore-scale">/{sub.scale}</span>}
                      </span>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </div>

        <div className="milestone-compact">
          {nextEvent && cd ? (
            <div className={`countdown-compact countdown-compact--${cd.state}`} title={`${dateLabel(nextEvent, timeOpts)} · ${cd.hint}`}>
              <div className="countdown-compact-top">
                <Clock size={13} aria-hidden="true" />
                <span className="countdown-compact-label">{nextEvent.label}</span>
              </div>
              <strong className="countdown-compact-value tabular-nums">{cd.text}</strong>
              <span className="countdown-compact-date">{dateLabel(nextEvent, timeOpts)}</span>
            </div>
          ) : (
            <div className="countdown-compact countdown-compact--unknown">
              <div className="countdown-compact-top">
                <Clock size={13} aria-hidden="true" />
                <span className="countdown-compact-label">{monitor.progress?.label || t('card.schedulePending')}</span>
              </div>
              <span className="countdown-compact-date">
                {monitor.progress?.next_announcement
                  ? t('card.expectedAnnouncement', { label: monitor.progress.next_announcement.label })
                  : t('card.noUpcomingMilestone')}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Error warning strip if failing */}
      {monitor.failures > 0 && monitor.last_error && (
        <div className="card-error-strip" role="status">
          <AlertTriangle size={14} aria-hidden="true" />
          <span>{checkFailureText(monitor.last_error, locale)}</span>
          {monitor.last_error.category === 'mfa_required' && (
            <Link to="/settings?tab=accounts" className="btn-link">
              {t('card.goToMfa')}
            </Link>
          )}
        </div>
      )}

      {/* Gentle notice if monitor automatically failed over to another account */}
      {monitor.failures === 0 && isRecentAccountFailover(monitor.account_failover, now) && (
        <div
          className="card-info-strip"
          role="status"
          title={t('card.failoverTime', { time: formatTime(monitor.account_failover.switched_at, timeOpts) })}
        >
          <UserCog size={14} aria-hidden="true" />
          <span>{accountFailoverText(monitor.account_failover, locale)}</span>
        </div>
      )}

      {/* 3. Action Footer */}
      <div className="paper-card-actions">
        <div className="paper-card-actions-left">
          <Link to={`/papers/${encodeURIComponent(monitor.id)}`} className="btn btn-secondary btn-sm">
            <span>{t('dash.viewDetails')}</span>
            <ArrowRight size={13} aria-hidden="true" />
          </Link>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={syncing}
            onClick={() => onSync(monitor)}
          >
            <RefreshCw size={13} className={syncing ? 'spin' : ''} aria-hidden="true" />
            <span>{syncing ? t('card.syncing') : t('card.syncNow')}</span>
          </button>
        </div>

        <div className="paper-card-actions-right">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onArchive(monitor)}
          >
            <Archive size={13} aria-hidden="true" />
            <span>{t('card.archive')}</span>
          </button>

          <div className="menu-wrap" ref={menuRef}>
            <button
              type="button"
              className="icon-btn icon-btn--sm"
              aria-label={t('card.moreActionsAria', { title: monitor.title || monitor.id })}
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              onClick={() => setMenuOpen((v) => !v)}
            >
              <MoreVertical size={15} aria-hidden="true" />
            </button>
            {menuOpen && (
              <div className="dropdown-menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="dropdown-item"
                  onClick={() => {
                    setMenuOpen(false);
                    onTransferAccount(monitor);
                  }}
                >
                  <UserCog size={14} aria-hidden="true" />
                  <span>{t('card.transferAccount')}</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="dropdown-item dropdown-item--danger"
                  onClick={() => {
                    setMenuOpen(false);
                    onRemove(monitor);
                  }}
                >
                  <Trash2 size={14} aria-hidden="true" />
                  <span>{t('card.removePaper')}</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </article>
  );
}
