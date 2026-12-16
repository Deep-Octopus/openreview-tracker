import { apiGet } from './api';
import type { DesktopInfo, UpdateCheckResult } from '../types';

const AUTO_CHECK_UPDATES_KEY = 'orm.auto_check_updates';
const CACHED_UPDATE_KEY = 'orm.cached_update_check';

interface TauriGlobal {
  core?: {
    invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
  };
}

interface TauriInternals {
  invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
}

declare global {
  interface Window {
    __TAURI__?: TauriGlobal;
    __TAURI_INTERNALS__?: TauriInternals;
  }
}

function getTauriInvoke(): (<T>(cmd: string, args?: Record<string, unknown>) => Promise<T>) | null {
  if (typeof window === 'undefined') return null;
  if (typeof window.__TAURI__?.core?.invoke === 'function') {
    return window.__TAURI__.core.invoke;
  }
  if (typeof window.__TAURI_INTERNALS__?.invoke === 'function') {
    return window.__TAURI_INTERNALS__.invoke;
  }
  return null;
}

export function isTauriRuntime(): boolean {
  return getTauriInvoke() !== null;
}

export async function invokeDesktop<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const fn = getTauriInvoke();
  if (!fn) {
    throw new Error(`Tauri runtime unavailable for command: ${cmd}`);
  }
  return fn<T>(cmd, args);
}

export async function openMainWindow(route?: string): Promise<void> {
  if (isTauriRuntime()) {
    await invokeDesktop<void>('open_main_window', { route: route ?? null });
    return;
  }
  if (typeof window !== 'undefined' && route) {
    window.location.assign(route);
  }
}

export async function hideTrayPopover(): Promise<void> {
  if (isTauriRuntime()) {
    await invokeDesktop<void>('hide_tray_popover');
  }
}

export async function quitDesktopApp(): Promise<void> {
  if (isTauriRuntime()) {
    await invokeDesktop<void>('quit_app');
  }
}

export async function getDesktopInfo(): Promise<DesktopInfo | null> {
  if (!isTauriRuntime()) return null;
  try {
    return await invokeDesktop<DesktopInfo>('get_desktop_info');
  } catch {
    return null;
  }
}

export async function setDesktopAutostart(enabled: boolean): Promise<boolean> {
  const res = await invokeDesktop<{ enabled: boolean }>('set_autostart', { enabled });
  return Boolean(res?.enabled);
}

export async function setDesktopLanguage(lang: string): Promise<void> {
  if (!isTauriRuntime()) return;
  try {
    await invokeDesktop<void>('set_app_language', { lang });
  } catch {
    // Ignore when older desktop host lacks set_app_language
  }
}

export async function openExternalUrl(url: string): Promise<void> {
  if (isTauriRuntime()) {
    await invokeDesktop<void>('open_external_url', { url });
    return;
  }
  if (typeof window !== 'undefined') {
    window.open(url, '_blank', 'noopener,noreferrer');
  }
}

export function readAutoCheckUpdatesPref(): boolean {
  try {
    const raw = window.localStorage.getItem(AUTO_CHECK_UPDATES_KEY);
    // Default ON so users are informed of new releases unless they opt out.
    return raw === null ? true : raw === '1';
  } catch {
    return true;
  }
}

export function writeAutoCheckUpdatesPref(enabled: boolean): void {
  try {
    window.localStorage.setItem(AUTO_CHECK_UPDATES_KEY, enabled ? '1' : '0');
  } catch {
    // Ignore storage errors
  }
}

function normalizeSemver(v: string | null | undefined): string {
  return (v ?? '').trim().replace(/^v/i, '');
}

export function readCachedUpdateResult(currentVersion?: string | null): UpdateCheckResult | null {
  try {
    const raw = window.localStorage.getItem(CACHED_UPDATE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as UpdateCheckResult;
    if (!parsed || typeof parsed.current_version !== 'string') {
      return null;
    }
    const cleanCurrent = normalizeSemver(currentVersion);
    if (cleanCurrent) {
      if (normalizeSemver(parsed.current_version) !== cleanCurrent) {
        return null;
      }
      if (parsed.update_available && normalizeSemver(parsed.latest_version) === cleanCurrent) {
        return null;
      }
    }
    return parsed;
  } catch {
    return null;
  }
}

export function writeCachedUpdateResult(result: UpdateCheckResult): void {
  try {
    window.localStorage.setItem(CACHED_UPDATE_KEY, JSON.stringify(result));
  } catch {
    // Ignore storage errors
  }
}

export async function checkForUpdates(): Promise<UpdateCheckResult> {
  let result: UpdateCheckResult;
  if (isTauriRuntime()) {
    result = await invokeDesktop<UpdateCheckResult>('check_for_updates');
  } else {
    result = await apiGet<UpdateCheckResult>('version/check');
  }
  if (result.status !== 'error') {
    writeCachedUpdateResult(result);
  }
  return result;
}

export async function installDesktopUpdate(): Promise<void> {
  await invokeDesktop<void>('install_update');
}

export function formatPlatformLabel(platform: string): string {
  switch (platform.toLowerCase()) {
    case 'macos':
      return 'macOS';
    case 'windows':
      return 'Windows';
    case 'linux':
      return 'Linux';
    default:
      return platform;
  }
}
