import { cx } from './cx';

/** Grey placeholder bars shown while data loads. */
export function Skeleton({ lines = 3, className, label = 'Loading' }: { lines?: number; className?: string; label?: string }) {
  return (
    <div role="status" aria-live="polite" className={cx('space-y-2', className)}>
      <span className="sr-only">{label}</span>
      {Array.from({ length: lines }, (_, i) => (
        <div
          key={i}
          aria-hidden="true"
          className={cx('h-3 animate-pulse rounded bg-gray-800', i === lines - 1 && lines > 1 ? 'w-2/3' : 'w-full')}
        />
      ))}
    </div>
  );
}
