import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { cx } from './cx';

export interface ConfirmButtonProps {
  /** The button's own words, such as "Dissolve". */
  label: ReactNode;
  /** The question shown once it is pressed, such as "Dissolve The Wolfpack? This can't be undone." */
  question: ReactNode;
  /** Words on the button that goes ahead; defaults to label. */
  confirmLabel?: ReactNode;
  onConfirm: () => void;
  disabled?: boolean;
  className?: string;
}

/**
 * A button that asks before it acts, in place of the browser's confirm box.
 * The first press swaps it for the question, a button that goes ahead and
 * Cancel. Focus lands on Cancel, and Escape cancels.
 */
export function ConfirmButton({ label, question, confirmLabel, onConfirm, disabled, className }: ConfirmButtonProps) {
  const [asking, setAsking] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const openRef = useRef<HTMLButtonElement>(null);
  const wasAsking = useRef(false);

  useEffect(() => {
    if (asking) cancelRef.current?.focus();
    else if (wasAsking.current) openRef.current?.focus();
    wasAsking.current = asking;
  }, [asking]);

  if (!asking) {
    return (
      <button ref={openRef} type="button" disabled={disabled} onClick={() => setAsking(true)} className={className}>
        {label}
      </button>
    );
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape') { e.preventDefault(); setAsking(false); }
  }

  return (
    <div role="group" aria-label="Confirm" onKeyDown={onKeyDown} className="flex flex-wrap items-center gap-2">
      <span className="text-xs text-gray-300">{question}</span>
      <button
        type="button"
        disabled={disabled}
        onClick={() => { setAsking(false); onConfirm(); }}
        className={cx(className)}
      >
        {confirmLabel ?? label}
      </button>
      <button
        ref={cancelRef}
        type="button"
        onClick={() => setAsking(false)}
        className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-200 hover:border-gray-500"
      >
        Cancel
      </button>
    </div>
  );
}
