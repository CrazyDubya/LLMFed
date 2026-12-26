import { useId, type HTMLAttributes, type ReactNode } from 'react';
import { cx } from './cx';
import { SectionHeading, type HeadingLevel, type HeadingVariant } from './SectionHeading';

const PADDING = { none: '', sm: 'p-4', md: 'p-5', lg: 'p-6' } as const;

export interface CardProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
  padding?: keyof typeof PADDING;
  /** Render as a <section> with this heading, labelled for screen readers. */
  title?: ReactNode;
  /** Semantic heading level for the card title. Defaults to 'h2'. */
  headingLevel?: HeadingLevel;
  /** Visual typography style for the card title. Defaults to 'display'. */
  headingVariant?: HeadingVariant;
  /** Extra controls shown at the right of the heading row. */
  actions?: ReactNode;
}

/** The standard panel: raised background, hairline border, rounded corners. */
export function Card({
  padding = 'sm',
  title,
  headingLevel = 'h2',
  headingVariant = 'display',
  actions,
  className,
  children,
  ...rest
}: CardProps) {
  const autoId = useId();
  const classes = cx('bg-panel rounded-lg border border-line shadow-poster', PADDING[padding], className);
  if (title === undefined) {
    return <div className={classes} {...rest}>{children}</div>;
  }
  const headingId = rest.id ? `${rest.id}-title` : `${autoId}-title`;
  return (
    <section aria-labelledby={headingId} className={classes} {...rest}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <SectionHeading
          as={headingLevel}
          variant={headingVariant}
          id={headingId}
          className="text-lg font-semibold text-gray-100"
        >
          {title}
        </SectionHeading>
        {actions}
      </div>
      {children}
    </section>
  );
}
