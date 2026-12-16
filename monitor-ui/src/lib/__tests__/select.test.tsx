// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Select } from '../../components/Select';

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('Custom Select component', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => {
      root.unmount();
    });
    container.remove();
  });

  it('opens a portal listbox, displays selected option, and commits selection on click', () => {
    const onChange = vi.fn();
    act(() => {
      root.render(
        <Select
          id="channel-select"
          value="feishu"
          onChange={onChange}
          options={[
            { value: 'feishu', label: 'Feishu Bot' },
            { value: 'slack', label: 'Slack Webhook', description: 'Incoming webhook' },
            { value: 'email', label: 'Email (SMTP)', disabled: true },
          ]}
        />,
      );
    });

    const trigger = document.getElementById('channel-select') as HTMLButtonElement;
    expect(trigger).toBeTruthy();
    expect(trigger.getAttribute('role')).toBe('combobox');
    expect(trigger.getAttribute('aria-haspopup')).toBe('listbox');
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    expect(trigger.textContent).toContain('Feishu Bot');

    act(() => {
      trigger.click();
    });

    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    const listbox = document.body.querySelector('[role="listbox"]');
    expect(listbox).toBeTruthy();
    const options = Array.from(listbox!.querySelectorAll<HTMLElement>('[role="option"]'));
    expect(options).toHaveLength(3);
    expect(options[0].getAttribute('aria-selected')).toBe('true');
    expect(options[2].getAttribute('aria-disabled')).toBe('true');

    // Click second option (mousedown commits in Select)
    act(() => {
      options[1].dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
    });
    expect(onChange).toHaveBeenCalledWith('slack');
    expect(document.body.querySelector('[role="listbox"]')).toBeNull();
  });

  it('supports keyboard ArrowDown, ArrowUp, Enter, and Escape while skipping disabled items', () => {
    const onChange = vi.fn();
    act(() => {
      root.render(
        <Select
          id="kb-select"
          value="a"
          onChange={onChange}
          options={[
            { value: 'a', label: 'Alpha' },
            { value: 'b', label: 'Beta (disabled)', disabled: true },
            { value: 'c', label: 'Gamma' },
          ]}
        />,
      );
    });

    const trigger = document.getElementById('kb-select') as HTMLButtonElement;

    // ArrowDown opens menu
    act(() => {
      trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    expect(trigger.getAttribute('aria-expanded')).toBe('true');

    // ArrowDown moves past disabled 'b' directly to 'c'
    act(() => {
      trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    act(() => {
      trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    });
    expect(onChange).toHaveBeenCalledWith('c');
    expect(trigger.getAttribute('aria-expanded')).toBe('false');

    // Open again and Escape closes without calling onChange
    onChange.mockClear();
    act(() => {
      trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
    });
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    act(() => {
      trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    expect(onChange).not.toHaveBeenCalled();
  });
});
