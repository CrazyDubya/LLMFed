import type { AnchorHTMLAttributes, ReactNode } from 'react';
import { cx } from './cx';

export interface SkipLinkProps extends AnchorHTMLAttributes<HTMLAnchorElement> {
  /** Destination anchor ID (defaults to "#main-content"). */
  href?: string;
  children?: ReactNode;
}

/**
 * Visually hidden bypass link revealed on keyboard focus so keyboard and
 * screen reader users can jump past repeated navigation directly to <main>.
 */
export function SkipLink({
  href = '#main-content',
  children = 'Skip to main content',
  className,
  ...rest
}: SkipLinkProps) {
  return (
    <a
      href={href}
      className={cx(
        'sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50',
        'bg-accent text-white border border-paper shadow-poster-sm',
        'focus:px-3.5 focus:py-2 text-sm font-medium leading-tight no-underline',
        'focus:outline-2 focus:outline-offset-2 focus:outline-amber-400',
        className,
      )}
      {...rest}
    >
      {children}
    </a>
  );
}
