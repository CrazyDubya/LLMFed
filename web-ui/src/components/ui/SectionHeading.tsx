import { forwardRef, type HTMLAttributes } from 'react';
import { cx } from './cx';

export type HeadingLevel = 'h2' | 'h3' | 'h4';
export type HeadingVariant = 'display' | 'panel' | 'subtle';

const VARIANT_CLASSES: Record<HeadingVariant, string> = {
  display: 'heading-display',
  panel: 'font-sans',
  subtle: 'font-sans text-xs font-semibold uppercase tracking-wide text-gray-400',
};

export interface SectionHeadingProps extends HTMLAttributes<HTMLHeadingElement> {
  /** Semantic heading level, independent of visual style. Defaults to 'h2'. */
  as?: HeadingLevel;
  /** Visual typography style. Defaults to 'panel'. */
  variant?: HeadingVariant;
}

/** Semantic section heading whose level (`h2`–`h4`) is decoupled from its visual style. */
export const SectionHeading = forwardRef<HTMLHeadingElement, SectionHeadingProps>(
  function SectionHeading({ as: Tag = 'h2', variant = 'panel', className, children, ...rest }, ref) {
    return (
      <Tag ref={ref} className={cx(VARIANT_CLASSES[variant], className)} {...rest}>
        {children}
      </Tag>
    );
  },
);
