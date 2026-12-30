import type { FormEntry } from '../api/client';

const TONE = { W: 'text-green-400', L: 'text-red-400', D: 'text-gray-400' } as const;
const WORD = { W: 'won', L: 'lost', D: 'drew' } as const;

/** Last results, newest first, as W/L/D letters, with the average stars of those matches. */
export default function FormStrip({ entry }: { entry?: FormEntry }) {
  if (!entry || entry.results.length === 0) return null;
  const label = `Last ${entry.results.length}: ${entry.results.map(r => WORD[r]).join(', ')}`
    + (entry.average != null ? `, average ${entry.average.toFixed(2)} stars` : '');
  return (
    <span className="ml-2 inline-flex items-center gap-0.5 font-mono text-xs" aria-label={label} title={label} data-testid="form-strip">
      {entry.results.map((r, i) => <span key={i} className={TONE[r]} aria-hidden="true">{r}</span>)}
      {entry.average != null && <span className="ml-1 text-gray-500" aria-hidden="true">{entry.average.toFixed(1)}★</span>}
    </span>
  );
}
