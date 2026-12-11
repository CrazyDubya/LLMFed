import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode } from 'react';
import { cx } from './cx';

/** Shared look for text inputs and selects. */
export const inputClass =
  'w-full px-3 py-2 bg-surface border border-gray-700 rounded text-gray-100 placeholder-gray-500 focus:outline-none focus:border-amber-500';

export interface FieldProps {
  label: ReactNode;
  /** One input, select or textarea; it gets an id tied to the label. */
  children: ReactElement<{ id?: string; 'aria-describedby'?: string }>;
  hint?: ReactNode;
  error?: ReactNode;
  className?: string;
}

/**
 * A label tied to its control by htmlFor/id, with optional hint and error
 * text announced through aria-describedby.
 */
export function Field({ label, children, hint, error, className }: FieldProps) {
  const autoId = useId();
  const controlId = (isValidElement(children) && children.props.id) || autoId;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  const describedBy = [children.props['aria-describedby'], hintId, errorId].filter(Boolean).join(' ') || undefined;

  return (
    <div className={cx('space-y-1', className)}>
      <label htmlFor={controlId} className="block text-sm text-gray-400">{label}</label>
      {cloneElement(children, { id: controlId, 'aria-describedby': describedBy })}
      {hint && <p id={hintId} className="text-xs text-gray-400">{hint}</p>}
      {error && <p id={errorId} role="alert" className="text-xs text-red-300">{error}</p>}
    </div>
  );
}
