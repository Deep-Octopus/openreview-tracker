import React, { useEffect, useId, useRef, useState } from 'react';
import { ShieldCheck, Mail, KeyRound, Loader2, Clock, RefreshCw } from 'lucide-react';
import { ApiError, apiPost } from '../lib/api';
import { formatTime } from '../lib/time';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';
import type { MfaAuthResponse } from '../types';
import { Select } from './Select';

interface MfaVerifierProps {
  accountId: string;
  accountLabel?: string;
  autoStart?: boolean;
  onAuthenticated?: () => void;
  onClose?: () => void;
}

type CooldownTarget = 'login' | 'email' | 'verify';

interface RateLimitInfo {
  target: CooldownTarget;
  endpoint: string;
  source: string;
  retryAt: number;
}

// Deduplicate concurrent autoStart requests per account (including React StrictMode double-mount).
const inFlightAutoStarts = new Map<string, Promise<MfaAuthResponse>>();

function startAuthOnce(accountId: string): Promise<MfaAuthResponse> {
  const existing = inFlightAutoStarts.get(accountId);
  if (existing) return existing;
  const req = apiPost<MfaAuthResponse>(`accounts/${encodeURIComponent(accountId)}/auth`, {
    action: 'start',
  }).finally(() => {
    inFlightAutoStarts.delete(accountId);
  });
  inFlightAutoStarts.set(accountId, req);
  return req;
}

