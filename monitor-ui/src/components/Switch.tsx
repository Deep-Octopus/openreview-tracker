import React, { useId } from 'react';

export interface SwitchProps {
  id?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label?: React.ReactNode;
  description?: React.ReactNode;
  className?: string;
  'aria-label'?: string;
}

export function Switch({
  id,
  checked,
  onChange,
  disabled = false,
  label,
  description,
  className = '',
  'aria-label': ariaLabel,
}: SwitchProps) {
  const autoId = useId();
  const inputId = id || `orm-switch-${autoId}`;

  return (
    <label
      htmlFor={inputId}
      className={`orm-switch-row ${disabled ? 'is-disabled' : ''} ${className}`.trim()}
    >
      <span className="orm-switch-control">
        <input
          id={inputId}
          type="checkbox"
          role="switch"
          className="orm-switch-input"
          checked={checked}
          disabled={disabled}
          aria-label={ariaLabel}
          onChange={(e) => onChange(e.target.checked)}
        />
        <span className="orm-switch-track" aria-hidden="true">
          <span className="orm-switch-thumb" />
        </span>
      </span>
      {label || description ? (
        <span className="orm-switch-copy">
          {label ? <span className="orm-switch-label">{label}</span> : null}
          {description ? <span className="orm-switch-desc">{description}</span> : null}
        </span>
      ) : null}
    </label>
  );
}
