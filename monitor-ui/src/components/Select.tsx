import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';

export interface SelectOption {
  value: string;
  label: string;
  description?: string;
  icon?: React.ReactNode;
  disabled?: boolean;
}

export interface SelectProps {
  id?: string;
  name?: string;
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  placeholder?: string;
  disabled?: boolean;
  size?: 'default' | 'compact';
  className?: string;
  dropdownClassName?: string;
  'aria-label'?: string;
  'aria-labelledby'?: string;
}

interface MenuPosition {
  top?: number;
  bottom?: number;
  left: number;
  minWidth: number;
  maxWidth: number;
  maxHeight: number;
  placement: 'bottom' | 'top';
}

export function Select({
  id,
  name,
  value,
  onChange,
  options,
  placeholder,
  disabled = false,
  size = 'default',
  className = '',
  dropdownClassName = '',
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
}: SelectProps) {
  const autoId = useId();
  const triggerId = id || `orm-select-${autoId}`;
  const listboxId = `${triggerId}-listbox`;

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const [menuPos, setMenuPos] = useState<MenuPosition | null>(null);

  const selectedIndex = useMemo(
    () => options.findIndex((opt) => opt.value === value),
    [options, value],
  );
  const selectedOption = selectedIndex >= 0 ? options[selectedIndex] : null;

  const findNextEnabled = useCallback(
    (start: number, delta: 1 | -1): number => {
      if (options.length === 0) return -1;
      for (let step = 0; step < options.length; step++) {
        const idx = (start + delta * (step + 1) + options.length * 2) % options.length;
        if (!options[idx].disabled) return idx;
      }
      return -1;
    },
    [options],
  );

  const findEdgeEnabled = useCallback(
    (fromEnd: boolean): number => {
      if (fromEnd) {
        for (let i = options.length - 1; i >= 0; i--) {
          if (!options[i].disabled) return i;
        }
        return -1;
      }
      return options.findIndex((o) => !o.disabled);
    },
    [options],
  );

  const computePosition = useCallback(() => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const margin = 8;
    const gap = 6;
    const spaceBelow = Math.max(0, vh - rect.bottom - gap - margin);
    const spaceAbove = Math.max(0, rect.top - gap - margin);
    const desiredHeight = Math.min(288, Math.max(48, options.length * 40 + 12));

    const openUp = spaceBelow < Math.min(desiredHeight, 200) && spaceAbove > spaceBelow;
    const availableHeight = openUp ? spaceAbove : spaceBelow;
    const maxHeight = Math.max(Math.min(88, availableHeight), Math.min(288, availableHeight));
    const minWidth = Math.min(Math.max(rect.width, 160), vw - margin * 2);
    const maxWidth = Math.min(Math.max(rect.width, 360), vw - margin * 2);
    const left = Math.min(Math.max(margin, rect.left), Math.max(margin, vw - minWidth - margin));

    if (openUp) {
      setMenuPos({
        bottom: vh - rect.top + gap,
        left,
        minWidth,
        maxWidth,
        maxHeight,
        placement: 'top',
      });
    } else {
      setMenuPos({
        top: rect.bottom + gap,
        left,
        minWidth,
        maxWidth,
        maxHeight,
        placement: 'bottom',
      });
    }
  }, [options.length]);

  const openMenu = useCallback(
    (initialIdx?: number) => {
      if (disabled || options.length === 0) return;
      const idx =
        initialIdx !== undefined
          ? initialIdx
          : selectedIndex >= 0 && !options[selectedIndex]?.disabled
            ? selectedIndex
            : findEdgeEnabled(false);
      setActiveIndex(idx);
      computePosition();
      setOpen(true);
    },
    [disabled, options, selectedIndex, findEdgeEnabled, computePosition],
  );

  const closeMenu = useCallback((restoreFocus = false) => {
    setOpen(false);
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  const commitSelection = useCallback(
    (opt: SelectOption) => {
      if (opt.disabled) return;
      onChange(opt.value);
      closeMenu(true);
    },
    [onChange, closeMenu],
  );

  useLayoutEffect(() => {
    if (!open) return;
    computePosition();
    const menuEl = menuRef.current as (HTMLDivElement & {
      showPopover?: () => void;
      hidePopover?: () => void;
    }) | null;
    if (menuEl && typeof menuEl.showPopover === 'function') {
      try {
        menuEl.showPopover();
      } catch {
        // Ignore if already open or unsupported in test runtime
      }
    }
    return () => {
      if (menuEl && typeof menuEl.hidePopover === 'function') {
        try {
          menuEl.hidePopover();
        } catch {
          // Ignore if already closed
        }
      }
    };
  }, [open, computePosition]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (ev: Event) => {
      const target = ev.target as Node | null;
      if (!target) return;
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) {
        return;
      }
      closeMenu(false);
    };
    const onEscape = (ev: KeyboardEvent) => {
      if (ev.key !== 'Escape') return;
      ev.preventDefault();
      ev.stopPropagation();
      closeMenu(true);
    };
    const onScroll = (ev: Event) => {
      const target = ev.target as Node | null;
      if (target && menuRef.current?.contains(target)) {
        return;
      }
      computePosition();
    };
    const onResize = () => computePosition();
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('mousedown', onPointerDown, true);
    document.addEventListener('keydown', onEscape, true);
    window.addEventListener('resize', onResize);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('mousedown', onPointerDown, true);
      document.removeEventListener('keydown', onEscape, true);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open, closeMenu, computePosition]);

  useEffect(() => {
    if (!open || activeIndex < 0 || !menuRef.current) return;
    const activeEl = menuRef.current.querySelector<HTMLElement>(`[data-option-index="${activeIndex}"]`);
    if (activeEl && typeof activeEl.scrollIntoView === 'function') {
      activeEl.scrollIntoView({ block: 'nearest' });
    }
  }, [open, activeIndex]);

  const handleKeyDown = (ev: React.KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    switch (ev.key) {
      case 'ArrowDown': {
        ev.preventDefault();
        if (!open) {
          openMenu(selectedIndex >= 0 ? selectedIndex : findEdgeEnabled(false));
        } else {
          setActiveIndex((prev) => findNextEnabled(prev < 0 ? -1 : prev, 1));
        }
        break;
      }
      case 'ArrowUp': {
        ev.preventDefault();
        if (!open) {
          openMenu(selectedIndex >= 0 ? selectedIndex : findEdgeEnabled(true));
        } else {
          setActiveIndex((prev) => findNextEnabled(prev < 0 ? 0 : prev, -1));
        }
        break;
      }
      case 'Home': {
        if (open) {
          ev.preventDefault();
          setActiveIndex(findEdgeEnabled(false));
        }
        break;
      }
      case 'End': {
        if (open) {
          ev.preventDefault();
          setActiveIndex(findEdgeEnabled(true));
        }
        break;
      }
      case 'Enter':
      case ' ': {
        ev.preventDefault();
        if (!open) {
          openMenu();
        } else if (activeIndex >= 0 && options[activeIndex] && !options[activeIndex].disabled) {
          commitSelection(options[activeIndex]);
        } else {
          closeMenu(true);
        }
        break;
      }
      case 'Escape': {
        if (open) {
          ev.preventDefault();
          ev.stopPropagation();
          closeMenu(true);
        }
        break;
      }
      case 'Tab': {
        if (open) {
          closeMenu(false);
        }
        break;
      }
      default:
        break;
    }
  };

  const activeDescendant = open && activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined;

  const portalTarget =
    typeof document !== 'undefined'
      ? triggerRef.current?.closest('dialog') ?? document.body
      : null;

  return (
    <div className={`orm-select ${size === 'compact' ? 'orm-select--compact' : ''} ${className}`.trim()}>
      {name ? <input type="hidden" name={name} value={value} /> : null}
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listboxId}
        aria-activedescendant={activeDescendant}
        aria-label={ariaLabel}
        aria-labelledby={ariaLabelledBy}
        disabled={disabled}
        className={`orm-select-trigger ${open ? 'is-open' : ''}`}
        onClick={() => (open ? closeMenu(false) : openMenu())}
        onKeyDown={handleKeyDown}
      >
        <span className={`orm-select-value ${selectedOption ? '' : 'is-placeholder'}`}>
          {selectedOption?.icon ? (
            <span className="orm-select-value-icon" aria-hidden="true">
              {selectedOption.icon}
            </span>
          ) : null}
          <span className="orm-select-value-text">
            {selectedOption ? selectedOption.label : placeholder ?? ''}
          </span>
        </span>
        <ChevronDown size={size === 'compact' ? 14 : 16} className="orm-select-chevron" aria-hidden="true" />
      </button>

      {open && menuPos && portalTarget
        ? createPortal(
            <div
              ref={menuRef}
              id={listboxId}
              role="listbox"
              aria-labelledby={ariaLabelledBy || triggerId}
              {...({ popover: 'manual' } as Record<string, string>)}
              className={`orm-select-menu orm-select-menu--${menuPos.placement} ${dropdownClassName}`.trim()}
              style={{
                position: 'fixed',
                inset: 'auto',
                margin: 0,
                top: menuPos.top,
                bottom: menuPos.bottom,
                left: menuPos.left,
                minWidth: menuPos.minWidth,
                maxWidth: menuPos.maxWidth,
                maxHeight: menuPos.maxHeight,
              }}
              onPointerDown={(ev) => ev.stopPropagation()}
              onPointerUp={(ev) => ev.stopPropagation()}
              onMouseDown={(ev) => ev.stopPropagation()}
              onClick={(ev) => ev.stopPropagation()}
            >
              {options.map((opt, idx) => {
                const isSelected = opt.value === value;
                const isActive = idx === activeIndex;
                return (
                  <div
                    key={`${opt.value}-${idx}`}
                    id={`${listboxId}-opt-${idx}`}
                    role="option"
                    data-option-index={idx}
                    aria-selected={isSelected}
                    aria-disabled={opt.disabled || undefined}
                    className={`orm-select-option ${isSelected ? 'is-selected' : ''} ${
                      isActive ? 'is-active' : ''
                    } ${opt.disabled ? 'is-disabled' : ''}`}
                    onMouseEnter={() => {
                      if (!opt.disabled) setActiveIndex(idx);
                    }}
                    onMouseDown={(ev) => {
                      if (ev.button === 0) {
                        ev.preventDefault();
                      }
                    }}
                    onClick={(ev) => {
                      ev.stopPropagation();
                      commitSelection(opt);
                    }}
                  >
                    {opt.icon ? (
                      <span className="orm-select-option-icon" aria-hidden="true">
                        {opt.icon}
                      </span>
                    ) : null}
                    <span className="orm-select-option-body">
                      <span className="orm-select-option-label">{opt.label}</span>
                      {opt.description ? (
                        <span className="orm-select-option-desc">{opt.description}</span>
                      ) : null}
                    </span>
                    {isSelected ? (
                      <Check size={15} className="orm-select-check" aria-hidden="true" />
                    ) : null}
                  </div>
                );
              })}
            </div>,
            portalTarget,
          )
        : null}
    </div>
  );
}
