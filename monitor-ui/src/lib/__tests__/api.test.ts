import { describe, expect, it } from 'vitest';

import { buildApiUrl } from '../api';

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
