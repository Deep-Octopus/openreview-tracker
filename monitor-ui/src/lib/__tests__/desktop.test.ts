// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  checkForUpdates,
  formatPlatformLabel,
  getDesktopInfo,
  isTauriRuntime,
  readAutoCheckUpdatesPref,
  readCachedUpdateResult,
  setDesktopAutostart,
  writeAutoCheckUpdatesPref,
} from '../desktop';

describe('Desktop bridge & update helpers', () => {
  afterEach(() => {
    delete window.__TAURI__;
    delete window.__TAURI_INTERNALS__;
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it('detects Tauri runtime and invokes desktop info & autostart commands', async () => {
    expect(isTauriRuntime()).toBe(false);
    expect(await getDesktopInfo()).toBeNull();

    const invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === 'get_desktop_info') {
        return {
          version: '0.1.0',
          platform: 'macos',
          arch: 'aarch64',
          autostart_enabled: false,
          updater_configured: false,
          repo_slug: 'yudaleng/openreview-tracker',
        };
      }
      if (cmd === 'set_autostart') {
        return { enabled: Boolean(args?.enabled) };
      }
      if (cmd === 'check_for_updates') {
        return {
          status: 'update_available',
          current_version: '0.1.0',
          latest_version: '0.2.0',
          update_available: true,
          can_auto_install: false,
          repo_slug: 'yudaleng/openreview-tracker',
          release_url: 'https://github.com/yudaleng/openreview-tracker/releases/tag/v0.2.0',
          release_notes: 'Release notes',
          published_at: null,
          error: null,
        };
      }
      return null;
    });

    window.__TAURI__ = {
      core: {
        invoke: invoke as unknown as <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>,
      },
    };
    expect(isTauriRuntime()).toBe(true);

    const info = await getDesktopInfo();
    expect(info?.version).toBe('0.1.0');
    expect(info?.platform).toBe('macos');

    const enabled = await setDesktopAutostart(true);
    expect(enabled).toBe(true);
    expect(invoke).toHaveBeenCalledWith('set_autostart', { enabled: true });

    const update = await checkForUpdates();
    expect(update.update_available).toBe(true);
    expect(update.latest_version).toBe('0.2.0');
    expect(readCachedUpdateResult()?.latest_version).toBe('0.2.0');
    expect(readCachedUpdateResult('0.1.0')?.latest_version).toBe('0.2.0');
    // Stale cached result is discarded after upgrading to a newer version
    expect(readCachedUpdateResult('0.2.0')).toBeNull();
  });

  it('persists auto-check updates preference and formats OS labels', () => {
    expect(readAutoCheckUpdatesPref()).toBe(true);
    writeAutoCheckUpdatesPref(false);
    expect(readAutoCheckUpdatesPref()).toBe(false);
    writeAutoCheckUpdatesPref(true);
    expect(readAutoCheckUpdatesPref()).toBe(true);

    expect(formatPlatformLabel('macos')).toBe('macOS');
    expect(formatPlatformLabel('windows')).toBe('Windows');
    expect(formatPlatformLabel('linux')).toBe('Linux');
  });
});
