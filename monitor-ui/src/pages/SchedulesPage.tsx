import React, { useCallback, useEffect, useId, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  Archive,
  CalendarPlus,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Loader2,
  RefreshCw,
  Save,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';
import { apiGet, apiPost } from '../lib/api';
import { outcomeMeta } from '../lib/labels';
import { calendarDate, dateLabel, formatClockInZone, formatTime } from '../lib/time';
import type { ProgressEvent, SchedulesResponse, ScheduleVenueItem } from '../types';
import { Modal } from '../components/Modal';
import { Select } from '../components/Select';
import { Switch } from '../components/Switch';

function randomCustomKey(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return (
    'custom-' +
    Array.from(bytes)
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('')
  );
}

interface EventDraft {
  key: string;
  isNew: boolean;
  typeSelect: string;
  label: string;
  date: string;
  time: string;
  timezone: string;
  sourceUrl: string;
  announcement: boolean;
  revision: number;
}

export function SchedulesPage() {
  const { refreshState, pushToast } = useApp();
  const { t, locale, resolvedTimezone } = useI18n();
  const timeOpts = { timeZone: resolvedTimezone, locale };
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedVenue = searchParams.get('venue') || '';

  const [data, setData] = useState<SchedulesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  const [sourceUrl, setSourceUrl] = useState('');
  const [sourceDirty, setSourceDirty] = useState(false);
  const [sourceRevision, setSourceRevision] = useState(0);
  const [savingSource, setSavingSource] = useState(false);
  const [refreshingSchedule, setRefreshingSchedule] = useState(false);
  const [sourceError, setSourceError] = useState('');
  const [actionError, setActionError] = useState('');
  const [archivedPapersOpen, setArchivedPapersOpen] = useState(false);

  const [eventDraft, setEventDraft] = useState<EventDraft | null>(null);
  const [savingEvent, setSavingEvent] = useState(false);
  const [eventError, setEventError] = useState('');

  const venueSelectId = useId();
  const sourceInputId = useId();

  const commonTimezones = useMemo(
    () => [
      { value: '', label: t('sched.tzUnspecified') },
      { value: 'AoE', label: 'AoE (Anywhere on Earth, UTC-12)' },
      { value: 'UTC', label: 'UTC' },
      { value: 'Asia/Shanghai', label: 'Asia/Shanghai (UTC+8)' },
      { value: 'America/New_York', label: 'America/New_York' },
      { value: 'America/Los_Angeles', label: 'America/Los_Angeles' },
      { value: 'Europe/London', label: 'Europe/London' },
      { value: 'Asia/Tokyo', label: 'Asia/Tokyo (UTC+9)' },
    ],
    [t],
  );

  useEffect(() => {
    document.title = t('sched.pageTitle');
  }, [t]);

  const fetchSchedules = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const res = await apiGet<SchedulesResponse>('schedules');
      setData(res);
      setLoadError('');
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : t('sched.loadFailed');
      setLoadError(msg);
      return null;
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void fetchSchedules();
  }, [fetchSchedules]);

  const selectedVenue: ScheduleVenueItem | null = useMemo(() => {
    if (!data?.venues.length) return null;
    return data.venues.find((v) => v.venue_id === requestedVenue) ?? data.venues[0];
  }, [data, requestedVenue]);

  const selectedVenueId = selectedVenue?.venue_id ?? '';
  const selectedVenueRev = selectedVenue?.config.revision ?? 0;
  const selectedVenueUrl = selectedVenue?.config.source_url ?? '';

  useEffect(() => {
    setSourceDirty(false);
    setArchivedPapersOpen(false);
    setSourceError('');
    setActionError('');
  }, [selectedVenueId]);

  useEffect(() => {
    if (!sourceDirty && selectedVenue) {
      setSourceUrl(selectedVenueUrl);
      setSourceRevision(selectedVenueRev);
    }
  }, [selectedVenue, selectedVenueUrl, selectedVenueRev, sourceDirty]);

  const isJobRunning = selectedVenue?.job?.status === 'running';
  useEffect(() => {
    if (!isJobRunning) return;
    const id = window.setInterval(() => {
      if (!document.hidden) void fetchSchedules(true);
    }, 2500);
    return () => window.clearInterval(id);
  }, [isJobRunning, fetchSchedules]);

  const persistConfig = async (
    venueId: string,
    revision: number,
    config: ScheduleVenueItem['config'],
  ) => {
    const res = await apiPost<{ message: string; revision: number }>('schedules/save', {
      venue_id: venueId,
      revision,
      source_url: config.source_url || '',
      events: config.events,
      hidden_keys: config.hidden_keys,
    });
    await fetchSchedules(true);
    await refreshState({ silent: true });
    return res;
  };

  const handleSaveSourceOnly = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedVenue) return;
    setSavingSource(true);
    setSourceError('');
    try {
      const nextCfg = structuredClone(selectedVenue.config);
      nextCfg.source_url = sourceUrl.trim();
      const res = await persistConfig(selectedVenue.venue_id, sourceRevision, nextCfg);
      setSourceDirty(false);
      setSourceRevision(res.revision);
      pushToast(res.message, 'success');
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : t('sched.saveLinkFailed'));
    } finally {
      setSavingSource(false);
    }
  };

  const handleSaveAndRefresh = async () => {
    if (!selectedVenue) return;
    setRefreshingSchedule(true);
    setSourceError('');
    try {
      if (sourceDirty) {
        const nextCfg = structuredClone(selectedVenue.config);
        nextCfg.source_url = sourceUrl.trim();
        const saved = await persistConfig(selectedVenue.venue_id, sourceRevision, nextCfg);
        setSourceDirty(false);
        setSourceRevision(saved.revision);
      }
      const res = await apiPost<{ message: string }>('schedules/refresh', {
        venue_id: selectedVenue.venue_id,
      });
      pushToast(res.message, 'success');
      await fetchSchedules(true);
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : t('sched.refreshFailed'));
    } finally {
      setRefreshingSchedule(false);
    }
  };

  const openEventEditor = (event?: ProgressEvent) => {
    if (!selectedVenue || !data) return;
    let date = event?.date || '';
    let time = event?.time || '';
    let timezone = event ? event.timezone || '' : resolvedTimezone;
    if (event?.precision === 'timestamp' && typeof event.at === 'number' && !time) {
      date = calendarDate(event.at, resolvedTimezone);
      time = formatClockInZone(event.at, resolvedTimezone);
      timezone = resolvedTimezone;
    }
    const isStandardType = Boolean(event && data.event_types[event.key]);
    setEventError('');
    setEventDraft({
      key: event?.key || randomCustomKey(),
      isNew: !event,
      typeSelect: event ? (isStandardType ? event.key : 'custom') : 'decision',
      label: event?.label || (data.event_types.decision ?? ''),
      date,
      time,
      timezone,
      sourceUrl: event?.source_url || '',
      announcement:
        Boolean(event?.announcement) ||
        ['decision', 'review_release', 'response_start', 'meta_release'].includes(
          event?.key || 'decision',
        ),
      revision: selectedVenue.config.revision,
    });
  };

  const handleSaveEvent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedVenue || !eventDraft) return;
    setSavingEvent(true);
    setEventError('');
    try {
      const nextCfg = structuredClone(selectedVenue.config);
      const finalKey = eventDraft.isNew
        ? eventDraft.typeSelect === 'custom'
          ? eventDraft.key
          : eventDraft.typeSelect
        : eventDraft.key;
      const node = {
        key: finalKey,
        label: eventDraft.label.trim(),
        date: eventDraft.date,
        time: eventDraft.time.trim(),
        timezone: eventDraft.timezone || null,
        source_url: eventDraft.sourceUrl.trim(),
        announcement: eventDraft.announcement,
      };
      nextCfg.events = nextCfg.events.filter((item) => item.key !== finalKey);
      nextCfg.events.push(node);
      nextCfg.hidden_keys = nextCfg.hidden_keys.filter((k) => k !== finalKey);
      const res = await persistConfig(selectedVenue.venue_id, eventDraft.revision, nextCfg);
      pushToast(res.message, 'success');
      setEventDraft(null);
    } catch (err) {
      setEventError(err instanceof Error ? err.message : t('sched.saveNodeFailed'));
    } finally {
      setSavingEvent(false);
    }
  };

  const handleEventQuickAction = async (event: ProgressEvent) => {
    if (!selectedVenue) return;
    setActionError('');
    try {
      const nextCfg = structuredClone(selectedVenue.config);
      if (event.source === 'manual') {
        nextCfg.events = nextCfg.events.filter((item) => item.key !== event.key);
      } else if (event.hidden) {
        nextCfg.hidden_keys = nextCfg.hidden_keys.filter((k) => k !== event.key);
      } else {
        nextCfg.hidden_keys = Array.from(new Set([...nextCfg.hidden_keys, event.key]));
      }
      const res = await persistConfig(selectedVenue.venue_id, selectedVenue.config.revision, nextCfg);
      pushToast(res.message, 'success');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('sched.updateNodeFailed'));
    }
  };

  if (loading && !data) {
    return (
      <div className="page-loading">
        <Loader2 size={20} className="spin" aria-hidden="true" />
        <span>{t('sched.loading')}</span>
      </div>
    );
  }

  if (loadError && !data) {
    return (
      <section className="empty-card">
        <h2>{t('sched.loadFailed')}</h2>
        <p className="inline-error">{loadError}</p>
        <button type="button" className="btn btn-secondary" onClick={() => void fetchSchedules()}>
          {t('common.retry')}
        </button>
      </section>
    );
  }

  const manualKeys = new Set((selectedVenue?.config.events ?? []).map((e) => e.key));
  const hiddenKeys = new Set(selectedVenue?.config.hidden_keys ?? []);
  const combinedEvents: ProgressEvent[] = selectedVenue
    ? [
        ...selectedVenue.events,
        ...(selectedVenue.automatic.events ?? [])
          .filter((ev) => hiddenKeys.has(ev.key) && !manualKeys.has(ev.key))
          .map((ev) => ({ ...ev, hidden: true })),
      ]
    : [];
  const unresolvedConflicts = (selectedVenue?.automatic.conflicts ?? []).filter(
    (c) => !manualKeys.has(c.key) && !hiddenKeys.has(c.key),
  );

  return (
    <div className="page-stack">
      <div className="page-head page-head--row">
        <div>
          <h1>{t('sched.heading')}</h1>
          <p className="field-hint">{t('sched.subtitle')}</p>
        </div>

        {data && data.venues.length > 0 && (
          <div className="venue-picker-wrap">
            <label htmlFor={venueSelectId} className="sr-only">
              {t('sched.selectVenueAria')}
            </label>
            <Select
              id={venueSelectId}
              size="compact"
              value={selectedVenue?.venue_id || ''}
              onChange={(val) => setSearchParams({ venue: val })}
              options={data.venues.map((v) => ({
                value: v.venue_id,
                label: t('sched.venueOption', {
                  title: v.title,
                  active: v.active_count,
                  archivedPart:
                    v.archived_count > 0
                      ? t('sched.venueOptionArchived', { count: v.archived_count })
                      : '',
                }),
              }))}
            />
          </div>
        )}
      </div>

      {!selectedVenue ? (
        <section className="empty-card">
          <h2>{t('sched.emptyTitle')}</h2>
          <p className="field-hint">{t('sched.emptyDesc')}</p>
          <Link to="/add" className="btn btn-primary">
            {t('dash.addMonitorPaper')}
          </Link>
        </section>
      ) : (
        <div className="schedule-grid">
          <section className="surface schedule-side">
            <div className="panel-header">
              <h2>{selectedVenue.title}</h2>
              <span
                className={`pill ${
                  isJobRunning
                    ? 'pill--info'
                    : selectedVenue.refresh_failed || selectedVenue.job?.status === 'failed'
                      ? 'pill--warn'
                      : selectedVenue.automatic.events?.length
                        ? 'pill--good'
                        : 'pill--muted'
                }`}
              >
                {isJobRunning
                  ? t('sched.statusSyncing')
                  : selectedVenue.refresh_failed || selectedVenue.job?.status === 'failed'
                    ? t('sched.statusFailed')
                    : selectedVenue.automatic.events?.length
                      ? t('sched.statusAuto')
                      : t('sched.statusManual')}
              </span>
            </div>
            <code className="mono-id">{selectedVenue.venue_id}</code>

            <div className="schedule-papers-block">
              <div className="schedule-papers-counts tabular-nums">
                <span className="pill pill--good">
                  {t('sched.activePapersPill', { count: selectedVenue.active_count })}
                </span>
                {selectedVenue.archived_count > 0 && (
                  <span className="pill pill--muted">
                    {t('sched.archivedPapersPill', { count: selectedVenue.archived_count })}
                  </span>
                )}
              </div>

              {selectedVenue.active_papers.length > 0 ? (
                <ul className="schedule-paper-list">
                  {selectedVenue.active_papers.map((p) => (
                    <li key={p.id}>
                      <Link to={`/papers/${encodeURIComponent(p.id)}`}>{p.title}</Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="field-hint">{t('sched.noActivePapers')}</p>
              )}

              {selectedVenue.archived_papers.length > 0 && (
                <div className="archived-collapse">
                  <button
                    type="button"
                    className="btn-link btn-link--muted"
                    aria-expanded={archivedPapersOpen}
                    onClick={() => setArchivedPapersOpen((v) => !v)}
                  >
                    {archivedPapersOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                    <Archive size={13} aria-hidden="true" />
                    <span>{t('sched.toggleArchivedPapers', { count: selectedVenue.archived_papers.length })}</span>
                  </button>
                  {archivedPapersOpen && (
                    <ul className="schedule-paper-list schedule-paper-list--archived">
                      {selectedVenue.archived_papers.map((p) => (
                        <li key={p.id}>
                          <Link to={`/papers/${encodeURIComponent(p.id)}`}>{p.title}</Link>
                          <span className={`pill pill--xs pill--${outcomeMeta(p.outcome, locale).tone}`}>
                            {outcomeMeta(p.outcome, locale).label}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>

            <hr className="divider" />

            <form className="stack-form" onSubmit={handleSaveSourceOnly}>
              <div className="field">
                <label htmlFor={sourceInputId}>{t('sched.officialUrlLabel')}</label>
                <input
                  id={sourceInputId}
                  type="url"
                  placeholder="https://conference.org/dates"
                  value={sourceUrl}
                  onChange={(e) => {
                    setSourceUrl(e.target.value);
                    setSourceDirty(true);
                  }}
                />
                <p className="field-hint">
                  {selectedVenue.automatic.discovered_url
                    ? `OpenReview: ${selectedVenue.automatic.discovered_url}`
                    : t('sched.officialUrlHint')}
                </p>
              </div>

              <div className="schedule-source-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={isJobRunning || refreshingSchedule || savingSource}
                  onClick={() => void handleSaveAndRefresh()}
                >
                  <RefreshCw
                    size={13}
                    className={isJobRunning || refreshingSchedule ? 'spin' : ''}
                    aria-hidden="true"
                  />
                  <span>
                    {isJobRunning || refreshingSchedule ? t('sched.syncingBtn') : t('sched.syncNow')}
                  </span>
                </button>
                {sourceDirty && (
                  <button
                    type="submit"
                    className="btn btn-secondary btn-sm"
                    disabled={savingSource || refreshingSchedule}
                  >
                    <Save size={13} aria-hidden="true" />
                    <span>{savingSource ? t('common.saving') : t('sched.saveLink')}</span>
                  </button>
                )}
              </div>

              {sourceError && (
                <p className="inline-error" role="alert">
                  {sourceError}
                </p>
              )}

              <p className="field-hint">
                {selectedVenue.checked_at
                  ? t('sched.lastSynced', { time: formatTime(selectedVenue.checked_at, timeOpts) })
                  : selectedVenue.job?.message || ''}
              </p>
            </form>
          </section>

          <section className="surface schedule-main">
            <div className="panel-header">
              <h2>
                {t('sched.milestonesTitle')} ({combinedEvents.length})
              </h2>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => openEventEditor()}
              >
                <CalendarPlus size={14} aria-hidden="true" />
                <span>{t('sched.addMilestone')}</span>
              </button>
            </div>

            {actionError && (
              <p className="inline-error" role="alert">
                {actionError}
              </p>
            )}

            {unresolvedConflicts.length > 0 && (
              <div className="conflicts-stack">
                {unresolvedConflicts.map((conflict) => (
                  <div key={conflict.key} className="conflict-card">
                    <div className="conflict-head">
                      <AlertTriangle size={14} aria-hidden="true" />
                      <strong>
                        {conflict.label} · {t('sched.conflictsTitle')}
                      </strong>
                    </div>
                    <p className="field-hint">{t('sched.conflictsDesc')}</p>
                    <div className="conflict-candidates">
                      {conflict.candidates.map((cand, i) => (
                        <div key={`${conflict.key}-${i}`} className="conflict-row">
                          <span className="tabular-nums">{dateLabel(cand, timeOpts)}</span>
                          <button
                            type="button"
                            className="btn btn-ghost btn-xs"
                            onClick={() => openEventEditor(cand)}
                          >
                            {t('sched.adoptCandidate')}
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {combinedEvents.length === 0 ? (
              <div className="empty-card empty-card--compact">
                <p className="field-hint">{t('sched.noEvents')}</p>
              </div>
            ) : (
              <div className="schedule-events-list">
                {combinedEvents.map((ev) => (
                  <article
                    key={`${ev.key}-${ev.source || ''}`}
                    className={`schedule-event-row ${ev.hidden ? 'is-hidden' : ''}`}
                  >
                    <div className="schedule-event-info">
                      <div className="schedule-event-head">
                        <strong>{ev.label}</strong>
                        <span
                          className={`pill pill--xs ${
                            ev.hidden
                              ? 'pill--muted'
                              : ev.source === 'manual'
                                ? 'pill--info'
                                : 'pill--good'
                          }`}
                        >
                          {ev.hidden
                            ? t('sched.hiddenBadge')
                            : ev.source === 'manual'
                              ? t('detail.srcManual')
                              : ev.source === 'openreview'
                                ? t('detail.srcOpenReview')
                                : t('detail.srcOfficial')}
                        </span>
                      </div>
                      <div className="schedule-event-date tabular-nums">{dateLabel(ev, timeOpts)}</div>
                      {ev.automatic_value && (
                        <p className="field-hint">
                          {t('detail.srcOfficial')}: {dateLabel(ev.automatic_value, timeOpts)}
                        </p>
                      )}
                      {ev.source_url && (
                        <a
                          href={ev.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="btn-link"
                        >
                          <span>{t('detail.viewSource')}</span>
                          <ExternalLink size={11} aria-hidden="true" />
                        </a>
                      )}
                    </div>

                    <div className="schedule-event-actions">
                      {!ev.hidden && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-xs"
                          onClick={() => openEventEditor(ev)}
                        >
                          {t('sched.editBtn')}
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-ghost btn-xs"
                        onClick={() => void handleEventQuickAction(ev)}
                      >
                        {ev.hidden
                          ? t('sched.showNode')
                          : ev.source === 'manual'
                            ? ev.automatic_value
                              ? t('sched.removeOverride')
                              : t('common.delete')
                            : t('sched.hideNode')}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      <Modal
        open={!!eventDraft}
        title={eventDraft?.isNew ? t('sched.modalAddTitle') : t('sched.modalEditTitle')}
        subtitle={selectedVenue?.title}
        onClose={() => setEventDraft(null)}
        variant="drawer"
        size="sm"
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setEventDraft(null)}
              disabled={savingEvent}
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              form="schedule-event-drawer-form"
              className="btn btn-primary"
              disabled={savingEvent}
            >
              {savingEvent ? t('common.saving') : t('common.save')}
            </button>
          </>
        }
      >
        {eventDraft && data && (
          <form id="schedule-event-drawer-form" className="modal-form" onSubmit={handleSaveEvent}>
            <div className="field">
              <label htmlFor="ev-type">{t('sched.nodeTypeLabel')}</label>
              <Select
                id="ev-type"
                value={eventDraft.typeSelect}
                disabled={!eventDraft.isNew}
                onChange={(val) => {
                  setEventDraft((prev) =>
                    prev
                      ? {
                          ...prev,
                          typeSelect: val,
                          label: val === 'custom' ? prev.label : data.event_types[val] || prev.label,
                          announcement: ['decision', 'review_release', 'response_start', 'meta_release'].includes(val),
                        }
                      : null,
                  );
                }}
                options={[
                  ...Object.entries(data.event_types).map(([key, label]) => ({
                    value: key,
                    label,
                  })),
                  { value: 'custom', label: t('sched.customNodeType') },
                ]}
              />
            </div>

            <div className="field">
              <label htmlFor="ev-label">{t('sched.nodeLabelInput')}</label>
              <input
                id="ev-label"
                type="text"
                maxLength={100}
                value={eventDraft.label}
                onChange={(e) =>
                  setEventDraft((prev) => (prev ? { ...prev, label: e.target.value } : null))
                }
                required
              />
            </div>

            <div className="subform-grid">
              <div className="field">
                <label htmlFor="ev-date">{t('sched.dateLabel')}</label>
                <input
                  id="ev-date"
                  type="date"
                  value={eventDraft.date}
                  onChange={(e) =>
                    setEventDraft((prev) => (prev ? { ...prev, date: e.target.value } : null))
                  }
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="ev-time">{t('sched.timeLabel')}</label>
                <input
                  id="ev-time"
                  type="time"
                  value={eventDraft.time}
                  onChange={(e) =>
                    setEventDraft((prev) => (prev ? { ...prev, time: e.target.value } : null))
                  }
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="ev-zone">{t('sched.timezoneLabel')}</label>
              <Select
                id="ev-zone"
                value={eventDraft.timezone}
                onChange={(val) =>
                  setEventDraft((prev) => (prev ? { ...prev, timezone: val } : null))
                }
                options={[
                  ...commonTimezones.map((z) => ({
                    value: z.value,
                    label: z.label,
                  })),
                  ...(eventDraft.timezone && !commonTimezones.some((z) => z.value === eventDraft.timezone)
                    ? [{ value: eventDraft.timezone, label: eventDraft.timezone }]
                    : []),
                ]}
              />
              <p className="field-hint">{t('sched.timeHint')}</p>
            </div>

            <div className="field">
              <label htmlFor="ev-source">{t('sched.sourceUrlInput')}</label>
              <input
                id="ev-source"
                type="url"
                placeholder="https://..."
                value={eventDraft.sourceUrl}
                onChange={(e) =>
                  setEventDraft((prev) => (prev ? { ...prev, sourceUrl: e.target.value } : null))
                }
              />
            </div>

            <Switch
              checked={eventDraft.announcement}
              onChange={(checked) =>
                setEventDraft((prev) => (prev ? { ...prev, announcement: checked } : null))
              }
              label={t('sched.announcementCheck')}
            />

            {eventError && (
              <p className="inline-error" role="alert">
                {eventError}
              </p>
            )}
          </form>
        )}
      </Modal>
    </div>
  );
}
