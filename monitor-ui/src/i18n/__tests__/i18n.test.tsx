// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  I18nProvider,
  LOCALE_OPTIONS,
  LOCALE_STORAGE_KEY,
  SUPPORTED_LOCALES,
  detectBrowserLocale,
  detectLocaleFromList,
  getSavedLocale,
  loadLocaleDictionary,
  matchSupportedLocale,
  normalizeLocale,
  registerLocaleDictionary,
  translate,
  type I18nKey,
  type Locale,
  type LocaleDictionary,
} from '../index';

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { en } from '../locales/en';
import { zhCN } from '../locales/zh-CN';
import { zhTW } from '../locales/zh-TW';
import { ja } from '../locales/ja';
import { ko } from '../locales/ko';
import { de } from '../locales/de';
import { LanguageSwitcher } from '../../components/LanguageSwitcher';

const ALL_DICTS: Record<Locale, LocaleDictionary> = {
  'zh-CN': zhCN,
  'zh-TW': zhTW,
  en,
  ja,
  ko,
  de,
};

function extractPlaceholders(template: string): string[] {
  const matches = template.match(/\{[A-Za-z0-9_]+\}/g) ?? [];
  return [...new Set(matches)].sort();
}

describe('6-locale i18n dictionary completeness & quality', () => {
  const canonicalKeys = Object.keys(en).sort() as I18nKey[];

  it('has 100% identical key sets across all 6 locales with zero missing, orphan, or empty values', () => {
    expect(SUPPORTED_LOCALES).toEqual(['zh-CN', 'zh-TW', 'en', 'ja', 'ko', 'de']);
    expect(LOCALE_OPTIONS.map((o) => o.code)).toEqual(['zh-CN', 'zh-TW', 'en', 'ja', 'ko', 'de']);

    for (const locale of SUPPORTED_LOCALES) {
      const dict = ALL_DICTS[locale];
      const keys = Object.keys(dict).sort();
      expect(keys, `key mismatch for ${locale}`).toEqual(canonicalKeys);

      for (const key of canonicalKeys) {
        const value = dict[key];
        expect(typeof value, `${locale}.${key} must be string`).toBe('string');
        expect(value.trim().length, `${locale}.${key} must not be empty`).toBeGreaterThan(0);
      }
    }
  });

  it('keeps {param} interpolation placeholders 100% aligned across all 6 locales', () => {
    for (const key of canonicalKeys) {
      const expectedPlaceholders = extractPlaceholders(en[key]);
      for (const locale of SUPPORTED_LOCALES) {
        const actual = extractPlaceholders(ALL_DICTS[locale][key]);
        expect(actual, `placeholder mismatch for ${locale}.${key}`).toEqual(expectedPlaceholders);
      }
    }
  });

  it('uses authentic Traditional Chinese terminology in zh-TW without Simplified Chinese leakage', () => {
    const simplifiedLeaks = ['设置', '账号', '验证', '归档', '状态栏', '渠道', '论文', '评审', '链接', '记录', '导出', '隐藏'];
    const allTwText = Object.values(zhTW).join('\n');
    for (const term of simplifiedLeaks) {
      expect(allTwText, `zh-TW should not contain simplified term "${term}"`).not.toContain(term);
    }
    expect(zhTW['nav.settings']).toBe('系統設定');
    expect(zhTW['nav.notifChannels']).toBe('通知管道');
    expect(zhTW['card.archive']).toBe('歸檔');
  });

  it('lazy-loads every non-English locale dictionary cleanly and interpolates correctly', async () => {
    for (const locale of SUPPORTED_LOCALES) {
      const loaded = await loadLocaleDictionary(locale);
      expect(loaded).toBe(ALL_DICTS[locale]);
      expect(translate('dash.activeQuota', { active: 4, limit: 20 }, locale)).toContain('4/20');
    }
  });
});

