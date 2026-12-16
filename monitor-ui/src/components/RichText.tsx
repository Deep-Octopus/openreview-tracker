import { useEffect, useRef } from 'react';
import 'katex/dist/katex.min.css';
import { setSanitizedRichText } from '../lib/richtext';
import { displayValue } from '../lib/time';

interface RichTextProps {
  value: unknown;
  className?: string;
}

export function RichText({ value, className }: RichTextProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const text = displayValue(value);

  useEffect(() => {
    if (ref.current) {
      setSanitizedRichText(ref.current, text);
    }
  }, [text]);

  return <div ref={ref} className={`rich-text ${className ?? ''}`.trim()} />;
}
