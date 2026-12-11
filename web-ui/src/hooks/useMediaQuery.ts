import { useEffect, useState } from 'react';

/**
 * Whether a CSS media query matches, kept up to date as the window resizes.
 * Where matchMedia is missing (tests, very old browsers) it answers
 * `fallback`.
 */
export function useMediaQuery(query: string, fallback = true): boolean {
  const read = () => (typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia(query).matches
    : fallback);
  const [matches, setMatches] = useState(read);

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const list = window.matchMedia(query);
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener('change', onChange);
    return () => list.removeEventListener('change', onChange);
  }, [query]);

  return matches;
}
