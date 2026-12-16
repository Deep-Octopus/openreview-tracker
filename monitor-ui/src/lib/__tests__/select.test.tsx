// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Modal } from '../../components/Modal';
import { Select } from '../../components/Select';
import { I18nProvider } from '../../i18n';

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
    vi.restoreAllMocks();
  });

  it('opens a portal listbox, displays selected option, and commits selection on left click', () => {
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

    // Right-click mousedown must not commit selection
    act(() => {
      options[1].dispatchEvent(new MouseEvent('mousedown', { button: 2, bubbles: true, cancelable: true }));
    });
    expect(onChange).not.toHaveBeenCalled();

    // Standard left click commits selection and closes listbox
    act(() => {
      options[1].dispatchEvent(new MouseEvent('mousedown', { button: 0, bubbles: true, cancelable: true }));
      options[1].click();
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

  it('portals listbox inside enclosing modal <dialog> so options remain interactive and never inert', () => {
    const onModalClose = vi.fn();

    function ModalSelectHarness() {
      const [channelType, setChannelType] = useState('feishu');
      return (
        <I18nProvider>
          <Modal open title="Add Notification Channel" onClose={onModalClose}>
            <Select
              id="modal-channel-select"
              value={channelType}
              onChange={setChannelType}
              options={[
                { value: 'feishu', label: '飞书 / Lark 机器人' },
                { value: 'email', label: 'Email (SMTP)' },
                { value: 'telegram', label: 'Telegram Bot' },
                { value: 'bark', label: 'Bark (iOS 推送)' },
              ]}
            />
            {channelType === 'email' && <input id="smtp-host-input" placeholder="smtp.gmail.com" />}
          </Modal>
        </I18nProvider>
      );
    }

    act(() => {
      root.render(<ModalSelectHarness />);
    });

    const dialog = document.querySelector('dialog.ui-dialog') as HTMLDialogElement;
    expect(dialog).toBeTruthy();

    const trigger = document.getElementById('modal-channel-select') as HTMLButtonElement;
    act(() => {
      trigger.click();
    });

    const listbox = dialog.querySelector('[role="listbox"]');
    expect(listbox).toBeTruthy();
    // Regression guard: listbox MUST be portaled inside <dialog>, never as an inert sibling on document.body
    expect(listbox!.parentElement).toBe(dialog);

    // Pressing Escape closes the Select dropdown without closing the Modal
    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    });
    expect(dialog.querySelector('[role="listbox"]')).toBeNull();
    expect(onModalClose).not.toHaveBeenCalled();

    // Re-open and click Email (SMTP) -> updates form inside Modal without closing Modal
    act(() => {
      trigger.click();
    });
    const emailOpt = Array.from(dialog.querySelectorAll<HTMLElement>('[role="option"]')).find((el) =>
      el.textContent?.includes('Email (SMTP)'),
    );
    expect(emailOpt).toBeTruthy();
    act(() => {
      emailOpt!.click();
    });

    expect(trigger.textContent).toContain('Email (SMTP)');
    expect(document.getElementById('smtp-host-input')).toBeTruthy();
    expect(onModalClose).not.toHaveBeenCalled();
  });

  it('flips dropdown upward when trigger is near the bottom of the viewport', () => {
    const origInnerHeight = window.innerHeight;
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 600 });

    act(() => {
      root.render(
        <Select
          id="edge-select"
          value="a"
          onChange={() => {}}
          options={[
            { value: 'a', label: 'Option A' },
            { value: 'b', label: 'Option B' },
            { value: 'c', label: 'Option C' },
            { value: 'd', label: 'Option D' },
            { value: 'e', label: 'Option E' },
          ]}
        />,
      );
    });

    const trigger = document.getElementById('edge-select') as HTMLButtonElement;
    vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue({
      top: 540,
      bottom: 580,
      left: 40,
      right: 260,
      width: 220,
      height: 40,
      x: 40,
      y: 540,
      toJSON: () => ({}),
    });

    act(() => {
      trigger.click();
    });

    const listbox = document.body.querySelector('[role="listbox"]') as HTMLElement;
    expect(listbox).toBeTruthy();
    expect(listbox.className).toContain('orm-select-menu--top');

    Object.defineProperty(window, 'innerHeight', { configurable: true, value: origInnerHeight });
  });
});
