import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Archive,
  CalendarClock,
  Edit3,
  FileText,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  UserX,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';
import { apiPost } from '../lib/api';
import { Select } from '../components/Select';
import {
  canonicalVenueId,
  filterActiveMonitors,
  outcomeMeta,
  outcomeOptionsForLocale,
  primaryScoreAverage,
  primaryScoreScale,
  sortMonitors,
  type ActiveStatusFilter,
  type DashboardSort,
} from '../lib/labels';
import { formatAverage, formatShortDate } from '../lib/time';
import type { MonitorItem } from '../types';
import { PaperCard } from '../components/PaperCard';
import {
  ArchiveModal,
  EditArchiveMetaModal,
  RemovePaperModal,
  UnarchiveModal,
  type ArchiveTarget,
} from '../components/ArchiveModals';
import { TransferAccountModal, type TransferTarget } from '../components/TransferAccountModal';

export function DashboardPage() {
  const { state, now, patchMonitor, refreshState, pushToast } = useApp();
  const { t, locale, resolvedTimezone } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = searchParams.get('tab') === 'archived' ? 'archived' : 'active';

  const [query, setQuery] = useState('');
  const [venueFilter, setVenueFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState<ActiveStatusFilter>('all');
  const [sortBy, setSortBy] = useState<DashboardSort>('venue');
  const [outcomeFilter, setOutcomeFilter] = useState<string>('all');

  const [syncingIds, setSyncingIds] = useState<Set<string>>(() => new Set());
  const [dismissedSuggestions, setDismissedSuggestions] = useState<Set<string>>(() => new Set());

  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null);
  const [editMetaTarget, setEditMetaTarget] = useState<ArchiveTarget | null>(null);
  const [unarchiveTarget, setUnarchiveTarget] = useState<ArchiveTarget | null>(null);
  const [removeTarget, setRemoveTarget] = useState<{ target: ArchiveTarget; defaultPurge: boolean } | null>(null);
  const [transferTarget, setTransferTarget] = useState<TransferTarget | null>(null);

  useEffect(() => {
    document.title = t('dash.pageTitle');
  }, [t]);

  const monitors = state?.monitors ?? [];
  const activeMonitors = useMemo(() => monitors.filter((m) => m.status !== 'archived'), [monitors]);
  const archivedMonitors = useMemo(() => monitors.filter((m) => m.status === 'archived'), [monitors]);
  const hasEnabledChannel = useMemo(
    () =>
      Boolean(
        state &&
          ((state.notification_channels ?? []).some((ch) => ch.enabled) || state.feishu_enabled),
      ),
    [state],
  );
  const outcomeOptions = useMemo(() => outcomeOptionsForLocale(locale), [locale]);

  const activeVenues = useMemo(() => {
    const map = new Map<string, string>();
    activeMonitors.forEach((m) => map.set(m.venue_id || m.venue, m.venue));
    return [...map.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [activeMonitors]);

  const archivedVenues = useMemo(() => {
    const map = new Map<string, string>();
    archivedMonitors.forEach((m) => map.set(m.venue_id || m.venue, m.venue));
    return [...map.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [archivedMonitors]);

  const filteredActive = useMemo(() => {
    const filtered = filterActiveMonitors(monitors, query, venueFilter, statusFilter);
    return sortMonitors(filtered, sortBy, now);
  }, [monitors, query, venueFilter, statusFilter, sortBy, now]);

  const groupedActive = useMemo(() => {
    if (sortBy !== 'venue') return null;
    const map = new Map<string, MonitorItem[]>();
    filteredActive.forEach((m) => {
      const key = m.venue_id || m.venue;
      const list = map.get(key) ?? [];
      list.push(m);
      map.set(key, list);
    });
    return [...map.values()].sort((a, b) => a[0].venue.localeCompare(b[0].venue));
  }, [filteredActive, sortBy]);

  const filteredArchived = useMemo(() => {
    const q = query.trim().toLowerCase();
    return archivedMonitors
      .filter((m) => {
        if (venueFilter !== 'all' && (m.venue_id || m.venue) !== venueFilter) return false;
        if (outcomeFilter !== 'all') {
          if (outcomeFilter === 'none' && m.outcome !== null) return false;
          if (outcomeFilter !== 'none' && m.outcome !== outcomeFilter) return false;
        }
        if (q) {
          const hay = `${m.title} ${m.venue} ${m.id} ${m.archive_note || ''}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => (b.archived_at ?? 0) - (a.archived_at ?? 0));
  }, [archivedMonitors, query, venueFilter, outcomeFilter]);

  const switchTab = (tab: 'active' | 'archived') => {
    setVenueFilter('all');
    if (tab === 'archived') setSearchParams({ tab: 'archived' });
    else setSearchParams({});
  };

  const handleSingleSync = async (monitor: MonitorItem) => {
    setSyncingIds((prev) => new Set(prev).add(monitor.id));
    try {
      const res = await apiPost<{ message: string; monitor?: MonitorItem }>(
        `monitors/${encodeURIComponent(monitor.id)}/check`,
        { silent: false },
      );
      if (res.monitor) patchMonitor(res.monitor);
      else await refreshState({ silent: true });
      pushToast(res.message || t('dash.syncDone'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : t('dash.syncFailed'), 'error');
    } finally {
      setSyncingIds((prev) => {
        const next = new Set(prev);
        next.delete(monitor.id);
        return next;
      });
    }
  };

  const openArchive = (m: MonitorItem) => {
    setArchiveTarget({
      id: m.id,
      title: m.title || m.id,
      suggestedOutcome: m.suggested_outcome,
    });
  };

  const openTransfer = (m: MonitorItem) => {
    setTransferTarget({
      id: m.id,
      title: m.title || m.id,
      accountId: m.account_id,
    });
  };

  const openRemove = (m: MonitorItem, defaultPurge: boolean) => {
    setRemoveTarget({
      target: { id: m.id, title: m.title || m.id },
      defaultPurge,
    });
  };

  const renderCard = (m: MonitorItem) => (
    <PaperCard
      key={m.id}
      monitor={m}
      now={now}
      globalEnabled={Boolean(state?.enabled)}
      syncing={syncingIds.has(m.id)}
      suggestionDismissed={dismissedSuggestions.has(m.id)}
      onDismissSuggestion={(id) => setDismissedSuggestions((prev) => new Set(prev).add(id))}
      onSync={handleSingleSync}
      onArchive={openArchive}
      onTransferAccount={openTransfer}
      onRemove={(item) => openRemove(item, false)}
    />
  );

  return (
    <div className="page-stack">
      {/* Segmented header */}
      <div className="dashboard-header">
        <div className="segmented-tabs" role="tablist" aria-label={t('dash.tabAria')}>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'active'}
            className={`segmented-tab ${activeTab === 'active' ? 'is-active' : ''}`}
            onClick={() => switchTab('active')}
          >
            <span>{t('dash.tabActive')}</span>
            <span className="tab-count tabular-nums">{state?.active_count ?? activeMonitors.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'archived'}
            className={`segmented-tab ${activeTab === 'archived' ? 'is-active' : ''}`}
            onClick={() => switchTab('archived')}
          >
            <span>{t('dash.tabArchived')}</span>
            <span className="tab-count tabular-nums">{state?.archived_count ?? archivedMonitors.length}</span>
          </button>
        </div>

        <div className="dashboard-summary-meta tabular-nums">
          <span>
            {t('dash.activeQuota', { active: state?.active_count ?? 0, limit: state?.active_limit ?? 50 })}
          </span>
          {state && !hasEnabledChannel && (
            <Link to="/settings?tab=notifications" className="subtle-alert-link">
              {t('dash.noChannelsAlert')}
            </Link>
          )}
        </div>
      </div>

      {/* Compact filter toolbar */}
      <div className="toolbar">
        <div className="toolbar-search">
          <Search size={15} className="input-icon" aria-hidden="true" />
          <input
            type="search"
            aria-label={t('dash.searchAria')}
            placeholder={
              activeTab === 'active'
                ? t('dash.searchActivePlaceholder')
                : t('dash.searchArchivedPlaceholder')
            }
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        <div className="toolbar-filters">
          <Select
            size="compact"
            aria-label={t('dash.filterVenueAria')}
            value={venueFilter}
            onChange={setVenueFilter}
            options={[
              { value: 'all', label: t('dash.allVenues') },
              ...(activeTab === 'active' ? activeVenues : archivedVenues).map(([id, label]) => ({
                value: id,
                label,
              })),
            ]}
          />

          {activeTab === 'active' ? (
            <>
              <Select
                size="compact"
                aria-label={t('dash.filterStatusAria')}
                value={statusFilter}
                onChange={(val) => setStatusFilter(val as ActiveStatusFilter)}
                options={[
                  { value: 'all', label: t('dash.allStatuses') },
                  { value: 'scored', label: t('dash.statusScored') },
                  { value: 'unscored', label: t('dash.statusUnscored') },
                  { value: 'error', label: t('dash.statusError') },
                  { value: 'archive_suggested', label: t('dash.statusArchiveSuggested') },
                ]}
              />

              <Select
                size="compact"
                aria-label={t('dash.sortAria')}
                value={sortBy}
                onChange={(val) => setSortBy(val as DashboardSort)}
                options={[
                  { value: 'venue', label: t('dash.sortVenue') },
                  { value: 'updated', label: t('dash.sortUpdated') },
                  { value: 'score_desc', label: t('dash.sortScoreDesc') },
                  { value: 'next_event', label: t('dash.sortNextEvent') },
                ]}
              />
            </>
          ) : (
            <Select
              size="compact"
              aria-label={t('dash.filterOutcomeAria')}
              value={outcomeFilter}
              onChange={setOutcomeFilter}
              options={[
                { value: 'all', label: t('dash.allOutcomes') },
                ...outcomeOptions.map((opt) => ({
                  value: opt.value,
                  label: opt.label,
                })),
                { value: 'none', label: t('dash.outcomeNone') },
              ]}
            />
          )}
        </div>
      </div>

      {/* Content Area */}
      <div key={activeTab} className="tab-panel-transition">
      {activeTab === 'active' ? (
        activeMonitors.length === 0 ? (
          <section className="empty-card">
            <div className="empty-card-icon">
              {archivedMonitors.length > 0 ? <Archive size={24} /> : <Plus size={24} />}
            </div>
            <h2>
              {archivedMonitors.length > 0
                ? t('dash.emptySleepingTitle')
                : t('dash.emptyFirstTitle')}
            </h2>
            <p className="field-hint">
              {archivedMonitors.length > 0
                ? t('dash.emptySleepingDesc', { count: archivedMonitors.length })
                : t('dash.emptyFirstDesc')}
            </p>
            <div className="empty-card-actions">
              <Link to="/add" className="btn btn-primary">
                <Plus size={15} aria-hidden="true" />
                <span>{t('dash.addMonitorPaper')}</span>
              </Link>
              {archivedMonitors.length > 0 && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => switchTab('archived')}
                >
                  <Archive size={15} aria-hidden="true" />
                  <span>{t('dash.viewArchived', { count: archivedMonitors.length })}</span>
                </button>
              )}
            </div>
          </section>
        ) : filteredActive.length === 0 ? (
          <section className="empty-card">
            <h2>{t('dash.noFilteredActiveTitle')}</h2>
            <p className="field-hint">{t('dash.noFilteredActiveDesc')}</p>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setQuery('');
                setVenueFilter('all');
                setStatusFilter('all');
              }}
            >
              {t('dash.resetFilters')}
            </button>
          </section>
        ) : groupedActive ? (
          <div className="venue-groups">
            {groupedActive.map((group) => {
              const first = group[0];
              const vId = canonicalVenueId(first);
              const monogram = (first.venue.match(/[A-Za-z]+/)?.[0] || 'OR').slice(0, 3).toUpperCase();
              return (
                <section key={first.venue_id || first.venue} className="venue-section">
                  <header className="venue-section-header">
                    <div className="venue-section-title">
                      <span className="venue-monogram">{monogram}</span>
                      <h2>{first.venue}</h2>
                      <span className="muted-meta tabular-nums">
                        {t('dash.paperCount', { count: group.length })}
                      </span>
                    </div>
                    {vId && (
                      <Link
                        to={`/schedules?venue=${encodeURIComponent(vId)}`}
                        className="btn-link"
                      >
                        <CalendarClock size={13} aria-hidden="true" />
                        <span>{t('dash.manageSchedule')}</span>
                      </Link>
                    )}
                  </header>
                  <div className="paper-list">{group.map(renderCard)}</div>
                </section>
              );
            })}
          </div>
        ) : (
          <div className="paper-list">{filteredActive.map(renderCard)}</div>
        )
      ) : archivedMonitors.length === 0 ? (
        <section className="empty-card">
          <div className="empty-card-icon">
            <Archive size={24} />
          </div>
          <h2>{t('dash.emptyArchivedTitle')}</h2>
          <p className="field-hint">{t('dash.emptyArchivedDesc')}</p>
        </section>
      ) : filteredArchived.length === 0 ? (
        <section className="empty-card">
          <h2>{t('dash.noFilteredArchivedTitle')}</h2>
          <p className="field-hint">{t('dash.noFilteredArchivedDesc')}</p>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              setQuery('');
              setVenueFilter('all');
              setOutcomeFilter('all');
            }}
          >
            {t('dash.resetFilters')}
          </button>
        </section>
      ) : (
        <div className="paper-list">
          {filteredArchived.map((m) => {
            const out = outcomeMeta(m.outcome, locale);
            const finalAvg =
              m.snapshot_summary?.final_average !== undefined
                ? m.snapshot_summary.final_average
                : primaryScoreAverage(m);
            const finalScale =
              m.snapshot_summary?.final_scale !== undefined
                ? m.snapshot_summary.final_scale
                : primaryScoreScale(m);
            const reviewCount = m.snapshot_summary?.review_count ?? m.score_summary?.review_count ?? 0;
            const subscores = m.snapshot_summary?.subscore_averages ?? m.score_summary?.subscore_averages ?? [];

            return (
              <article key={m.id} className="paper-card paper-card--archived">
                <div className="paper-card-head">
                  <div className="paper-card-title-group">
                    <div className="paper-card-kicker">
                      <span className="venue-chip">{m.venue}</span>
                      <code className="mono-id">{m.id}</code>
                      <span className="muted-meta tabular-nums">
                        · {t('dash.archivedAt', { date: formatShortDate(m.archived_at, resolvedTimezone) })}
                      </span>
                      {m.account_removed && (
                        <span className="pill pill--warn">
                          <UserX size={11} aria-hidden="true" /> {t('dash.accountRemoved')}
                        </span>
                      )}
                    </div>
                    <h3 className="paper-card-title">
                      <Link to={`/papers/${encodeURIComponent(m.id)}`}>{m.title || m.id}</Link>
                    </h3>
                  </div>

                  <div className="paper-card-badges">
                    <span className={`pill pill--${out.tone}`}>{out.label}</span>
                  </div>
                </div>

                <div className="archived-meta-band">
                  <div className="archived-score-box tabular-nums">
                    <span className="score-avg-label">{t('dash.finalAvg')}</span>
                    {finalAvg !== null && finalAvg !== undefined ? (
                      <>
                        <strong className="score-avg-value">{formatAverage(finalAvg)}</strong>
                        {finalScale != null && <span className="score-avg-scale">/ {finalScale}</span>}
                      </>
                    ) : (
                      <span className="muted-meta">—</span>
                    )}
                    <span className="muted-meta">({t('dash.reviewCount', { count: reviewCount })})</span>
                    {subscores.length > 0 && (
                      <div className="subscore-row">
                        {subscores.map((sub) => (
                          <span key={sub.field} className="subscore-pill tabular-nums">
                            <span className="subscore-label">{sub.label}</span>
                            <strong>{formatAverage(sub.average)}</strong>
                            {sub.scale != null && <span className="subscore-scale">/{sub.scale}</span>}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {m.archive_note && (
                    <p className="archive-note-text">{m.archive_note}</p>
                  )}
                </div>

                <div className="paper-card-actions">
                  <div className="paper-card-actions-left">
                    <Link to={`/papers/${encodeURIComponent(m.id)}`} className="btn btn-secondary btn-sm">
                      <FileText size={13} aria-hidden="true" />
                      <span>{t('dash.viewDetails')}</span>
                    </Link>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() =>
                        setEditMetaTarget({
                          id: m.id,
                          title: m.title || m.id,
                          currentOutcome: m.outcome,
                          currentNote: m.archive_note,
                        })
                      }
                    >
                      <Edit3 size={13} aria-hidden="true" />
                      <span>{t('dash.editNote')}</span>
                    </button>
                  </div>

                  <div className="paper-card-actions-right">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() =>
                        setUnarchiveTarget({
                          id: m.id,
                          title: m.title || m.id,
                          accountId: m.account_id,
                          accountRemoved: m.account_removed,
                        })
                      }
                    >
                      <RotateCcw size={13} aria-hidden="true" />
                      <span>{t('dash.unarchive')}</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-ghost--danger btn-sm"
                      onClick={() => openRemove(m, true)}
                    >
                      <Trash2 size={13} aria-hidden="true" />
                      <span>{t('dash.deletePermanently')}</span>
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
      </div>

      {/* Modals */}
      <ArchiveModal target={archiveTarget} onClose={() => setArchiveTarget(null)} />
      <EditArchiveMetaModal target={editMetaTarget} onClose={() => setEditMetaTarget(null)} />
      <UnarchiveModal
        target={unarchiveTarget}
        accounts={state?.accounts ?? []}
        onClose={() => setUnarchiveTarget(null)}
      />
      <RemovePaperModal
        target={removeTarget?.target ?? null}
        defaultPurge={removeTarget?.defaultPurge ?? false}
        onClose={() => setRemoveTarget(null)}
      />
      <TransferAccountModal
        target={transferTarget}
        accounts={state?.accounts ?? []}
        onClose={() => setTransferTarget(null)}
      />
    </div>
  );
}
