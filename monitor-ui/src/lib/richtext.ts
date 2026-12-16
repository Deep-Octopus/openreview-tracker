import MarkdownIt from 'markdown-it';
import texmath from 'markdown-it-texmath';
import katex from 'katex';
import DOMPurify from 'dompurify';
import { translate } from '../i18n/store';

export function renderRichTextHtml(source: string): string {
  const md = new MarkdownIt({
    html: false,
    breaks: true,
    linkify: true,
  });
  (md.options as Record<string, unknown>).maxNesting = 32;
  const validate = md.validateLink;
  md.validateLink = (url: string) => validate(url) && !/^\s*data:/i.test(url);

  md.use(texmath, {
    engine: katex,
    delimiters: ['dollars', 'brackets'],
    katexOptions: {
      throwOnError: false,
      trust: false,
      strict: 'ignore',
      maxExpand: 1000,
      maxSize: 20,
      macros: {},
      output: 'htmlAndMathml',
    },
  });

  const openLink =
    md.renderer.rules.link_open ||
    ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options));

  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    tokens[idx].attrSet('target', '_blank');
    tokens[idx].attrSet('rel', 'noopener noreferrer');
    return openLink(tokens, idx, options, env, self);
  };

  md.renderer.rules.table_open = () => '<div class="md-table-scroll"><table>\n';
  md.renderer.rules.table_close = () => '</table></div>\n';

  // Review images remain explicit external links to avoid automatic third-party requests under strict CSP.
  md.renderer.rules.image = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    const href = md.utils.escapeHtml(token.attrGet('src') || '');
    const label = md.utils.escapeHtml(
      self.renderInlineAsText(token.children || [], options, env) || translate('richtext.imageFallback'),
    );
    const linkText = translate('richtext.imageLink', { label });
    return `<a class="md-image-link" href="${href}" target="_blank" rel="noopener noreferrer">${linkText}</a>`;
  };

  const rendered = md.render(String(source));
  return DOMPurify.sanitize(rendered, {
    USE_PROFILES: { html: true, svg: true, mathMl: true },
    ADD_ATTR: ['target'],
    ADD_TAGS: ['semantics', 'annotation'],
    FORBID_TAGS: ['style', 'iframe', 'object', 'embed', 'form', 'input', 'img', 'audio', 'video', 'source'],
  });
}

/**
 * Safely insert rendered Markdown/KaTeX HTML into a DOM node.
 * For plain non-math HTML when native Sanitizer API is available, delegates to Element.prototype.setHTML;
 * for KaTeX MathML/SVG output that requires inline math layout styles, uses DOMPurify-sanitized markup.
 */
export function setSanitizedRichText(element: HTMLElement, source: string): void {
  try {
    const sanitized = renderRichTextHtml(source);
    const hasMath = sanitized.includes('katex') || sanitized.includes('<math');
    const elWithSetHtml = element as HTMLElement & { setHTML?: (html: string) => void };
    if (!hasMath && typeof elWithSetHtml.setHTML === 'function') {
      elWithSetHtml.setHTML(sanitized);
    } else {
      element.innerHTML = sanitized;
    }
  } catch {
    element.textContent = source;
  }
}
