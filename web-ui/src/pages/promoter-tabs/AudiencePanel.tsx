import type { FederationAudience } from '../../api/client';

const labels = ['Casual', 'Hardcore', 'Family', 'Smark', 'Lapsed'];
const number = new Intl.NumberFormat();
const money = new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD' });
const score = new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const signedCount = new Intl.NumberFormat(undefined, { signDisplay: 'exceptZero' });
const signedScore = new Intl.NumberFormat(undefined, { signDisplay: 'exceptZero', maximumFractionDigits: 1 });

export default function AudiencePanel({
  data, error, pending, retry, loadOlder,
}: {
  data: FederationAudience | null;
  error?: 'recent' | 'older';
  pending?: 'recent' | 'older';
  retry: () => void;
  loadOlder: () => void;
}) {
  const current = data?.current;
  return (
    <section aria-labelledby="promoter-audience" className="mb-6 rounded-lg border border-gray-800 bg-panel p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 id="promoter-audience" className="heading-display text-lg font-semibold text-white">Audience</h2>
          <p className="mt-1 text-sm text-gray-400">Who follows your promotion and how that changes after each show.</p>
        </div>
        {current && (
          <dl className="flex gap-6 text-sm">
            <div>
              <dt className="text-gray-400">Total fans</dt>
              <dd className="text-xl font-semibold tabular-nums text-white">{number.format(current.total_population)}</dd>
            </div>
            <div>
              <dt className="text-gray-400">Lifetime merch sales</dt>
              <dd className="text-xl font-semibold tabular-nums text-emerald-300">{money.format(current.total_merch_revenue)}</dd>
            </div>
          </dl>
        )}
      </div>

      {error === 'recent' && (
        <div role="alert" className="mt-4 flex flex-wrap items-center gap-3 rounded border border-red-800 bg-red-900/20 p-3 text-sm text-red-300">
          Could not load audience data.
          <button type="button" onClick={retry} className="font-semibold text-red-200 underline">Retry</button>
        </div>
      )}
      {!data && !error && <p role="status" className="mt-4 text-sm text-gray-400">Loading audience…</p>}
      {data && !current && (
        <p className="mt-4 rounded border border-gray-800 bg-surface p-4 text-sm text-gray-300">
          No audience data has been recorded for this promotion.
        </p>
      )}

      {current && (
        <ul aria-label="Current fan mix" className="mt-5 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
          {labels.map(label => {
            const segment = current.segments[label.toLowerCase()];
            if (!segment) return null;
            const share = current.total_population ? 100 * segment.population / current.total_population : 0;
            return (
              <li key={label} className="min-w-0 rounded border border-gray-800 bg-surface p-3">
                <h3 className="text-sm font-medium text-white">{label}</h3>
                <p className="mt-2 flex flex-wrap items-baseline justify-between gap-x-2 text-sm tabular-nums">
                  <span className="font-semibold text-amber-300">{number.format(segment.population)} fans</span>
                  <span className="text-gray-300">{number.format(Math.round(share))}%</span>
                </p>
                <div aria-hidden="true" className="mt-1 h-1 rounded-full bg-gray-800">
                  <div className="h-full rounded-full bg-amber-500" style={{ width: `${share}%` }} />
                </div>
                <p className="mt-2 text-xs tabular-nums text-gray-300">Satisfaction: {score.format(segment.satisfaction)}/100</p>
              </li>
            );
          })}
        </ul>
      )}

      {data && (current || data.shows.length > 0) && (
        <div className="mt-5 border-t border-gray-800 pt-4">
          <h3 className="text-sm font-semibold text-white">Changes by show</h3>
          {data.shows.length === 0 && <p className="mt-2 text-sm text-gray-400">No completed shows yet. Run a show to see how the crowd took it.</p>}
          <ul className="mt-3 space-y-2">
            {data.shows.map(({ id, name, game_date, audience_impact: impact }, index) => (
              <li key={id} className="rounded border border-gray-800 bg-surface text-sm">
                {impact ? (
                  <details open={index === 0}>
                    <summary className="cursor-pointer px-3 py-2 text-gray-400">
                      <span className="ml-1 font-medium text-white">{name}</span>{' '}
                      <time className="ml-2 text-xs" dateTime={game_date}>{game_date}</time>{' '}
                      <span className="ml-2 text-xs text-emerald-300">{money.format(impact.merch_revenue)} merch</span>
                    </summary>
                    <div className="border-t border-gray-800 px-3 py-2">
                      {impact.noticed && (
                        <p className="mb-2 text-xs text-gray-300">
                          {impact.noticed.length > 0
                            ? `The crowd noticed ${impact.noticed.join(', ')}.`
                            : 'Nothing stood out besides the wrestling. Feuds, surprises and gimmick matches move the crowd.'}
                        </p>
                      )}
                      <table className="w-full table-fixed tabular-nums">
                        <thead className="text-xs text-gray-400">
                          <tr>
                            <th scope="col" className="pb-1 text-left font-medium">Segment</th>
                            <th scope="col" className="pb-1 text-right font-medium">Fan change</th>
                            <th scope="col" className="pb-1 text-right font-medium">Satisfaction change</th>
                          </tr>
                        </thead>
                        <tbody className="text-gray-200">
                          {labels.map(label => {
                            const change = impact.segments[label.toLowerCase()];
                            if (!change) return null;
                            return (
                              <tr key={label}>
                                <th scope="row" className="py-0.5 text-left font-normal">{label}</th>
                                <td className="text-right">{signedCount.format(change.population_delta)}</td>
                                <td className="text-right">{signedScore.format(change.satisfaction_delta)} pts</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </details>
                ) : (
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2">
                    <span className="font-medium text-white">{name}</span>
                    <time className="text-xs text-gray-400" dateTime={game_date}>{game_date}</time>
                    <span className="text-xs text-gray-400">Audience change not recorded</span>
                  </div>
                )}
              </li>
            ))}
          </ul>
          {error === 'older' && (
            <p role="alert" className="mt-3 text-sm text-red-300">Could not load older shows.</p>
          )}
          {data.next_cursor && (
            <button
              type="button"
              disabled={!!pending}
              onClick={loadOlder}
              className="mt-3 rounded border border-gray-700 px-3 py-2 text-sm font-semibold text-gray-200 hover:bg-gray-800 disabled:opacity-60"
            >
              {pending === 'older' ? 'Loading older shows…' : error === 'older' ? 'Retry loading older shows' : 'Load older shows'}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
