import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { AppState, DesktopEventsResponse, MonitorItem, SessionInfo } from '../types';
import { ApiError, apiGet, apiPost, bootstrapDesktopSession, setDesktopToken, setUnauthorizedHandler } from '../lib/api';
import { useI18n } from '../i18n';

export interface ToastItem {
  id: number;
  message: string;
  tone: 'default' | 'success' | 'error';
  leaving?: boolean;
}

interface ClockAnchor {
  seconds: number;
  tick: number;
}

const BROWSER_NOTIF_KEY = 'orm.browser_notifications';

interface AppContextValue {
  session: SessionInfo | null;
  bootLoading: boolean;
  state: AppState | null;
  stateLoading: boolean;
  stateError: string | null;
  now: number;
  toasts: ToastItem[];
  browserNotifEnabled: boolean;
  setBrowserNotifEnabled: (enabled: boolean) => void;
  pushToast: (message: string, tone?: ToastItem['tone']) => void;
  dismissToast: (id: number) => void;
  refreshSession: () => Promise<SessionInfo>;
  refreshState: (opts?: { silent?: boolean }) => Promise<AppState | null>;
  patchMonitor: (monitor: MonitorItem) => void;
  logout: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const { t, syncLocaleFromBackend } = useI18n();
  const navigate = useNavigate();

