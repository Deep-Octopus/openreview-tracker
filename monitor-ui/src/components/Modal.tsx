import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { useI18n } from '../i18n';

interface ModalProps {
  open: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  variant?: 'modal' | 'drawer';
  size?: 'sm' | 'md' | 'lg';
  dismissible?: boolean;
  children: React.ReactNode;
  footer?: React.ReactNode;
}

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function Modal({
  open,
  title,
  subtitle,
  onClose,
  variant = 'modal',
  size = 'md',
  dismissible = true,
  children,
  footer,
}: ModalProps) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const [rendered, setRendered] = useState(open);

  if (open && !rendered) {
    setRendered(true);
  }

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      dialog.removeAttribute('data-closing');
      if (!dialog.open) {
        if (typeof dialog.showModal === 'function') {
          dialog.showModal();
        } else {
          dialog.setAttribute('open', '');
        }
      }
      return;
    }

    if (!rendered) return;

    if (!dialog.open || prefersReducedMotion() || typeof dialog.getAnimations !== 'function') {
      dialog.removeAttribute('data-closing');
      if (dialog.open) {
        dialog.returnValue = '';
        if (typeof dialog.close === 'function') {
          dialog.close();
        } else {
          dialog.removeAttribute('open');
        }
      }
      setRendered(false);
      return;
    }

    let cancelled = false;
    dialog.setAttribute('data-closing', '');
    // Flush style so CSS exit transitions register with getAnimations().
    void dialog.offsetWidth;
    const animations = dialog.getAnimations({ subtree: false });

    const finishClose = () => {
      if (cancelled) return;
      dialog.removeAttribute('data-closing');
      if (dialog.open) {
        dialog.returnValue = '';
        if (typeof dialog.close === 'function') {
          dialog.close();
        } else {
          dialog.removeAttribute('open');
        }
      }
      setRendered(false);
    };

    if (animations.length === 0) {
      finishClose();
      return;
    }

    const timer = window.setTimeout(finishClose, 260);
    void Promise.allSettled(animations.map((a) => a.finished)).then(() => {
      window.clearTimeout(timer);
      finishClose();
    });

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, rendered]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !rendered) return;

    const handleClose = () => {
      dialog.returnValue = '';
      if (open) onClose();
    };

    const handleCancel = (event: Event) => {
      if (!dismissible || dialog.querySelector('.orm-select-menu')) {
        event.preventDefault();
        return;
      }
      event.preventDefault();
      onClose();
    };

    dialog.addEventListener('close', handleClose);
    dialog.addEventListener('cancel', handleCancel);

    // Fallback for browsers without native <dialog closedby="any"> support (e.g. Safari / WKWebView)
    let cleanupLightDismiss: (() => void) | undefined;
    if (dismissible && !('closedBy' in HTMLDialogElement.prototype)) {
      let pressedOutside = false;
      const outside = (e: PointerEvent) => {
        const target = e.target;
        if (target instanceof Element && target.closest('[popover], .orm-select-menu')) {
          return false;
        }
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      const onDown = (e: PointerEvent) => {
        pressedOutside = outside(e);
      };
      const onUp = (e: PointerEvent) => {
        if (pressedOutside && outside(e) && dialog.open && !dialog.hasAttribute('data-closing')) {
          onClose();
        }
        pressedOutside = false;
      };
      dialog.addEventListener('pointerdown', onDown);
      dialog.addEventListener('pointerup', onUp);
      cleanupLightDismiss = () => {
        dialog.removeEventListener('pointerdown', onDown);
        dialog.removeEventListener('pointerup', onUp);
      };
    }

    return () => {
      dialog.removeEventListener('close', handleClose);
      dialog.removeEventListener('cancel', handleCancel);
      cleanupLightDismiss?.();
    };
  }, [open, rendered, onClose, dismissible]);

  if (!rendered) return null;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className={`ui-dialog ui-dialog--${variant} ui-dialog--${size}`}
      {...({ closedby: dismissible ? 'any' : 'none' } as Record<string, string>)}
    >
      <div className="ui-dialog-shell">
        <header className="ui-dialog-header">
          <div className="ui-dialog-titles">
            <h1 id={titleId} className="ui-dialog-title">
              {title}
            </h1>
            {subtitle && <p className="ui-dialog-subtitle">{subtitle}</p>}
          </div>
          {dismissible && (
            <button
              type="button"
              className="icon-btn"
              onClick={onClose}
              aria-label={t('common.close')}
            >
              <X size={18} aria-hidden="true" />
            </button>
          )}
        </header>
        <div className="ui-dialog-body">{children}</div>
        {footer && <footer className="ui-dialog-footer">{footer}</footer>}
      </div>
    </dialog>
  );
}
