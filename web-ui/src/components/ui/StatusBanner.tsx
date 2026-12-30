import type { HTMLAttributes, ReactNode } from 'react';
import { cx } from './cx';

export type StatusBannerTone = 'error' | 'status' | 'info';
export type StatusBannerVariant = 'banner' | 'compact' | 'inline';

const VARIANT_TONE_STYLES: Record<StatusBannerVariant, Record<StatusBannerTone, string>> = {
  banner: {
    error: 'bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm',
    status: 'bg-panel border border-gray-700 rounded p-3 text-gray-300 text-sm',
    info: 'bg-panel border border-amber-800 rounded p-3 text-amber-300 text-sm',
  },
  compact: {
    error: 'p-2 bg-red-900/20 border border-red-800/50 rounded text-xs text-red-400',
    status: 'p-2 bg-panel border border-gray-800 rounded text-xs text-gray-400',
    info: 'p-2 bg-panel border border-amber-800/50 rounded text-xs text-amber-300',
  },
  inline: {
    error: 'text-red-400',
    status: 'text-gray-400',
    info: 'text-amber-300',
  },
};

const DISMISS_STYLES: Record<StatusBannerTone, string> = {
  error: 'text-red-300 hover:text-red-200',
  status: 'text-gray-300 hover:text-gray-100',
  info: 'text-amber-200 hover:text-amber-100',
};

export interface StatusBannerProps extends HTMLAttributes<HTMLElement> {
  tone?: StatusBannerTone;
  variant?: StatusBannerVariant;
  as?: 'div' | 'p' | 'span';
  onDismiss?: () => void;
  children: ReactNode;
}

/**
 * Shared accessible status/error message banner (WCAG 2.2 SC 4.1.3).
 * Maps error messages to role="alert" (ARIA19) and non-error status/info
 * messages to role="status" (ARIA22), both with aria-atomic="true".
 */
export function StatusBanner({
  tone = 'status',
  variant = 'banner',
  as: Tag = 'div',
  onDismiss,
  className,
  children,
  ...rest
}: StatusBannerProps) {
  const role = tone === 'error' ? 'alert' : 'status';

  return (
    <Tag
      role={role}
      aria-atomic="true"
      className={cx(VARIANT_TONE_STYLES[variant][tone], className)}
      {...rest}
    >
      {children}
      {onDismiss && (
        <>
          {' '}
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss message"
            className={cx('ml-2 underline-offset-2 hover:underline', DISMISS_STYLES[tone])}
          >
            dismiss
          </button>
        </>
      )}
    </Tag>
  );
}
