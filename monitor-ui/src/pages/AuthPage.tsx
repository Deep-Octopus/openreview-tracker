import React, { useId, useState } from 'react';
import { Lock, ArrowRight, Languages } from 'lucide-react';
import { apiPost } from '../lib/api';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';

export function AuthPage() {
  const { session, refreshSession, pushToast } = useApp();
  const { t, isZh, toggleLocale } = useI18n();
  const initialized = Boolean(session?.initialized);
  const desktopMode = Boolean(session?.desktop_mode);
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const passwordId = useId();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!password) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message?: string }>(initialized ? 'login' : 'setup', { password });
      setPassword('');
      await refreshSession();
      if (res.message) pushToast(res.message, 'success');
    } catch (err) {
      setError(err instanceof Error ? err.message : t('auth.failed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-layout">
      <main className="auth-card">
        <div className="auth-top-row">
          <div className="auth-brand">
            <img src="/assets/monitor.svg" alt="" width={36} height={36} className="brand-mark" />
            <div>
              <span className="auth-eyebrow">OpenReview Tracker</span>
              <h1 className="auth-title">{initialized ? t('auth.loginTitle') : t('auth.setupTitle')}</h1>
            </div>
          </div>
          <button
            type="button"
            className="lang-toggle-btn"
            aria-label={t('nav.langSwitchAria')}
            onClick={toggleLocale}
          >
            <Languages size={14} aria-hidden="true" />
            <span>{isZh ? 'EN' : '中文'}</span>
          </button>
        </div>

        <p className="auth-copy">
          {desktopMode
            ? t('auth.desktopModeCopy')
            : initialized
              ? t('auth.loginCopy')
              : t('auth.setupCopy')}
        </p>

        {desktopMode ? (
          <div className="auth-form">
            <button
              type="button"
              className="btn btn-primary btn-block"
              onClick={() => void refreshSession()}
            >
              <span>{t('auth.retryConnection')}</span>
              <ArrowRight size={15} aria-hidden="true" />
            </button>
          </div>
        ) : (
        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor={passwordId}>{t('auth.passwordLabel')}</label>
            <div className="input-with-icon">
              <Lock size={15} className="input-icon" aria-hidden="true" />
              <input
                id={passwordId}
                type="password"
                minLength={8}
                maxLength={200}
                autoComplete={initialized ? 'current-password' : 'new-password'}
                placeholder={initialized ? t('auth.loginPlaceholder') : t('auth.setupPlaceholder')}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                autoFocus
              />
            </div>
          </div>

          {error && (
            <p className="inline-error" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
            <span>
              {submitting
                ? t('auth.verifying')
                : initialized
                  ? t('auth.enterWorkspace')
                  : t('auth.createAndEnter')}
            </span>
            <ArrowRight size={15} aria-hidden="true" />
          </button>
        </form>
        )}
      </main>
    </div>
  );
}
