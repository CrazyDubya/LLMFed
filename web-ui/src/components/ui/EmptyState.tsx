import type { ReactNode } from 'react';
import { cx } from './cx';

/** What a list shows when there is nothing in it, with an optional next step. */
export function EmptyState({ title, children, action, className }: {
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx('rounded-lg border border-dashed border-gray-700 p-6 text-center', className)}>
      <p className="font-medium text-gray-200">{title}</p>
      {children && <div className="mt-1 text-sm text-gray-400">{children}</div>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  );
}
