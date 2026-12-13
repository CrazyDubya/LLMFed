import type { WorldHistory } from '../api/client';

/** How much past a new world can start with. */
export const HISTORY_CHOICES = [
  { years: 0, label: 'No history: day one of wrestling' },
  { years: 10, label: '10 years of history' },
  { years: 20, label: '20 years of history' },
  { years: 30, label: '30 years of history' },
];

export function isWorldHistory(data: unknown): data is WorldHistory {
  return !!data && typeof data === 'object' && Array.isArray((data as WorldHistory).lineages)
    && Array.isArray((data as WorldHistory).legends);
}
