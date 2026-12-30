import { useEffect, useState } from 'react';
import { api, type MerchReport } from '../api/client';
import { formatDollars } from '../utils/currency';
import { getErrorMessage } from '../utils/errors';
import WrestlerLink from './WrestlerLink';

const percent = (n: number) => `${Math.round(n * 100)}%`;

/** Who sells the merch, what each one is paid from it, and who'll ask for more at renewal. */
export default function MerchPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [report, setReport] = useState<MerchReport | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getMerch(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted) { setReport(data); setError(''); } })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (error) return <p role="alert" className="text-sm text-red-400">{error}</p>;
  if (!report) return <p className="text-sm text-gray-500">Counting the merch…</p>;

  return (
    <section aria-labelledby="merch-heading" className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3">
      <div>
        <h2 id="merch-heading" className="heading-display font-semibold text-white">Merch</h2>
        <p className="text-sm text-gray-400">
          This month: {formatDollars(report.this_month.revenue)} sold, {formatDollars(report.this_month.paid_to_talent)} paid to talent.
        </p>
      </div>
      {report.top_sellers.length === 0 ? (
        <p className="text-sm text-gray-500">No merch sold in the last three months yet.</p>
      ) : (
        <table className="w-full text-sm">
          <caption className="text-left text-xs text-gray-500 pb-1">
            Top sellers, last three months. The top three each month get a morale lift; the top five ask for more at renewal.
          </caption>
          <thead className="text-xs text-gray-400">
            <tr>
              <th className="text-left p-1">#</th>
              <th className="text-left p-1">Wrestler</th>
              <th className="text-right p-1">Sold</th>
              <th className="text-right p-1">Share</th>
              <th className="text-right p-1">Their cut</th>
            </tr>
          </thead>
          <tbody>
            {report.top_sellers.map(s => {
              const bonus = report.renewal_bonus[String(s.rank)];
              return (
                <tr key={s.wrestler_id} className="border-t border-gray-800">
                  <td className="p-1 text-gray-400">{s.rank}</td>
                  <td className="p-1 text-white">
                    <WrestlerLink id={s.wrestler_id} name={s.wrestler} />
                    {bonus ? <span className="ml-2 text-xs text-amber-300">asks +{percent(bonus)} at renewal</span> : null}
                  </td>
                  <td className="p-1 text-right">{formatDollars(s.revenue)}</td>
                  <td className="p-1 text-right text-gray-400">{percent(s.share)}</td>
                  <td className="p-1 text-right text-gray-400">{formatDollars(s.cut)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
