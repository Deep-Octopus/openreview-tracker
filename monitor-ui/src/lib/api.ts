import { getTimeLocale } from './time';

export interface ApiErrorMetadata {
  code?: string;
  endpoint?: string;
  retryAfter?: number;
  retryAt?: number;
  source?: 'local_cooldown' | 'upstream' | string;
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  code?: string;
  endpoint?: string;
  retryAfter?: number;
  retryAt?: number;
  source?: string;

  constructor(status: number, message: string, detail?: unknown, meta?: ApiErrorMetadata) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = meta?.code;
    this.endpoint = meta?.endpoint;
    this.retryAfter = meta?.retryAfter;
    this.retryAt = meta?.retryAt;
    this.source = meta?.source;
  }
}

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler | null = null;

const DESKTOP_TOKEN_STORAGE_KEY = 'orm.desktop_token';
let desktopTokenCache: string | null = null;

export function setDesktopToken(token: string | null) {
  const cleaned = token?.trim() || null;
  desktopTokenCache = cleaned;
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      if (cleaned) {
        window.sessionStorage.setItem(DESKTOP_TOKEN_STORAGE_KEY, cleaned);
      } else {
        window.sessionStorage.removeItem(DESKTOP_TOKEN_STORAGE_KEY);
      }
    }
  } catch {
    // Ignore sessionStorage errors in restricted environments
  }
}

export function getDesktopToken(): string | null {
  if (desktopTokenCache) return desktopTokenCache;
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      const stored = window.sessionStorage.getItem(DESKTOP_TOKEN_STORAGE_KEY)?.trim() || null;
      if (stored) {
        desktopTokenCache = stored;
        return stored;
      }
    }
  } catch {
    // Ignore sessionStorage errors
  }
  return null;
}

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null) {
  onUnauthorized = handler;
}

export function extractErrorMessage(status: number, body: Record<string, unknown>): string {
  if (typeof body.detail === 'string' && body.detail.trim()) {
    return body.detail;
  }
  if (body.detail && typeof body.detail === 'object' && !Array.isArray(body.detail)) {
    const obj = body.detail as { message?: unknown; detail?: unknown };
    if (typeof obj.message === 'string' && obj.message.trim()) return obj.message;
    if (typeof obj.detail === 'string' && obj.detail.trim()) return obj.detail;
  }
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    const first = body.detail[0] as { msg?: string } | undefined;
    if (first?.msg) return first.msg;
  }
  if (typeof body.message === 'string' && body.message.trim()) {
    return body.message;
  }
  const isEn = getTimeLocale() === 'en';
  switch (status) {
    case 401:
      return isEn ? 'Session expired; please sign in again.' : '登录会话已失效，请重新登录。';
    case 403:
      return isEn ? 'Request rejected or missing security header; please refresh.' : '请求被拒绝或缺少安全头，请刷新后重试。';
    case 409:
      return isEn ? 'Conflict or action already in progress; please refresh.' : '状态冲突或正在执行中，请刷新后重试。';
    case 426:
      return isEn
        ? 'OpenReview client version outdated; upgrade openreview-py and retry.'
        : 'OpenReview 客户端版本过旧，服务端拒绝请求，请升级 openreview-py 后重试。';
    case 428:
      return isEn ? 'OpenReview account requires two-factor verification (2FA).' : 'OpenReview 账号需要完成双因素验证（MFA）。';
    case 429:
      return isEn ? 'Rate limited by OpenReview; please wait and retry.' : '请求过于频繁或 OpenReview 暂时限流，请稍后再试。';
    default:
      return isEn ? 'Request failed; please check your input or retry later.' : '请求处理失败，请检查输入或稍后重试。';
  }
}

export function parseApiErrorMetadata(
  payload: Record<string, unknown>,
  retryAfterHeader?: string | null,
  nowSeconds: number = Date.now() / 1000,
): ApiErrorMetadata {
  const detailObj =
    payload.detail && typeof payload.detail === 'object' && !Array.isArray(payload.detail)
      ? (payload.detail as Record<string, unknown>)
      : {};
  const pickString = (key: string): string | undefined => {
    const raw = payload[key] ?? detailObj[key];
    return typeof raw === 'string' && raw.trim() ? raw.trim() : undefined;
  };
  const pickNumber = (key: string): number | undefined => {
    const raw = payload[key] ?? detailObj[key];
    return typeof raw === 'number' && Number.isFinite(raw) ? raw : undefined;
  };

  let retryAfter = pickNumber('retry_after');
  if (retryAfter === undefined && retryAfterHeader) {
    const parsed = Number(retryAfterHeader);
    if (Number.isFinite(parsed) && parsed > 0) {
      retryAfter = parsed;
    }
  }
  let retryAt = pickNumber('retry_at');
  if (retryAt === undefined && retryAfter !== undefined) {
    retryAt = nowSeconds + retryAfter;
  }

  return {
    code: pickString('code'),
    endpoint: pickString('endpoint'),
    retryAfter,
    retryAt,
    source: pickString('source'),
  };
}

export function buildApiUrl(path: string, apiBase: string = import.meta.env.VITE_API_BASE ?? ''): string {
  const cleanPath = path.replace(/^\/+/, '');
  const trimmedBase = apiBase.trim().replace(/\/+$/, '');
  if (!trimmedBase) {
    return `/api/${cleanPath}`;
  }
  if (trimmedBase.endsWith('/api')) {
    return `${trimmedBase}/${cleanPath}`;
  }
  return `${trimmedBase}/api/${cleanPath}`;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
  suppressUnauthorized?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? (options.body !== undefined ? 'POST' : 'GET');
  const headers: Record<string, string> = {
    'X-Monitor-Request': '1',
  };
  const desktopToken = getDesktopToken();
  if (desktopToken) {
    headers['X-Monitor-Desktop-Token'] = desktopToken;
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  const url = buildApiUrl(path);
  const credentials: RequestCredentials = /^https?:\/\//i.test(url) ? 'include' : 'same-origin';
  const response = await fetch(url, {
    method,
    credentials,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  });

  const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) {
    if (
      response.status === 401 &&
      !options.suppressUnauthorized &&
      path !== 'login' &&
      path !== 'setup' &&
      path !== 'session' &&
      path !== 'desktop/bootstrap'
    ) {
      onUnauthorized?.();
    }
    const meta = parseApiErrorMetadata(payload, response.headers.get('Retry-After'));
    throw new ApiError(response.status, extractErrorMessage(response.status, payload), payload.detail, meta);
  }
  return payload as T;
}

export const apiGet = <T>(path: string, signal?: AbortSignal) =>
  apiRequest<T>(path, { method: 'GET', signal });

export const apiPost = <T>(path: string, body: unknown = {}, options?: Omit<RequestOptions, 'method' | 'body'>) =>
  apiRequest<T>(path, { method: 'POST', body, ...options });

export const apiPut = <T>(path: string, body: unknown = {}, options?: Omit<RequestOptions, 'method' | 'body'>) =>
  apiRequest<T>(path, { method: 'PUT', body, ...options });

export const apiDelete = <T>(path: string, options?: Omit<RequestOptions, 'method' | 'body'>) =>
  apiRequest<T>(path, { method: 'DELETE', ...options });

export const bootstrapDesktopSession = (token: string) =>
  apiPost<{ authenticated: boolean; desktop_mode: boolean; message?: string }>(
    'desktop/bootstrap',
    { token },
    { suppressUnauthorized: true },
  );