  const [session, setSession] = useState<SessionInfo | null>(null);
  const [bootLoading, setBootLoading] = useState(true);
  const [state, setState] = useState<AppState | null>(null);
  const [stateLoading, setStateLoading] = useState(false);
  const [stateError, setStateError] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [browserNotifEnabled, setBrowserNotifEnabledState] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(BROWSER_NOTIF_KEY) === '1';
    } catch {
      return false;
    }
  });

  const anchorRef = useRef<ClockAnchor | null>(null);
  const toastSeqRef = useRef(1);
  const inFlightRef = useRef<Promise<AppState | null> | null>(null);
  const lastEventIdRef = useRef<number | null>(null);

  const setBrowserNotifEnabled = useCallback((enabled: boolean) => {
    setBrowserNotifEnabledState(enabled);
    try {
      window.localStorage.setItem(BROWSER_NOTIF_KEY, enabled ? '1' : '0');
    } catch {
      // Ignore storage errors
    }
  }, []);

  const computeNow = useCallback(() => {
    const anchor = anchorRef.current;
    if (!anchor) return Date.now() / 1000;
    return anchor.seconds + (performance.now() - anchor.tick) / 1000;
  }, []);

  const dismissToast = useCallback((id: number) => {
    const reduced =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      setToasts((prev) => prev.filter((item) => item.id !== id));
      return;
    }
    setToasts((prev) =>
      prev.map((item) => (item.id === id ? { ...item, leaving: true } : item)),
    );
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((item) => item.id !== id));
    }, 160);
  }, []);

  const pushToast = useCallback(
    (message: string, tone: ToastItem['tone'] = 'default') => {
      const id = toastSeqRef.current++;
      setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
      window.setTimeout(() => {
        dismissToast(id);
      }, 5200);
    },
    [dismissToast],
  );

  const refreshState = useCallback(async (opts?: { silent?: boolean }): Promise<AppState | null> => {
    if (inFlightRef.current) return inFlightRef.current;
    if (!opts?.silent) setStateLoading(true);
    const promise = (async () => {
      try {
        const next = await apiGet<AppState>('state');
        if (Number.isFinite(next.server_now)) {
          anchorRef.current = { seconds: next.server_now, tick: performance.now() };
          setNow(next.server_now);
        }
        setState(next);
        setStateError(null);
        syncLocaleFromBackend(next.language);
        return next;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          return null;
        }
        const msg = err instanceof Error ? err.message : t('common.operationFailed');
        setStateError(msg);
        if (!opts?.silent) pushToast(msg, 'error');
        return null;
      } finally {
        setStateLoading(false);
        inFlightRef.current = null;
      }
    })();
    inFlightRef.current = promise;
    return promise;
  }, [pushToast, syncLocaleFromBackend, t]);

  const refreshSession = useCallback(async (): Promise<SessionInfo> => {
    try {
      const info = await apiGet<SessionInfo>('session');
      setSession(info);
      if (info.authenticated) {
        await refreshState({ silent: true });
      } else {
        setState(null);
      }
      return info;
    } finally {
      setBootLoading(false);
    }
  }, [refreshState]);

  const patchMonitor = useCallback((updated: MonitorItem) => {
    setState((prev) => {
      if (!prev) return prev;
      const exists = prev.monitors.some((m) => m.id === updated.id);
      if (!exists) return prev;
      return {
        ...prev,
        monitors: prev.monitors.map((m) => (m.id === updated.id ? updated : m)),
      };
    });
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiPost('logout', {});
    } catch {
      // Ignore logout failure and re-check session.
    }
    setState(null);
    lastEventIdRef.current = null;
    await refreshSession();
    pushToast(t('nav.loggedOut'));
  }, [refreshSession, pushToast, t]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setState(null);
      lastEventIdRef.current = null;
      setSession((prev) => (prev ? { ...prev, authenticated: false } : { initialized: true, authenticated: false }));
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    let active = true;
    const boot = async () => {
      try {
        const params = new URLSearchParams(window.location.search);
        const desktopToken = params.get('desktop_token');
        if (desktopToken) {
          setDesktopToken(desktopToken);
          params.delete('desktop_token');
          const nextSearch = params.toString();
          const cleanUrl = `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ''}${window.location.hash}`;
          window.history.replaceState(null, '', cleanUrl);
          await bootstrapDesktopSession(desktopToken);
        }
      } catch (err) {
        if (active) {
          pushToast(`${t('common.operationFailed')}: ${err instanceof Error ? err.message : String(err)}`, 'error');
        }
      }
      if (!active) return;
      try {
        await refreshSession();
      } catch (err) {
        if (active) {
          setBootLoading(false);
          pushToast(`${t('common.operationFailed')}: ${err instanceof Error ? err.message : String(err)}`, 'error');
        }
      }
    };
    void boot();
    return () => {
      active = false;
    };
  }, [refreshSession, pushToast, t]);

  // Background 5-second state polling when authenticated and tab is visible.
  useEffect(() => {
    if (!session?.authenticated) return;
    const id = window.setInterval(() => {
      if (!document.hidden) {
        refreshState({ silent: true });
      }
    }, 5000);
    return () => window.clearInterval(id);
  }, [session?.authenticated, refreshState]);

  const isDesktopMode = Boolean(state?.desktop_mode || session?.desktop_mode);

  // Poll /api/events for browser native notifications when enabled & granted.
  // Disabled in Desktop App mode because Tauri delivers native OS notifications directly.
  useEffect(() => {
    if (!session?.authenticated || !browserNotifEnabled || isDesktopMode) return;
    if (typeof window === 'undefined' || typeof Notification === 'undefined' || Notification.permission !== 'granted') {
      return;
    }

    let cancelled = false;
    const pollEvents = async () => {
      try {
        if (lastEventIdRef.current === null) {
          const initial = await apiGet<DesktopEventsResponse>('events?since_id=0&limit=1');
          if (!cancelled) {
            lastEventIdRef.current = initial.latest_event_id;
          }
          return;
        }
        const res = await apiGet<DesktopEventsResponse>(
          `events?since_id=${lastEventIdRef.current}&limit=20`,
        );
        if (cancelled) return;
        if (res.latest_event_id > lastEventIdRef.current) {
          lastEventIdRef.current = res.latest_event_id;
        }
        for (const ev of res.events) {
          try {
            const notif = new Notification(ev.title, {
              body: ev.body.slice(0, 240),
              tag: `orm-${ev.id}`,
            });
            notif.onclick = () => {
              window.focus();
              if (ev.route) navigate(ev.route);
              notif.close();
            };
          } catch {
            // Ignore notification construction failure
          }
        }
      } catch {
        // Silent background poll
      }
    };

    void pollEvents();
    const id = window.setInterval(() => void pollEvents(), 15000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [session?.authenticated, browserNotifEnabled, isDesktopMode, navigate]);

  // 1-second clock tick for live countdowns without triggering network requests.
  useEffect(() => {
    if (!session?.authenticated) return;
    const tick = () => {
      if (!document.hidden) {
        setNow(computeNow());
      }
    };
    const id = window.setInterval(tick, 1000);
    const onVisibility = () => {
      if (!document.hidden) {
        setNow(computeNow());
        refreshState({ silent: true });
      }
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.clearInterval(id);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [session?.authenticated, computeNow, refreshState]);

  const value = useMemo<AppContextValue>(
    () => ({
      session,
      bootLoading,
      state,
      stateLoading,
      stateError,
      now,
      toasts,
      browserNotifEnabled,
      setBrowserNotifEnabled,
      pushToast,
      dismissToast,
      refreshSession,
      refreshState,
      patchMonitor,
      logout,
    }),
    [
      session,
      bootLoading,
      state,
      stateLoading,
      stateError,
      now,
      toasts,
      browserNotifEnabled,
      setBrowserNotifEnabled,
      pushToast,
      dismissToast,
      refreshSession,
      refreshState,
      patchMonitor,
      logout,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}
