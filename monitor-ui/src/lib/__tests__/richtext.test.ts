// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { renderRichTextHtml, setSanitizedRichText } from '../richtext';

function renderToDiv(source: string): HTMLDivElement {
  const div = document.createElement('div');
  div.innerHTML = renderRichTextHtml(source);
  return div;
}

describe('richtext Markdown, KaTeX, and XSS sanitization', () => {
  it('renders headings, lists, links, quotes, tables, emphasis, and code fences', () => {
    const div = renderToDiv(
      '# Heading\n\n**bold** *italic* [paper](https://openreview.net)\n\n- one\n- two\n\n> quote\n\n| Score | Value |\n|---|---|\n| A | 6 |\n\n```python\nprint("$x$")\n```',
    );
    for (const selector of ['h1', 'strong', 'em', 'ul', 'blockquote', 'table', 'pre code']) {
      expect(div.querySelector(selector), selector).not.toBeNull();
    }
    const link = div.querySelector('a') as HTMLAnchorElement;
    expect(link.target).toBe('_blank');
    expect(link.rel).toBe('noopener noreferrer');
    expect(div.querySelector('pre code')?.textContent?.trim()).toBe('print("$x$")');
    expect(div.querySelectorAll('.katex').length).toBe(0);
    expect(div.querySelector('.md-table-scroll table')).not.toBeNull();
  });

  it('renders all four math delimiters with accessible MathML', () => {
    for (const source of [
      String.raw`Inline $\alpha_1^2 + \beta$ end`,
      String.raw`Inline \(\alpha_1^2 + \beta\) end`,
      '$$\n\\frac{1}{n}\\sum_{i=1}^{n} x_i\n$$',
      String.raw`\[\begin{aligned}a&=b+c\\d&=e\end{aligned}\]`,
    ]) {
      const div = renderToDiv(source);
      expect(div.querySelector('.katex'), source).not.toBeNull();
      expect(div.querySelector('math'), 'MathML preserved').not.toBeNull();
      expect(div.querySelectorAll('.katex-error').length).toBe(0);
    }
    expect(renderToDiv('$$x^2$$').querySelector('.katex-display')).not.toBeNull();
  });

  it('keeps escaped dollars, inline code, and fenced formulas literal', () => {
    const div = renderToDiv(
      String.raw`Price \$10 and code ` + '`$x$`' + '\n\nUnmatched $x\n\n```latex\n$$x^2$$\n```',
    );
    expect(div.querySelectorAll('.katex').length).toBe(0);
    expect(div.querySelector('pre code')?.textContent?.trim()).toBe('$$x^2$$');
  });

  it('prevents untrusted HTML, Markdown links, and LaTeX from executing or loading images', () => {
    const source = String.raw`<script>alert(1)</script><img src=x onerror=alert(1)>
[bad](javascript:alert(1)) [bad](data:text/html,test)
![remote](https://example.test/pixel.png)
$\href{javascript:alert(1)}{click}$
$\includegraphics{https://example.test/pixel.png}$
$\htmlClass{evil}{x}$`;
    const div = renderToDiv(source);
    expect(div.querySelectorAll('script,img,iframe,object,embed,[onerror],.evil').length).toBe(0);
    for (const link of Array.from(div.querySelectorAll('a'))) {
      expect(link.href).toMatch(/^https:\/\//);
    }
    expect(div.querySelector('a.md-image-link')).not.toBeNull();
    expect(div.textContent).toContain('<script>');
  });

  it('keeps invalid formulas readable without breaking subsequent Markdown', () => {
    const div = renderToDiv(String.raw`$\frac{<script>$` + '\n\n**Still readable**');
    expect(div.querySelector('.katex-error')).not.toBeNull();
    expect(div.querySelector('strong')?.textContent).toBe('Still readable');
    expect(div.querySelectorAll('script').length).toBe(0);
  });

  it('isolates math macros across renders and bounds recursive macro expansion', () => {
    renderToDiv(String.raw`$\gdef\privateMacro{z}\privateMacro$`);
    const next = renderToDiv(String.raw`$\privateMacro$`);
    expect(next.textContent).toContain('\\privateMacro');
    expect(next.querySelector('mi')).toBeNull();
    expect(renderToDiv(String.raw`$\def\loop{\loop}\loop$`).querySelector('.katex-error')).not.toBeNull();
  });

  it('inserts sanitized markup via setSanitizedRichText', () => {
    const host = document.createElement('div');
    setSanitizedRichText(host, '**review** $x^2$ <script>alert(1)</script>');
    expect(host.querySelector('strong')?.textContent).toBe('review');
    expect(host.querySelector('.katex')).not.toBeNull();
    expect(host.querySelector('script')).toBeNull();
  });
});
