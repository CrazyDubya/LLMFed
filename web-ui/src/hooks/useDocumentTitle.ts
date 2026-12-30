import { useEffect, useRef } from 'react';

export const APP_TITLE = 'LLMFed';

/** Joins non-empty title segments with " - " and appends the application name. */
export function formatDocumentTitle(
  segments: ReadonlyArray<string | null | undefined>,
): string {
  const parts = segments
    .map(segment => segment?.trim() ?? '')
    .filter(segment => segment.length > 0 && segment !== APP_TITLE);
  return [...parts, APP_TITLE].join(' - ');
}

/** Keeps document.title in sync with the active screen and restores LLMFed on unmount. */
export function useDocumentTitle(...segments: ReadonlyArray<string | null | undefined>): void {
  const title = formatDocumentTitle(segments);
  const appliedTitleRef = useRef(title);

  useEffect(() => {
    appliedTitleRef.current = title;
    document.title = title;
  }, [title]);

  useEffect(() => {
    return () => {
      if (document.title === appliedTitleRef.current) {
        document.title = APP_TITLE;
      }
    };
  }, []);
}
