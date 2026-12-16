import React, { useEffect, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import { apiPost } from '../lib/api';
import type { AvailableScoreField, VenueScorePref } from '../types';
import { Modal } from './Modal';
import { Select } from './Select';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';

interface ScorePrefsModalProps {
  open: boolean;
  venueId: string;
  venueTitle: string;
  fields: AvailableScoreField[];
  currentPrefs: VenueScorePref;
  onClose: () => void;
  onSaved: () => void;
}

export function ScorePrefsModal({
  open,
  venueId,
  venueTitle,
  fields,
  currentPrefs,
  onClose,
  onSaved,
}: ScorePrefsModalProps) {
  const { refreshState, pushToast } = useApp();
  const { t } = useI18n();
  const [primaryField, setPrimaryField] = useState<string>('');
  const [hiddenFields, setHiddenFields] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (open) {
      setPrimaryField(currentPrefs.primary_field ?? '');
      setHiddenFields(currentPrefs.hidden_fields ?? []);
      setError('');
    }
  }, [open, currentPrefs]);

  const toggleHidden = (field: string) => {
    setHiddenFields((prev) =>
      prev.includes(field) ? prev.filter((item) => item !== field) : [...prev, field],
    );
  };

  const persist = async (nextPrimary: string | null, nextHidden: string[]) => {
    setSubmitting(true);
    setError('');
    try {
      const res = await apiPost<{ message: string }>('venues/score-prefs', {
        venue_id: venueId,
        primary_field: nextPrimary,
        hidden_fields: nextHidden,
      });
      await refreshState({ silent: true });
      pushToast(res.message, 'success');
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t('common.operationFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedPrimary = primaryField.trim() || null;
    const cleanedHidden = hiddenFields.filter((f) => f !== cleanedPrimary);
    void persist(cleanedPrimary, cleanedHidden);
  };

  const handleReset = () => {
    void persist(null, []);
  };

  return (
    <Modal
      open={open}
      title={t('modal.scorePrefsTitle')}
      subtitle={t('modal.scorePrefsSub', { venue: venueTitle || venueId })}
      onClose={onClose}
      size="md"
      footer={
        <div className="modal-footer-split">
          <button
            type="button"
            className="btn btn-ghost"
            onClick={handleReset}
            disabled={submitting}
          >
            <RotateCcw size={14} aria-hidden="true" />
            {t('modal.scorePrefsReset')}
          </button>
          <div className="modal-footer-right">
            <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
              {t('common.cancel')}
            </button>
            <button type="submit" form="score-prefs-form" className="btn btn-primary" disabled={submitting}>
              {submitting ? t('common.saving') : t('common.save')}
            </button>
          </div>
        </div>
      }
    >
      <form id="score-prefs-form" className="modal-form" onSubmit={handleSubmit}>
        <p className="field-hint">{t('modal.scorePrefsDesc')}</p>

        <div className="field">
          <label htmlFor="score-pref-primary">{t('modal.primaryFieldLabel')}</label>
          <Select
            id="score-pref-primary"
            value={primaryField}
            onChange={(val) => {
              setPrimaryField(val);
              if (val) setHiddenFields((prev) => prev.filter((f) => f !== val));
            }}
            disabled={submitting}
            options={[
              { value: '', label: t('modal.primaryFieldAuto') },
              ...fields
                .filter((f) => f.role !== 'confidence')
                .map((f) => ({
                  value: f.field,
                  label: `${f.label} (${f.field})${f.scale_max ? t('modal.maxScaleSuffix', { max: f.scale_max }) : ''}`,
                })),
            ]}
          />
        </div>

        <div className="field">
          <span className="field-label">{t('modal.hiddenFieldsLabel')}</span>
          {fields.length === 0 ? (
            <p className="field-hint">{t('modal.noScoreFields')}</p>
          ) : (
            <div className="score-pref-list">
              {fields.map((f) => {
                const isPrimarySelected = primaryField === f.field;
                const isHidden = hiddenFields.includes(f.field) && !isPrimarySelected;
                return (
                  <label
                    key={f.field}
                    className={`score-pref-row ${isPrimarySelected ? 'is-disabled' : ''}`}
                  >
                    <input
                      type="checkbox"
                      checked={isHidden}
                      disabled={isPrimarySelected || submitting}
                      onChange={() => toggleHidden(f.field)}
                    />
                    <div className="score-pref-info">
                      <div className="score-pref-head">
                        <strong>{f.label}</strong>
                        <code className="code-chip">{f.field}</code>
                        {f.role === 'primary' && <span className="pill pill--good">{t('modal.currentPrimary')}</span>}
                        {f.role === 'confidence' && <span className="pill">{t('detail.colConfidence')}</span>}
                      </div>
                      <span className="field-hint">
                        {t('modal.detectedCount', { count: f.numeric_count })}
                        {f.scale_min != null && f.scale_max != null
                          ? ` · ${f.scale_min}–${f.scale_max}`
                          : ''}
                        {f.source ? ` · ${f.source}` : ''}
                      </span>
                    </div>
                  </label>
                );
              })}
            </div>
          )}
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
