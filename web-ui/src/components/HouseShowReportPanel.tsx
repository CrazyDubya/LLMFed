import type { HouseShowReport } from '../api/client';
import { SectionHeading } from './ui';

const VERDICT_TONE: Record<string, string> = {
  'worth a TV slot': 'text-green-400',
  solid: 'text-gray-300',
  'needs work': 'text-red-400',
};

/** After a house show: which pairings are ready for TV, and who shook off ring rust. */
export default function HouseShowReportPanel({ report }: { report: HouseShowReport }) {
  const { pairings, rust_shaken_off: rust, region } = report;
  return (
    <section aria-label="House show report" className="mt-4 text-left">
      <SectionHeading as="h3" variant="panel" className="mb-2 text-sm font-bold text-amber-400">
        House show report{region ? ` (${region})` : ''}
      </SectionHeading>
      {pairings.length > 0 ? (
        <ul className="space-y-1 text-sm">
          {pairings.map(p => (
            <li key={p.match_id} data-testid="house-pairing" className="flex flex-wrap justify-between gap-2">
              <span className="text-white">{p.wrestlers.join(' vs ')}</span>
              <span className={VERDICT_TONE[p.verdict] ?? 'text-gray-400'}>
                {p.rating != null ? `${p.rating.toFixed(1)}: ` : ''}{p.verdict}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-gray-400">No matches on this card.</p>
      )}
      {rust.length > 0 && (
        <p data-testid="house-rust" className="mt-2 text-sm text-gray-300">
          Shook off ring rust: {rust.join(', ')}
        </p>
      )}
    </section>
  );
}
