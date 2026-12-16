import React, { useEffect, useId, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  Archive,
  ArrowLeft,
  CheckCircle2,
  Clock,
  ExternalLink,
  KeyRound,
  Loader2,
  Plus,
  RotateCcw,
  Search,
  ShieldCheck,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';
import { ApiError, apiPost } from '../lib/api';
import { outcomeMeta } from '../lib/labels';
import { formatShortDate } from '../lib/time';
import type { PreviewResponse } from '../types';
import { MfaVerifier } from '../components/MfaVerifier';
import { Select } from '../components/Select';

export function AddPaperPage() {
  const { state, now, refreshState, pushToast } = useApp();
  const { t, locale, resolvedTimezone } = useI18n();
  const navigate = useNavigate();

  const [url, setUrl] = useState('');
  const [accountSelection, setAccountSelection] = useState<string>('public');
  const initializedSelectionRef = useRef(false);
  const probeInFlightRef = useRef(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [totpSecret, setTotpSecret] = useState('');

  const [probing, setProbing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [unarchiving, setUnarchiving] = useState(false);
  const [savingNewForMfa, setSavingNewForMfa] = useState(false);

  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [probeError, setProbeError] = useState<{
    status?: number;
    message: string;
    retryAt?: number;
    endpoint?: string;
    source?: string;
  } | null>(null);
  const [actionError, setActionError] = useState('');
  const [mfaTargetAccountId, setMfaTargetAccountId] = useState<string | null>(null);
  const [pendingNewAccountMfa, setPendingNewAccountMfa] = useState(false);

  const urlId = useId();
  const accountSelectId = useId();
  const userId = useId();
  const passId = useId();
  const totpId = useId();

  useEffect(() => {
    document.title = t('add.pageTitle');
  }, [t]);

  useEffect(() => {
    if (!initializedSelectionRef.current && state) {
      initializedSelectionRef.current = true;
      setAccountSelection(state.default_account_id || 'public');
    }
  }, [state]);

  const clearPreviewState = () => {
    setPreview(null);
    setProbeError(null);
    setActionError('');
    setMfaTargetAccountId(null);
    setPendingNewAccountMfa(false);
  };

  const runProbe = async (overrideAccountId?: string) => {
    if (probeInFlightRef.current) return;
    const targetAccount = overrideAccountId ?? accountSelection;
    probeInFlightRef.current = true;
    setProbing(true);
    setPreview(null);
    setProbeError(null);
    setActionError('');
    setPendingNewAccountMfa(false);

    try {
      const payload = {
        url: url.trim(),
        account_id: targetAccount,
        username: targetAccount === 'new' ? username.trim() : '',
        password: targetAccount === 'new' ? password : '',
        totp_secret: targetAccount === 'new' ? totpSecret.trim() : '',
      };
      const result = await apiPost<PreviewResponse>('monitors/preview', payload, {
        suppressUnauthorized: true,
      });
      setPreview(result);
      setMfaTargetAccountId(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setProbeError({
          status: err.status,
          message: err.message,
          retryAt: err.status === 429 ? err.retryAt ?? (err.retryAfter ? now + err.retryAfter : undefined) : undefined,
          endpoint: err.endpoint,
          source: err.source,
        });
        if (err.status === 428) {
          if (targetAccount !== 'public' && targetAccount !== 'new') {
            setMfaTargetAccountId(targetAccount);
          } else if (targetAccount === 'new') {
            setPendingNewAccountMfa(true);
          }
        }
      } else {
        setProbeError({ message: err instanceof Error ? err.message : t('add.probeFailed') });
      }
    } finally {
      probeInFlightRef.current = false;
      setProbing(false);
    }
  };

  const probeCooldown = probeError?.retryAt ? Math.max(0, Math.ceil(probeError.retryAt - now)) : 0;

  const handleProbeSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (probing || probeInFlightRef.current || probeCooldown > 0 || !url.trim()) return;
    void runProbe();
  };

  const handleSaveNewAccountAndStartMfa = async () => {
    if (savingNewForMfa) return;
    const cleanUser = username.trim();
    if (!cleanUser || !password) {
      setActionError(t('add.needCredentials'));
      return;
    }
    setSavingNewForMfa(true);
    setActionError('');
    try {
      const res = await apiPost<{ id: string }>('accounts', {
        username: cleanUser,
        password,
        ...(totpSecret.trim() ? { totp_secret: totpSecret.trim() } : {}),
      });
      await refreshState({ silent: true });
      setAccountSelection(res.id);
      setPassword('');
      setTotpSecret('');
      setPendingNewAccountMfa(false);
      setMfaTargetAccountId(res.id);
      pushToast(t('add.accountSavedForMfa'), 'success');
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setActionError(t('add.accountExistsConflict'));
      } else {
        setActionError(err instanceof Error ? err.message : t('add.saveAccountFailed'));
      }
    } finally {
      setSavingNewForMfa(false);
    }
  };

  const handleConfirmAdd = async () => {
    if (!preview) return;
    setAdding(true);
    setActionError('');
    try {
      const res = await apiPost<{ message: string }>('monitors', {
        preview_token: preview.preview_token,
      });
      await refreshState({ silent: true });
      pushToast(res.message || t('add.addSuccess'), 'success');
      navigate('/');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('add.addFailed'));
    } finally {
      setAdding(false);
    }
  };

  const handleUnarchiveDirectly = async () => {
    if (!preview) return;
    setUnarchiving(true);
    setActionError('');
    try {
      const targetAccountId =
        accountSelection === 'public' || accountSelection === 'new' ? null : accountSelection;
      const res = await apiPost<{ message: string }>(
        `monitors/${encodeURIComponent(preview.paper.id)}/unarchive`,
        {
          ...(accountSelection !== 'new' ? { account_id: targetAccountId } : {}),
          silent_resync: true,
        },
      );
      await refreshState({ silent: true });
      pushToast(res.message || t('add.unarchiveSuccess'), 'success');
      navigate(`/papers/${encodeURIComponent(preview.paper.id)}`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : t('add.unarchiveFailed'));
    } finally {
      setUnarchiving(false);
    }
  };

  const diagnosticLabel = (status?: number) => {
    switch (status) {
      case 426:
        return t('add.diag426');
      case 428:
        return t('add.diag428');
      case 429:
        return t('add.diag429');
      case 401:
        return t('add.diag401');
      case 403:
        return t('add.diag403');
      case 404:
        return t('add.diag404');
      default:
        return status ? t('add.diagOther', { status }) : t('add.diagGeneric');
    }
  };

  const mfaAccountLabel = state?.accounts.find((a) => a.id === mfaTargetAccountId)?.username;

  return (
    <div className="page-stack narrow-page">
      <div className="page-head">
        <Link to="/" className="back-link">
          <ArrowLeft size={14} aria-hidden="true" />
          <span>{t('detail.backToWorkspace')}</span>
        </Link>
        <h1>{t('add.heading')}</h1>
        <p className="field-hint">{t('add.subtitle')}</p>
      </div>

      <section className="surface form-card">
        <form className="stack-form" onSubmit={handleProbeSubmit}>
          <div className="field">
            <label htmlFor={urlId}>{t('add.urlLabel')}</label>
            <input
              id={urlId}
              type="text"
              placeholder={t('add.urlPlaceholder')}
              value={url}
              onChange={(e) => {
                setUrl(e.target.value);
                clearPreviewState();
              }}
              required
              autoFocus
            />
          </div>

          <div className="field">
            <label htmlFor={accountSelectId}>{t('add.identityLabel')}</label>
            <Select
              id={accountSelectId}
              value={accountSelection}
              onChange={(val) => {
                setAccountSelection(val);
                clearPreviewState();
              }}
              options={[
                { value: 'public', label: t('common.publicAccess') },
                ...(state?.accounts ?? []).map((acc) => ({
                  value: acc.id,
                  label: t('add.savedAccountOption', {
                    username: acc.username,
                    defaultSuffix: acc.is_default ? ` · ${t('common.defaultTag')}` : '',
                  }),
                })),
                { value: 'new', label: t('add.newAccountOption') },
              ]}
            />
            <p className="field-hint">
              {accountSelection === 'public'
                ? t('add.hintPublic')
                : accountSelection === 'new'
                  ? t('add.hintNew')
                  : t('add.hintSaved')}
            </p>
          </div>

          {accountSelection === 'new' && (
            <>
              <div className="subform-grid">
                <div className="field">
                  <label htmlFor={userId}>{t('add.emailLabel')}</label>
                  <input
                    id={userId}
                    type="text"
                    autoComplete="username"
                    placeholder="author@university.edu"
                    value={username}
                    onChange={(e) => {
                      setUsername(e.target.value);
                      clearPreviewState();
                    }}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor={passId}>{t('add.passwordLabel')}</label>
                  <input
                    id={passId}
                    type="password"
                    autoComplete="current-password"
                    placeholder={t('add.passwordPlaceholder')}
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      clearPreviewState();
                    }}
                    required
                  />
                </div>
              </div>

              <details className="totp-details">
                <summary>
                  <ShieldCheck size={14} aria-hidden="true" />
                  <span>{t('add.totpSummary')}</span>
                </summary>
                <div className="field totp-details-body">
                  <label htmlFor={totpId}>{t('add.totpLabel')}</label>
                  <input
                    id={totpId}
                    type="password"
                    autoComplete="off"
                    placeholder={t('add.totpPlaceholder')}
                    value={totpSecret}
                    onChange={(e) => {
                      setTotpSecret(e.target.value);
                      clearPreviewState();
                    }}
                  />
                  <p className="field-hint">{t('add.totpHint')}</p>
                </div>
              </details>
            </>
          )}

          <div className="form-actions">
            <button
              type="submit"
              className="btn btn-primary"
              disabled={probing || probeCooldown > 0 || !url.trim()}
            >
              {probing ? (
                <>
                  <Loader2 size={15} className="spin" aria-hidden="true" />
                  <span>{t('add.probing')}</span>
                </>
              ) : probeCooldown > 0 ? (
                <>
                  <Clock size={15} aria-hidden="true" />
                  <span className="tabular-nums">{t('add.cooldownBtn', { seconds: probeCooldown })}</span>
                </>
              ) : (
                <>
                  <Search size={15} aria-hidden="true" />
                  <span>{t('add.probeBtn')}</span>
                </>
              )}
            </button>
          </div>
        </form>

        {/* Diagnostic Error Box */}
        {probeError && (
          <div
            className={`diag-alert ${probeError.status === 428 ? 'diag-alert--info' : 'diag-alert--warn'}`}
            role="alert"
          >
            <div className="diag-alert-head">
              {probeError.status === 428 ? (
                <KeyRound size={16} aria-hidden="true" />
              ) : (
                <AlertTriangle size={16} aria-hidden="true" />
              )}
              <strong>{diagnosticLabel(probeError.status)}</strong>
            </div>
            <p>{probeError.message}</p>
            {probeCooldown > 0 && (
              <p className="field-hint tabular-nums">
                {probeError.source === 'local_cooldown' ? t('add.localCooldown') : t('add.upstreamLimit')}
                {probeError.endpoint ? ` (${probeError.endpoint})` : ''}
                {t('add.waitRetry', { seconds: probeCooldown })}
              </p>
            )}

            {pendingNewAccountMfa && (
              <div className="diag-alert-action">
                <p className="field-hint">{t('add.newAccountMfaHint')}</p>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={savingNewForMfa}
                  onClick={handleSaveNewAccountAndStartMfa}
                >
                  <KeyRound size={14} aria-hidden="true" />
                  <span>{savingNewForMfa ? t('add.savingAccount') : t('add.saveAccountAndMfa')}</span>
                </button>
                {actionError && (
                  <p className="inline-error" role="alert">
                    {actionError}{' '}
                    <Link to="/settings?tab=accounts" className="btn-link">
                      {t('detail.manageAccounts')}
                    </Link>
                  </p>
                )}
              </div>
            )}
          </div>
        )}

        {/* Built-in Inline MFA Loop */}
        {mfaTargetAccountId && (
          <div className="inline-mfa-container">
            <MfaVerifier
              key={mfaTargetAccountId}
              accountId={mfaTargetAccountId}
              accountLabel={mfaAccountLabel}
              autoStart
              onAuthenticated={() => {
                void runProbe(mfaTargetAccountId);
              }}
              onClose={() => setMfaTargetAccountId(null)}
            />
          </div>
        )}

        {/* Preview Result Card */}
        {preview && (
          <section className="preview-card" aria-label={t('add.previewReady')}>
            <div className="preview-card-head">
              <div className="preview-status-ok">
                <CheckCircle2 size={16} aria-hidden="true" />
                <span>{t('add.previewReady')}</span>
              </div>
              <a
                href={`https://openreview.net/forum?id=${encodeURIComponent(preview.paper.id)}`}
                target="_blank"
                rel="noopener noreferrer"
                className="btn-link"
              >
                <span>{t('detail.openreviewSite')}</span>
                <ExternalLink size={12} aria-hidden="true" />
              </a>
            </div>

            <div className="paper-card-kicker">
              <span className="venue-chip">{preview.paper.venue}</span>
              {preview.paper.submission_number && (
                <span className="mono-meta tabular-nums">#{preview.paper.submission_number}</span>
              )}
              <code className="mono-id">{preview.paper.id}</code>
            </div>
            <h2 className="preview-title">{preview.paper.title}</h2>

            <dl className="preview-meta-grid tabular-nums">
              <div>
                <dt>{t('add.identityLabel')}</dt>
                <dd>{preview.paper.access === 'account' ? 'OpenReview Account' : t('common.publicAccess')}</dd>
              </div>
              <div>
                <dt>{t('detail.visibleNotes', { count: preview.paper.visible_notes })}</dt>
                <dd>{t('add.previewVisibleNotes', { count: preview.paper.visible_notes })}</dd>
              </div>
            </dl>

            {preview.monitor_status === 'archived' ? (
              <div className="preview-archived-box">
                <div className="preview-archived-head">
                  <Archive size={16} aria-hidden="true" />
                  <strong>{t('add.previewArchivedTitle')}</strong>
                  {preview.archive_state?.outcome && (
                    <span className={`pill pill--${outcomeMeta(preview.archive_state.outcome, locale).tone}`}>
                      {outcomeMeta(preview.archive_state.outcome, locale).label}
                    </span>
                  )}
                </div>
                <p className="field-hint">
                  {t('add.previewArchivedDesc', {
                    date: formatShortDate(preview.archive_state?.archived_at, resolvedTimezone),
                  })}
                </p>
                {preview.archive_state?.archive_note && (
                  <p className="field-hint">{preview.archive_state.archive_note}</p>
                )}
                <div className="preview-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={unarchiving}
                    onClick={handleUnarchiveDirectly}
                  >
                    <RotateCcw size={14} aria-hidden="true" />
                    <span>{unarchiving ? t('add.restoring') : t('add.restoreDirectly')}</span>
                  </button>
                  <Link
                    to={`/papers/${encodeURIComponent(preview.paper.id)}`}
                    className="btn btn-secondary"
                  >
                    {t('dash.viewDetails')}
                  </Link>
                </div>
              </div>
            ) : preview.monitor_status === 'active' || preview.already_monitored ? (
              <div className="preview-actions">
                <span className="pill pill--good">{t('add.previewAlreadyActive')}</span>
                <Link
                  to={`/papers/${encodeURIComponent(preview.paper.id)}`}
                  className="btn btn-secondary btn-sm"
                >
                  {t('add.previewGoDetail')}
                </Link>
              </div>
            ) : (
              <div className="preview-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={adding}
                  onClick={handleConfirmAdd}
                >
                  <Plus size={15} aria-hidden="true" />
                  <span>{adding ? t('add.confirmAdding') : t('add.confirmAdd')}</span>
                </button>
              </div>
            )}

            {actionError && (
              <p className="inline-error" role="alert">
                {actionError}
              </p>
            )}
          </section>
        )}
      </section>
    </div>
  );
}
