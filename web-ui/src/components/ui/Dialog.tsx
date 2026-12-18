import { useCallback, useEffect, useRef, type HTMLAttributes, type ReactNode, type RefObject } from 'react';

const TABBABLE_SELECTOR = [
  'a[href]',
  'area[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  'iframe',
  'object',
  'embed',
  '[contenteditable="true"]',
  '[contenteditable=""]',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

function isVisibleWithin(element: HTMLElement, container: HTMLElement): boolean {
  let current: HTMLElement | null = element;
  while (current) {
    if (current.hidden || current.hasAttribute('inert')) return false;
    const style = window.getComputedStyle(current);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    if (current === container) break;
    current = current.parentElement;
  }
  return true;
}

/** Return visible, tabbable descendants of a dialog container in DOM order. */
function getTabbableElements(container: HTMLElement): HTMLElement[] {
  const candidates = Array.from(container.querySelectorAll<HTMLElement>(TABBABLE_SELECTOR));
  return candidates.filter((el) => {
    if (el.tabIndex < 0) return false;
    if (el.hasAttribute('disabled')) return false;
    return isVisibleWithin(el, container);
  });
}

export interface UseDialogFocusOptions {
  /** Whether the dialog is currently open. */
  open: boolean;
  /** Called when the user dismisses the dialog via Escape or an outside click. */
  onClose: () => void;
  /** Modal dialogs expose aria-modal="true" and trap Tab/Shift+Tab inside the dialog. Defaults to true. */
  modal?: boolean;
  /** Element to focus when the dialog opens. Falls back to the first tabbable descendant, then the dialog itself. */
  initialFocusRef?: RefObject<HTMLElement | null>;
  /** Element to focus when the dialog closes. Falls back to the element focused before the dialog opened. */
  returnFocusRef?: RefObject<HTMLElement | null>;
  /** Close on mousedown outside the dialog (and outside outsideClickContainerRef). Defaults to !modal. */
  closeOnOutsideClick?: boolean;
  /** Optional wrapper ref (e.g. trigger + popover container) treated as inside for outside-click detection. */
  outsideClickContainerRef?: RefObject<HTMLElement | null>;
  /** Whether to restore focus to the opener on close. Defaults to true. */
  restoreFocus?: boolean;
}

export interface UseDialogFocusResult {
  dialogRef: RefObject<HTMLDivElement | null>;
  dialogProps: {
    role: 'dialog';
    'aria-modal'?: true;
    tabIndex: -1;
  };
  /** Skip restoring focus on the next close (for example, when closing to navigate to another route). */
  suppressNextFocusRestore: () => void;
}

/**
 * Shared keyboard and focus management for modal dialogs and non-modal popovers:
 * moves focus inside on open, closes on Escape (and optional outside clicks),
 * traps Tab/Shift+Tab in modal mode, and restores focus on close.
 */
export function useDialogFocus({
  open,
  onClose,
  modal = true,
  initialFocusRef,
  returnFocusRef,
  closeOnOutsideClick = !modal,
  outsideClickContainerRef,
  restoreFocus = true,
}: UseDialogFocusOptions): UseDialogFocusResult {
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const skipRestoreRef = useRef(false);
  const onCloseRef = useRef(onClose);
  const restoreFocusRef = useRef(restoreFocus);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    restoreFocusRef.current = restoreFocus;
  }, [restoreFocus]);

  const suppressNextFocusRestore = useCallback(() => {
    skipRestoreRef.current = true;
  }, []);

  useEffect(() => {
    if (!open) return;

    previousFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    skipRestoreRef.current = false;
    const explicitReturnTarget = returnFocusRef?.current ?? null;

    const dialog = dialogRef.current;
    if (dialog) {
      const initialTarget = initialFocusRef?.current ?? getTabbableElements(dialog)[0] ?? dialog;
      initialTarget.focus();
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;

      if (event.key === 'Escape') {
        event.preventDefault();
        onCloseRef.current();
        return;
      }

      if (!modal || event.key !== 'Tab') return;

      const container = dialogRef.current;
      if (!container) return;

      const tabbables = getTabbableElements(container);
      if (tabbables.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }

      const first = tabbables[0];
      const last = tabbables[tabbables.length - 1];
      const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;

      if (!active || !container.contains(active)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }

      if (event.shiftKey) {
        const beforeFirst = active !== first && Boolean(active.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING);
        if (active === first || active === container || beforeFirst) {
          event.preventDefault();
          last.focus();
        }
      } else {
        const afterLast = active !== last && Boolean(last.compareDocumentPosition(active) & Node.DOCUMENT_POSITION_FOLLOWING);
        if (active === last || afterLast) {
          event.preventDefault();
          first.focus();
        }
      }
    };

    const onMouseDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      const boundary = outsideClickContainerRef?.current ?? dialogRef.current;
      if (boundary && !boundary.contains(target)) {
        skipRestoreRef.current = true;
        onCloseRef.current();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    if (closeOnOutsideClick) {
      document.addEventListener('mousedown', onMouseDown);
    }

    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (closeOnOutsideClick) {
        document.removeEventListener('mousedown', onMouseDown);
      }

      const shouldRestore = restoreFocusRef.current && !skipRestoreRef.current;
      skipRestoreRef.current = false;

      if (shouldRestore) {
        const returnTarget = explicitReturnTarget ?? previousFocusRef.current;
        if (returnTarget && returnTarget.isConnected) {
          returnTarget.focus();
        }
      }
      previousFocusRef.current = null;
    };
  }, [open, modal, closeOnOutsideClick, initialFocusRef, returnFocusRef, outsideClickContainerRef]);

  const dialogProps: UseDialogFocusResult['dialogProps'] = modal
    ? { role: 'dialog', 'aria-modal': true, tabIndex: -1 }
    : { role: 'dialog', tabIndex: -1 };

  return { dialogRef, dialogProps, suppressNextFocusRestore };
}

export interface DialogProps extends Omit<HTMLAttributes<HTMLDivElement>, 'role'> {
  open: boolean;
  onClose: () => void;
  modal?: boolean;
  initialFocusRef?: RefObject<HTMLElement | null>;
  returnFocusRef?: RefObject<HTMLElement | null>;
  closeOnOutsideClick?: boolean;
  outsideClickContainerRef?: RefObject<HTMLElement | null>;
  restoreFocus?: boolean;
  children: ReactNode;
}

/**
 * Thin accessible dialog primitive supporting both modal dialogs (aria-modal="true"
 * with Tab trapping) and non-modal popovers (role="dialog" without aria-modal).
 */
export function Dialog({
  open,
  onClose,
  modal = true,
  initialFocusRef,
  returnFocusRef,
  closeOnOutsideClick,
  outsideClickContainerRef,
  restoreFocus,
  children,
  ...rest
}: DialogProps) {
  const { dialogRef, dialogProps } = useDialogFocus({
    open,
    onClose,
    modal,
    initialFocusRef,
    returnFocusRef,
    closeOnOutsideClick,
    outsideClickContainerRef,
    restoreFocus,
  });

  if (!open) return null;

  return (
    <div ref={dialogRef} {...dialogProps} {...rest}>
      {children}
    </div>
  );
}
