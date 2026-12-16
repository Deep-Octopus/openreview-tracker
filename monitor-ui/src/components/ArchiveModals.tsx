import React, { useEffect, useId, useState } from 'react';
import { apiPost } from '../lib/api';
import { outcomeOptionsForLocale } from '../lib/labels';
import type { AccountInfo, ArchiveOutcome } from '../types';
import { Modal } from './Modal';
import { Select } from './Select';
import { Switch } from './Switch';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';

export interface ArchiveTarget {
  id: string;
  title: string;
  suggestedOutcome?: ArchiveOutcome;
  currentOutcome?: ArchiveOutcome;
  currentNote?: string;
  accountId?: string | null;
  accountRemoved?: boolean;
}

interface ArchiveModalProps {
  target: ArchiveTarget | null;
  onClose: () => void;
  onDone?: () => void;
}

export function ArchiveModal({ target, onClose, onDone }: ArchiveModalProps) {
  const { refreshState, pushToast } = useApp();
  const { t, locale } = useI18n();
  const outcomeOptions = outcomeOptionsForLocale(locale);
  const [outcome, setOutcome] = useState<string>('');
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const noteId = useId();

  useEffect(() => {
    if (target) {
      setOutcome(target.suggestedOutcome ?? '');
      setNote('');
      setError('');
    }
  }, [target]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message: string }>(
        `monitors/${encodeURIComponent(target.id)}/archive`,
        {
          outcome: outcome || null,
          note: note.trim(),
        },
      );
      await refreshState({ silent: true });
      pushToast(res.message, 'success');
      onClose();
      onDone?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('common.operationFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={!!target}
      title={t('modal.archiveTitle')}
      subtitle={target?.title}
      onClose={onClose}
      size="sm"
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button type="submit" form="archive-paper-form" className="btn btn-primary" disabled={submitting}>
            {submitting ? t('modal.archiving') : t('modal.confirmArchive')}
          </button>
        </>
      }
    >
      <form id="archive-paper-form" className="modal-form" onSubmit={handleSubmit}>
        <p className="field-hint">{t('modal.archiveDesc')}</p>

        <div className="field">
          <span className="field-label">{t('modal.outcomeOptional')}</span>
          <div className="outcome-grid" role="radiogroup" aria-label={t('modal.outcomeLabel')}>
            {outcomeOptions.map((opt) => (
              <label key={opt.value} className={`outcome-option ${outcome === opt.value ? 'is-selected' : ''}`}>
                <input
                  type="radio"
                  name="archive_outcome"
                  value={opt.value}
                  checked={outcome === opt.value}
                  onChange={() => setOutcome(opt.value)}
                />
                <span>{opt.label}</span>
              </label>
            ))}
            <label className={`outcome-option ${outcome === '' ? 'is-selected' : ''}`}>
              <input
                type="radio"
                name="archive_outcome"
                value=""
                checked={outcome === ''}
                onChange={() => setOutcome('')}
              />
              <span>{t('modal.outcomeUnset')}</span>
            </label>
          </div>
        </div>

        <div className="field">
          <label htmlFor={noteId}>{t('modal.noteOptional')}</label>
          <textarea
            id={noteId}
            rows={3}
            maxLength={500}
            placeholder={t('modal.notePlaceholder')}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>

        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}

interface EditArchiveMetaModalProps {
  target: ArchiveTarget | null;
  onClose: () => void;
  onDone?: () => void;
}

export function EditArchiveMetaModal({ target, onClose, onDone }: EditArchiveMetaModalProps) {
  const { refreshState, pushToast } = useApp();
  const { t, locale } = useI18n();
  const outcomeOptions = outcomeOptionsForLocale(locale);
  const [outcome, setOutcome] = useState<string>('');
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const noteId = useId();

  useEffect(() => {
    if (target) {
      setOutcome(target.currentOutcome ?? '');
      setNote(target.currentNote ?? '');
      setError('');
    }
  }, [target]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message: string }>(
        `monitors/${encodeURIComponent(target.id)}/archive-meta`,
        {
          outcome: outcome || null,
          note: note.trim(),
        },
      );
      await refreshState({ silent: true });
      pushToast(res.message, 'success');
      onClose();
      onDone?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('common.operationFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={!!target}
      title={t('modal.editArchiveTitle')}
      subtitle={target?.title}
      onClose={onClose}
      size="sm"
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button type="submit" form="edit-archive-meta-form" className="btn btn-primary" disabled={submitting}>
            {submitting ? t('common.saving') : t('common.saveChanges')}
          </button>
        </>
      }
    >
      <form id="edit-archive-meta-form" className="modal-form" onSubmit={handleSubmit}>
        <div className="field">
          <span className="field-label">{t('modal.outcomeLabel')}</span>
          <div className="outcome-grid" role="radiogroup" aria-label={t('modal.outcomeLabel')}>
            {outcomeOptions.map((opt) => (
              <label key={opt.value} className={`outcome-option ${outcome === opt.value ? 'is-selected' : ''}`}>
                <input
                  type="radio"
                  name="edit_outcome"
                  value={opt.value}
                  checked={outcome === opt.value}
                  onChange={() => setOutcome(opt.value)}
                />
                <span>{opt.label}</span>
              </label>
            ))}
            <label className={`outcome-option ${outcome === '' ? 'is-selected' : ''}`}>
              <input
                type="radio"
                name="edit_outcome"
                value=""
                checked={outcome === ''}
                onChange={() => setOutcome('')}
              />
              <span>{t('modal.outcomeNoneShort')}</span>
            </label>
          </div>
        </div>

        <div className="field">
          <label htmlFor={noteId}>{t('modal.noteLabel')}</label>
          <textarea
            id={noteId}
            rows={3}
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>

        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}

