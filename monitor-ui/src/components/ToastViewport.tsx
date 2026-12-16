import { CheckCircle2, AlertCircle, Info, X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useI18n } from '../i18n';

export function ToastViewport() {
  const { toasts, dismissToast } = useApp();
  const { t } = useI18n();
  if (!toasts.length) return null;

  return (
    <div className="toast-viewport" aria-live="polite" aria-atomic="false">
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={`toast-item toast-item--${toast.tone} ${toast.leaving ? 'is-leaving' : ''}`.trim()}
          role="status"
        >
          <span className="toast-icon" aria-hidden="true">
            {toast.tone === 'error' ? (
              <AlertCircle size={16} />
            ) : toast.tone === 'success' ? (
              <CheckCircle2 size={16} />
            ) : (
              <Info size={16} />
            )}
          </span>
          <span className="toast-message">{toast.message}</span>
          <button
            type="button"
            className="toast-close"
            onClick={() => dismissToast(toast.id)}
            aria-label={t('common.close')}
          >
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}
