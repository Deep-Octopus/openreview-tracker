import { afterEach, describe, expect, it, vi } from 'vitest';

import { apiPost, buildApiUrl, getDesktopToken, setDesktopToken } from '../api';

describe('buildApiUrl', () => {
  it('defaults to same-origin /api/ path when apiBase is empty', () => {
    expect(buildApiUrl('papers', '')).toBe('/api/papers');
    expect(buildApiUrl('/papers/abc', '   ')).toBe('/api/papers/abc');
  });

  it('joins custom subpath or origin cleanly without duplicate slashes', () => {
    expect(buildApiUrl('session', '/tracker')).toBe('/tracker/api/session');
    expect(buildApiUrl('/session', '/tracker/')).toBe('/tracker/api/session');
    expect(buildApiUrl('papers', 'https://tracker.example.com')).toBe('https://tracker.example.com/api/papers');
    expect(buildApiUrl('/papers', 'https://tracker.example.com/')).toBe('https://tracker.example.com/api/papers');
  });

  it('avoids duplicating /api when apiBase already ends with /api', () => {
    expect(buildApiUrl('papers', 'https://tracker.example.com/api')).toBe('https://tracker.example.com/api/papers');
    expect(buildApiUrl('/papers', 'https://tracker.example.com/api/')).toBe('https://tracker.example.com/api/papers');
    expect(buildApiUrl('session', '/proxy/api')).toBe('/proxy/api/session');
  });
});

describe('desktop token header propagation', () => {
  afterEach(() => {
    setDesktopToken(null);
    vi.restoreAllMocks();
  });

  it('attaches X-Monitor-Desktop-Token on API calls in desktop mode and clears cleanly', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      headers: new Headers(),
      json: async () => ({ enabled: true }),
    }));
    vi.stubGlobal('fetch', fetchMock);

    setDesktopToken('desktop-secret-123');
    expect(getDesktopToken()).toBe('desktop-secret-123');

    await apiPost('toggle', {});
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers['X-Monitor-Request']).toBe('1');
    expect(headers['X-Monitor-Desktop-Token']).toBe('desktop-secret-123');

    setDesktopToken(null);
    expect(getDesktopToken()).toBeNull();
  });
});