describe('6-locale detection, legacy zh compatibility, and English fallback', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('maps supported locales and regional variants accurately', () => {
    const cases: Array<[string, Locale]> = [
      ['zh-CN', 'zh-CN'],
      ['zh-SG', 'zh-CN'],
      ['zh-Hans', 'zh-CN'],
      ['zh-Hans-CN', 'zh-CN'],
      ['zh', 'zh-CN'],
      ['zh-TW', 'zh-TW'],
      ['zh-HK', 'zh-TW'],
      ['zh-MO', 'zh-TW'],
      ['zh-Hant', 'zh-TW'],
      ['zh-Hant-TW', 'zh-TW'],
      ['en', 'en'],
      ['en-US', 'en'],
      ['en-GB', 'en'],
      ['ja', 'ja'],
      ['ja-JP', 'ja'],
      ['ko', 'ko'],
      ['ko-KR', 'ko'],
      ['de', 'de'],
      ['de-DE', 'de'],
      ['de-AT', 'de'],
      ['de_CH.UTF-8', 'de'],
    ];
    for (const [input, expected] of cases) {
      expect(normalizeLocale(input), input).toBe(expected);
      expect(matchSupportedLocale(input), input).toBe(expected);
    }
  });

  it('strictly falls back to English for unsupported system/browser languages', () => {
    const unsupported = ['fr', 'fr-FR', 'es', 'es-MX', 'pt-BR', 'ru', 'ru-RU', 'it', 'ar-SA', 'C', 'POSIX', '', 'xx-YY'];
    for (const tag of unsupported) {
      expect(matchSupportedLocale(tag), tag).toBeNull();
      expect(normalizeLocale(tag), tag).toBe('en');
      expect(detectBrowserLocale({ languages: [tag], language: tag }), tag).toBe('en');
    }
    expect(detectLocaleFromList(['fr-FR', 'es-ES', 'pt-BR'])).toBe('en');
    expect(detectLocaleFromList([])).toBe('en');
    expect(detectLocaleFromList(['fr-FR', 'ja-JP'])).toBe('ja');
    expect(detectLocaleFromList(['zh-HK', 'en-US'])).toBe('zh-TW');
  });

  it('auto-migrates legacy localStorage value "zh" to "zh-CN"', () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, 'zh');
    expect(getSavedLocale()).toBe('zh-CN');
    expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('zh-CN');
  });
});

describe('LanguageSwitcher UI & synchronization', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    window.localStorage.clear();
    for (const loc of SUPPORTED_LOCALES) {
      registerLocaleDictionary(loc, ALL_DICTS[loc]);
    }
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
    delete window.__TAURI__;
  });

  it('switches across 6 locales and syncs document.lang, localStorage, desktop invoke, and backend PATCH', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ language: 'de' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const invokeMock = vi.fn().mockResolvedValue(undefined);
    window.__TAURI__ = { core: { invoke: invokeMock } };
    window.localStorage.setItem(LOCALE_STORAGE_KEY, 'en');

    act(() => {
      root.render(
        <I18nProvider>
          <LanguageSwitcher />
        </I18nProvider>,
      );
    });

    const trigger = container.querySelector<HTMLButtonElement>('button.lang-toggle-btn');
    expect(trigger).not.toBeNull();
    act(() => {
      trigger!.click();
    });

    const menuItems = Array.from(container.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]'));
    expect(menuItems.map((el) => el.dataset.locale)).toEqual(['zh-CN', 'zh-TW', 'en', 'ja', 'ko', 'de']);

    const deOption = container.querySelector<HTMLButtonElement>('[data-locale="de"]');
    expect(deOption).not.toBeNull();
    await act(async () => {
      deOption!.click();
      await Promise.resolve();
    });

    expect(document.documentElement.lang).toBe('de');
    expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('de');
    expect(invokeMock).toHaveBeenCalledWith('set_app_language', { lang: 'de' });
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/settings',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ language: 'de' }),
      }),
    );
  });
});