export function MfaVerifier({
  accountId,
  accountLabel,
  autoStart = false,
  onAuthenticated,
  onClose,
}: MfaVerifierProps) {
  const { now } = useApp();
  const { t, locale, resolvedTimezone } = useI18n();
  const timeOpts = { timeZone: resolvedTimezone, locale };
  const nowRef = useRef(now);
  nowRef.current = now;

  const inFlightRef = useRef(false);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [authState, setAuthState] = useState<MfaAuthResponse | null>(null);
  const [method, setMethod] = useState<string>('totp');
  const [code, setCode] = useState('');
  const [hint, setHint] = useState('');
  const [error, setError] = useState('');
  const [expiredPrompt, setExpiredPrompt] = useState(false);
  const [cooldowns, setCooldowns] = useState<{ login: number; email: number; verify: number }>({
    login: 0,
    email: 0,
    verify: 0,
  });
  const [rateLimitInfo, setRateLimitInfo] = useState<RateLimitInfo | null>(null);

  const methodInputId = useId();
  const codeInputId = useId();

  const applyResult = (res: MfaAuthResponse, notifyIfAuth: boolean) => {
    setAuthState(res);
    setError('');
    setExpiredPrompt(false);
    setCooldowns((prev) => ({
      login: Math.max(prev.login, res.login_retry_at || 0),
      email: Math.max(prev.email, res.email_retry_at || 0),
      verify: Math.max(prev.verify, res.verify_retry_at || 0),
    }));
    if (res.status === 'mfa_required' && res.methods?.length) {
      setMethod((prev) =>
        res.methods?.includes(prev)
          ? prev
          : res.preferred_method && res.methods?.includes(res.preferred_method)
            ? res.preferred_method
            : res.methods![0],
      );
    }
    if (res.status === 'authenticated' && notifyIfAuth) {
      onAuthenticated?.();
    }
  };

  const applyFailure = (err: unknown, fallback: string, defaultTarget: CooldownTarget) => {
    if (err instanceof ApiError) {
      if (err.code === 'mfa_expired') {
        setAuthState((prev) => ({
          status: 'unverified',
          login_retry_at: prev?.login_retry_at ?? 0,
          mfa_blocked: prev?.mfa_blocked,
          has_mfa: prev?.has_mfa,
          totp_configured: prev?.totp_configured,
        }));
        setCode('');
        setHint('');
        setExpiredPrompt(true);
        setError(err.message || t('mfa.expiredRestart'));
        return;
      }
      if (err.status === 429) {
        const target: CooldownTarget =
          err.endpoint === '/login'
            ? 'login'
            : err.endpoint === '/mfa/challenge'
              ? 'email'
              : err.endpoint === '/mfa/verify'
                ? 'verify'
                : defaultTarget;
        const retryAt =
          err.retryAt ?? (err.retryAfter ? nowRef.current + err.retryAfter : nowRef.current + 60);
        setCooldowns((prev) => ({
          ...prev,
          [target]: Math.max(prev[target], retryAt),
        }));
        setRateLimitInfo({
          target,
          endpoint: err.endpoint || (target === 'login' ? '/login' : target === 'email' ? '/mfa/challenge' : '/mfa/verify'),
          source: err.source || 'upstream',
          retryAt,
        });
      }
      setError(err.message || fallback);
      return;
    }
    setError(err instanceof Error ? err.message : fallback);
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    setHint('');
    setExpiredPrompt(false);
    setRateLimitInfo(null);
    setCooldowns({ login: 0, email: 0, verify: 0 });

    const init = async () => {
      try {
        // Always check zero-cost local status first so pending/cooldown/authenticated states never trigger extra /login.
        const statusRes = await apiPost<MfaAuthResponse>(
          `accounts/${encodeURIComponent(accountId)}/auth`,
          { action: 'status' },
        );
        if (!active) return;
        applyResult(statusRes, autoStart);

        const loginRetryAt = statusRes.login_retry_at || 0;
        if (autoStart && statusRes.status === 'unverified' && loginRetryAt <= nowRef.current) {
          const started = await startAuthOnce(accountId);
          if (!active) return;
          applyResult(started, true);
        }
      } catch (err) {
        if (!active) return;
        applyFailure(err, t('mfa.loadStatusFailed'), 'login');
      } finally {
        if (active) setLoading(false);
      }
    };

    void init();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountId, autoStart]);

  const loginRetryAt = Math.max(authState?.login_retry_at || 0, cooldowns.login);
  const emailRetryAt = Math.max(authState?.email_retry_at || 0, cooldowns.email);
  const verifyRetryAt = Math.max(authState?.verify_retry_at || 0, cooldowns.verify);

  const loginCooldown = Math.max(0, Math.ceil(loginRetryAt - now));
  const emailCooldown = Math.max(0, Math.ceil(emailRetryAt - now));
  const verifyCooldown = Math.max(0, Math.ceil(verifyRetryAt - now));

  const activeRateLimitRemaining = rateLimitInfo
    ? Math.max(0, Math.ceil(rateLimitInfo.retryAt - now))
    : 0;

  const isChallengeExpiredLocally = Boolean(
    authState?.status === 'mfa_required' && authState.expires_at && now >= authState.expires_at,
  );

  const handleStart = async () => {
    if (inFlightRef.current || busyAction !== null || loginCooldown > 0) return;
    inFlightRef.current = true;
    setBusyAction('start');
    setError('');
    setHint('');
    setExpiredPrompt(false);
    try {
      const res = await apiPost<MfaAuthResponse>(
        `accounts/${encodeURIComponent(accountId)}/auth`,
        { action: 'start' },
      );
      applyResult(res, true);
    } catch (err) {
      applyFailure(err, t('mfa.startFailed'), 'login');
    } finally {
      inFlightRef.current = false;
      setBusyAction(null);
    }
  };

  const handleSendEmail = async () => {
    if (inFlightRef.current || busyAction !== null || emailCooldown > 0 || !authState?.challenge_id) return;
    inFlightRef.current = true;
    setBusyAction('email');
    setError('');
    try {
      const res = await apiPost<MfaAuthResponse>(
        `accounts/${encodeURIComponent(accountId)}/auth`,
        {
          action: 'email',
          challenge_id: authState.challenge_id,
          method: 'emailOtp',
        },
      );
      setAuthState((prev) =>
        prev
          ? {
              ...prev,
              email_retry_at: res.email_retry_at ?? prev.email_retry_at,
              verify_retry_at: res.verify_retry_at ?? prev.verify_retry_at,
            }
          : prev,
      );
      if (res.email_retry_at) {
        setCooldowns((prev) => ({ ...prev, email: Math.max(prev.email, res.email_retry_at!) }));
      }
      setHint(res.message || t('mfa.emailSent'));
    } catch (err) {
      applyFailure(err, t('mfa.sendEmailFailed'), 'email');
    } finally {
      inFlightRef.current = false;
      setBusyAction(null);
    }
  };

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (inFlightRef.current || busyAction !== null || verifyCooldown > 0 || !authState?.challenge_id) return;
    if (isChallengeExpiredLocally) {
      setExpiredPrompt(true);
      setError(t('mfa.expiredRestart'));
      return;
    }
    const trimmed = code.trim();
    if (!/^\d+$/.test(trimmed)) {
      setError(t('mfa.digitsOnly'));
      return;
    }
    inFlightRef.current = true;
    setBusyAction('verify');
    setError('');
    try {
      const res = await apiPost<MfaAuthResponse>(
        `accounts/${encodeURIComponent(accountId)}/auth`,
        {
          action: 'verify',
          challenge_id: authState.challenge_id,
          method,
          code: trimmed,
        },
      );
      setCode('');
      setRateLimitInfo(null);
      applyResult(res, true);
    } catch (err) {
      applyFailure(err, t('mfa.verifyFailed'), 'verify');
    } finally {
      inFlightRef.current = false;
      setBusyAction(null);
    }
  };

  const handleCancel = async () => {
    if (inFlightRef.current || busyAction !== null) return;
    inFlightRef.current = true;
    setBusyAction('cancel');
    setError('');
    try {
      const res = await apiPost<MfaAuthResponse>(
        `accounts/${encodeURIComponent(accountId)}/auth`,
        { action: 'cancel', challenge_id: authState?.challenge_id || '' },
      );
      setCode('');
      setHint('');
      setExpiredPrompt(false);
      applyResult(res, false);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'mfa_expired') {
        setAuthState((prev) => ({
          status: 'unverified',
          login_retry_at: prev?.login_retry_at ?? 0,
          mfa_blocked: prev?.mfa_blocked,
          has_mfa: prev?.has_mfa,
          totp_configured: prev?.totp_configured,
        }));
        setCode('');
        setHint('');
        setExpiredPrompt(false);
        setError('');
      } else {
        applyFailure(err, t('mfa.cancelFailed'), 'login');
      }
    } finally {
      inFlightRef.current = false;
      setBusyAction(null);
    }
  };

  return (
    <section className="mfa-panel" aria-label={t('mfa.aria')}>
      <div className="mfa-panel-header">
        <div className="mfa-panel-title">
          <KeyRound size={15} aria-hidden="true" />
          <strong>{t('mfa.title')}</strong>
          {accountLabel && <span className="muted">· {accountLabel}</span>}
        </div>
        {onClose && (
          <button type="button" className="btn-link" onClick={onClose}>
            {t('mfa.collapse')}
          </button>
        )}
      </div>

      {loading ? (
        <p className="muted-inline">
          <Loader2 size={14} className="spin" aria-hidden="true" /> {t('mfa.loadingStatus')}
        </p>
      ) : authState?.status === 'authenticated' ? (
        <div className="mfa-success-box">
          <ShieldCheck size={16} aria-hidden="true" />
          <div>
            <strong>{t('mfa.authenticatedTitle')}</strong>
            <p className="field-hint">
              {t('mfa.authenticatedDesc', {
                expires: authState.expires_at
                  ? t('mfa.expiresSuffix', { time: formatTime(authState.expires_at, timeOpts) })
                  : '',
                totp: authState.totp_configured ? t('mfa.totpActiveSuffix') : '',
              })}
            </p>
          </div>
        </div>
      ) : authState?.status === 'mfa_required' && authState.methods?.length && !isChallengeExpiredLocally ? (
        <form className="mfa-form" onSubmit={handleVerify}>
          <p className="field-hint">
            {t('mfa.chooseMethodHint', {
              expires: authState.expires_at
                ? t('mfa.validUntil', { time: formatTime(authState.expires_at, timeOpts) })
                : '',
              blocked: authState.mfa_blocked ? t('mfa.blockedSuffix') : '',
            })}
          </p>

          <div className="mfa-row">
            <div className="field">
              <label htmlFor={methodInputId}>{t('mfa.methodLabel')}</label>
              <Select
                id={methodInputId}
                value={method}
                onChange={setMethod}
                disabled={busyAction !== null}
                options={authState.methods.map((m) => ({
                  value: m,
                  label: m === 'totp' ? t('mfa.methodTotp') : t('mfa.methodEmail'),
                }))}
              />
            </div>

            {method === 'emailOtp' && (
              <div className="field field--align-end">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busyAction !== null || emailCooldown > 0}
                  onClick={handleSendEmail}
                >
                  <Mail size={14} aria-hidden="true" />
                  {busyAction === 'email'
                    ? t('mfa.sendingEmail')
                    : emailCooldown > 0
                      ? t('mfa.resendAfter', { seconds: emailCooldown })
                      : t('mfa.sendEmail')}
                </button>
              </div>
            )}
          </div>

          {hint && (
            <p className="field-hint field-hint--good" role="status">
              {hint}
            </p>
          )}

          <div className="mfa-row">
            <div className="field field--grow">
              <label htmlFor={codeInputId}>{t('mfa.codeLabel')}</label>
              <input
                id={codeInputId}
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={12}
                placeholder={t('mfa.codePlaceholder')}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                disabled={busyAction !== null}
                required
              />
            </div>
            <div className="field field--align-end mfa-actions">
              <button
                type="submit"
                className="btn btn-primary"
                disabled={busyAction !== null || verifyCooldown > 0 || !code.trim()}
              >
                {busyAction === 'verify'
                  ? t('mfa.verifying')
                  : verifyCooldown > 0
                    ? t('mfa.verifyCooldown', { seconds: verifyCooldown })
                    : t('mfa.verifySubmit')}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busyAction !== null}
                onClick={handleCancel}
              >
                {t('common.cancel')}
              </button>
            </div>
          </div>
        </form>
      ) : (
        <div className="mfa-idle">
          <p className="field-hint">
            {isChallengeExpiredLocally || expiredPrompt
              ? t('mfa.expiredHint')
              : authState?.mfa_blocked
                ? t('mfa.blockedSuffix').trim()
                : t('mfa.unverifiedHint')}
          </p>
          <div className="mfa-actions">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busyAction !== null || loginCooldown > 0}
              onClick={handleStart}
            >
              {busyAction === 'start' ? (
                <>
                  <Loader2 size={14} className="spin" aria-hidden="true" />
                  <span>{t('mfa.startingMfa')}</span>
                </>
              ) : loginCooldown > 0 ? (
                <>
                  <Clock size={14} aria-hidden="true" />
                  <span>{t('add.cooldownBtn', { seconds: loginCooldown })}</span>
                </>
              ) : isChallengeExpiredLocally || expiredPrompt ? (
                <>
                  <RefreshCw size={14} aria-hidden="true" />
                  <span>{t('mfa.restartMfa')}</span>
                </>
              ) : (
                <span>{t('mfa.startMfa')}</span>
              )}
            </button>
            {isChallengeExpiredLocally && (
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busyAction !== null}
                onClick={handleCancel}
              >
                {t('common.cancel')}
              </button>
            )}
          </div>
        </div>
      )}

      {activeRateLimitRemaining > 0 && rateLimitInfo && (
        <p className="mfa-cooldown-note tabular-nums" role="status">
          <Clock size={13} aria-hidden="true" />
          <span>
            {rateLimitInfo.source === 'local_cooldown' ? t('add.localCooldown') : t('add.upstreamLimit')} (
            <code>{rateLimitInfo.endpoint}</code>)
            {t('add.waitRetry', { seconds: activeRateLimitRemaining })}
          </span>
        </p>
      )}

      {error && (
        <p className="inline-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
