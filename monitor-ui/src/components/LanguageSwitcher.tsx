import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Globe } from 'lucide-react';
import { LOCALE_OPTIONS, useI18n, type Locale } from '../i18n';

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useI18n();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const currentOption = LOCALE_OPTIONS.find((item) => item.code === locale) ?? LOCALE_OPTIONS[2];

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const handleSelect = (next: Locale) => {
    setOpen(false);
    if (next !== locale) {
      setLocale(next);
    }
  };

  return (
    <div className="lang-switcher" ref={wrapRef}>
      <button
        type="button"
        className={`lang-toggle-btn ${open ? 'is-open' : ''}`}
        aria-label={t('nav.langSwitchAria')}
        aria-haspopup="menu"
        aria-expanded={open}
        title={currentOption.label}
        onClick={() => setOpen((v) => !v)}
      >
        <Globe size={14} aria-hidden="true" />
        <span className="lang-toggle-code">{currentOption.shortLabel}</span>
        <ChevronDown size={12} className="lang-toggle-caret" aria-hidden="true" />
      </button>

      {open && (
        <div className="lang-menu" role="menu" aria-label={t('nav.langSwitchAria')}>
          {LOCALE_OPTIONS.map((opt) => {
            const active = opt.code === locale;
            return (
              <button
                key={opt.code}
                type="button"
                role="menuitemradio"
                aria-checked={active}
                data-locale={opt.code}
                className={`lang-menu-item ${active ? 'is-active' : ''}`}
                onClick={() => handleSelect(opt.code)}
              >
                <span className="lang-menu-label">{opt.label}</span>
                <span className="lang-menu-right">
                  <span className="lang-menu-tag">{opt.code}</span>
                  {active && <Check size={13} className="lang-menu-check" aria-hidden="true" />}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
