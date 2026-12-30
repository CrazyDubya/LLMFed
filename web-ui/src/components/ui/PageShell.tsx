import type { ReactNode } from 'react';
import { SkipLink } from './SkipLink';
import { cx } from './cx';

export interface PageShellProps {
  /** Optional page-level <header> rendered outside <main> as a banner landmark. */
  header?: ReactNode;
  /** Optional secondary sidebar rendered inside an <aside> landmark. */
  aside?: ReactNode;
  /** Accessible label for the optional <aside> landmark. */
  asideLabel?: string;
  /** Classes applied to the optional <aside> landmark. */
  asideClassName?: string;
  /** Classes applied to the wrapper around <main> and <aside> when aside is provided. */
  contentClassName?: string;
  /** Classes applied to the outer page container. */
  className?: string;
  /** Classes applied to the <main> landmark. */
  mainClassName?: string;
  /** ID for the <main> landmark targeted by SkipLink (defaults to "main-content"). */
  mainId?: string;
  /** Optional custom label for the skip link. */
  skipLabel?: string;
  children: ReactNode;
}

/**
 * Standard standalone page frame: provides a SkipLink, optional banner header
 * outside <main>, a focusable <main id="main-content" tabIndex={-1}> landmark,
 * and an optional <aside> complementary landmark.
 */
export function PageShell({
  header,
  aside,
  asideLabel,
  asideClassName,
  contentClassName,
  className,
  mainClassName,
  mainId = 'main-content',
  skipLabel,
  children,
}: PageShellProps) {
  const main = (
    <main
      id={mainId}
      tabIndex={-1}
      className={cx('focus:outline-none focus-visible:outline-2', mainClassName)}
    >
      {children}
    </main>
  );

  return (
    <div className={cx('min-h-screen bg-surface', className)}>
      <SkipLink href={`#${mainId}`}>{skipLabel}</SkipLink>
      {header}
      {aside ? (
        <div className={contentClassName}>
          {main}
          <aside aria-label={asideLabel} className={asideClassName}>
            {aside}
          </aside>
        </div>
      ) : main}
    </div>
  );
}
