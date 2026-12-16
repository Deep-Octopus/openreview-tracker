import React, { useEffect, useId, useState } from 'react';
import { apiPost } from '../lib/api';
import type { AccountInfo } from '../types';
import { Modal } from './Modal';
import { Select } from './Select';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';

export interface TransferTarget {
  id: string;
  title: string;
  accountId: string | null;
}

interface TransferAccountModalProps {
  target: TransferTarget | null;
  accounts: AccountInfo[];
  onClose: () => void;
  onDone?: () => void;
}

export function TransferAccountModal({ target, accounts, onClose, onDone }: TransferAccountModalProps) {
  const { refreshState, pushToast } = useApp();
  const { t } = useI18n();
  const [selected, setSelected] = useState<string>('public');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const selectId = useId();

  useEffect(() => {
    if (target) {
      setSelected(target.accountId || 'public');
      setError('');
    }
  }, [target]);

  const current = target?.accountId || 'public';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target || selected === current) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message: string }>(
        `monitors/${encodeURIComponent(target.id)}/account`,
        { account_id: selected },
      );
      await refreshState({ silent: true });
      pushToast(res.message, 'success');
      onClose();
      onDone?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('detail.switchAccountFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={!!target}
      title={t('modal.transferTitle')}
      subtitle={target?.title}
      onClose={onClose}
      size="sm"
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button
            type="submit"
            form="transfer-account-form"
            className="btn btn-primary"
            disabled={submitting || selected === current}
          >
            {submitting ? t('modal.transferChecking') : t('modal.transferConfirm')}
          </button>
        </>
      }
    >
      <form id="transfer-account-form" className="modal-form" onSubmit={handleSubmit}>
        <p className="field-hint">{t('modal.transferDesc')}</p>
        <div className="field">
          <label htmlFor={selectId}>{t('modal.transferTargetLabel')}</label>
          <Select
            id={selectId}
            value={selected}
            onChange={setSelected}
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
        {error && (
          <p className="inline-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}