interface UnarchiveModalProps {
  target: ArchiveTarget | null;
  accounts: AccountInfo[];
  onClose: () => void;
  onDone?: () => void;
}

export function UnarchiveModal({ target, accounts, onClose, onDone }: UnarchiveModalProps) {
  const { refreshState, pushToast } = useApp();
  const { t } = useI18n();
  const [silentResync, setSilentResync] = useState(true);
  const [accountId, setAccountId] = useState<string>('public');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const accountSelectId = useId();

  useEffect(() => {
    if (target) {
      setSilentResync(true);
      const validExisting = target.accountId && accounts.some((a) => a.id === target.accountId);
      setAccountId(validExisting ? target.accountId! : 'public');
      setError('');
    }
  }, [target, accounts]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message: string }>(
        `monitors/${encodeURIComponent(target.id)}/unarchive`,
        {
          account_id: accountId === 'public' ? null : accountId,
          silent_resync: silentResync,
        },
      );
      await refreshState({ silent: true });
      pushToast(res.message, 'success');
      onClose();
      onDone?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('add.unarchiveFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={!!target}
      title={t('modal.unarchiveTitle')}
      subtitle={target?.title}
      onClose={onClose}
      size="sm"
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button type="submit" form="unarchive-paper-form" className="btn btn-primary" disabled={submitting}>
            {submitting ? t('add.restoring') : t('modal.confirmUnarchive')}
          </button>
        </>
      }
    >
      <form id="unarchive-paper-form" className="modal-form" onSubmit={handleSubmit}>
        {target?.accountRemoved && (
          <p className="banner-inline banner-inline--warn">
            {t('modal.unarchiveAccountRemoved')}
          </p>
        )}

        <div className="field">
          <label htmlFor={accountSelectId}>{t('modal.unarchiveAccountLabel')}</label>
          <Select
            id={accountSelectId}
            value={accountId}
            onChange={setAccountId}
            disabled={submitting}
            options={[
              { value: 'public', label: t('common.publicAccess') },
              ...accounts.map((acc) => ({
                value: acc.id,
                label: `${acc.username}${acc.is_default ? ` (${t('common.defaultTag')})` : ''}`,
              })),
            ]}
          />
        </div>

        <div className="checkbox-card">
          <Switch
            checked={silentResync}
            onChange={setSilentResync}
            disabled={submitting}
            label={<strong>{t('modal.silentResyncTitle')}</strong>}
            description={t('modal.silentResyncDesc')}
          />
        </div>

        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}

interface RemovePaperModalProps {
  target: ArchiveTarget | null;
  defaultPurge?: boolean;
  onClose: () => void;
  onDone?: () => void;
}

export function RemovePaperModal({ target, defaultPurge = false, onClose, onDone }: RemovePaperModalProps) {
  const { refreshState, pushToast } = useApp();
  const { t } = useI18n();
  const [purgeSnapshot, setPurgeSnapshot] = useState(defaultPurge);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (target) {
      setPurgeSnapshot(defaultPurge);
      setError('');
    }
  }, [target, defaultPurge]);

  const handleConfirm = async () => {
    if (!target) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message: string }>(
        `monitors/${encodeURIComponent(target.id)}/remove`,
        { purge_snapshot: purgeSnapshot },
      );
      await refreshState({ silent: true });
      pushToast(res.message, 'success');
      onClose();
      onDone?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('common.operationFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={!!target}
      title={t('modal.removeTitle')}
      subtitle={target?.title}
      onClose={onClose}
      size="sm"
      footer={
        <>
          <button type="button" className="btn btn-ghost" autoFocus onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button type="button" className="btn btn-danger" onClick={handleConfirm} disabled={submitting}>
            {submitting ? t('modal.removing') : t('modal.confirmRemove')}
          </button>
        </>
      }
    >
      <div className="modal-form">
        <p className="field-hint">{t('modal.removeDesc')}</p>
        <label className="checkbox-card checkbox-card--danger">
          <input
            type="checkbox"
            checked={purgeSnapshot}
            onChange={(e) => setPurgeSnapshot(e.target.checked)}
            disabled={submitting}
          />
          <div>
            <strong>{t('modal.purgeTitle')}</strong>
            <p className="field-hint">{t('modal.purgeDesc')}</p>
          </div>
        </label>
        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
      </div>
    </Modal>
  );
}
