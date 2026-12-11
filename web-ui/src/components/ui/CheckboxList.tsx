import { useId, type ReactNode } from 'react';
import { cx } from './cx';

export interface CheckboxOption {
  value: string;
  label: ReactNode;
}

export interface CheckboxListProps {
  legend: ReactNode;
  options: CheckboxOption[];
  value: string[];
  onChange: (value: string[]) => void;
  hint?: ReactNode;
  /** Text shown when there is nothing to pick. */
  emptyText?: ReactNode;
  className?: string;
}

/**
 * A multi-pick that works by tapping, in place of a <select multiple>,
 * which needs Ctrl or Cmd on a desktop and can't be used on a phone.
 * Each row is a full-width label, so the whole row is the tap target.
 */
export function CheckboxList({ legend, options, value, onChange, hint, emptyText, className }: CheckboxListProps) {
  const hintId = useId();
  const picked = new Set(value);
  const toggle = (v: string) => {
    onChange(picked.has(v) ? value.filter(x => x !== v) : [...value, v]);
  };

  return (
    <fieldset className={cx('min-w-0', className)} aria-describedby={hint ? hintId : undefined}>
      <legend className="text-xs text-gray-400 mb-1">{legend}</legend>
      {options.length === 0 ? (
        <p className="text-sm text-gray-400">{emptyText ?? 'Nothing to pick yet.'}</p>
      ) : (
        <div className="max-h-56 overflow-y-auto rounded border border-gray-700 bg-surface divide-y divide-gray-800">
          {options.map(o => (
            <label
              key={o.value}
              className="flex min-h-11 cursor-pointer items-center gap-3 px-3 py-2 text-sm text-gray-100 hover:bg-panel"
            >
              <input
                type="checkbox"
                className="h-4 w-4 accent-amber-600"
                checked={picked.has(o.value)}
                onChange={() => toggle(o.value)}
              />
              <span className="min-w-0">{o.label}</span>
            </label>
          ))}
        </div>
      )}
      {hint && <p id={hintId} className="mt-1 text-xs text-gray-400">{hint}</p>}
      {value.length > 0 && (
        <p className="mt-1 text-xs text-gray-400" aria-live="polite">{value.length} picked</p>
      )}
    </fieldset>
  );
}
