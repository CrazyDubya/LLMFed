import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type ContractClause, type ContractRenewal, type RenewalStatus } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { Skeleton } from './ui';

export const RENEWAL_STATUS_LABELS: Record<RenewalStatus, string> = {
  open: 'Waiting on your offer',
  offered: 'Offer made',
  countered: 'Counter-offer',
  signed: 'Re-signed',
  walked: 'Leaving',
  released: 'Released',
  lapsed: 'Ran out',
};

export function money(amount: number | null | undefined): string {
  return amount == null ? '' : `$${Math.round(amount).toLocaleString('en-US')}/week`;
}

// Each clause makes the wrestler take less money to sign: how much depends on what drives them (game_service.drive_service).
const CLAUSES: [ContractClause, string][] = [
  ['creative_control', 'Creative control'],
  ['title_guarantee', 'Title match within 90 days'],
  ['no_trade', 'No trades'],
];

/**
 * Contract renewals for a promoter: wrestlers whose deals end soon, what they
 * ask to stay, and the promoter's offers. Reloads when `dayKey` changes.
 */
export default function RenewalsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const queryClient = useQueryClient();
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [offers, setOffers] = useState<Record<string, string>>({});
  const [clauses, setClauses] = useState<Record<string, ContractClause[]>>({});

  const queryKey = ['federation-renewals', federationId, dayKey ?? null] as const;
  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => (await api.getFederationRenewals(federationId, signal))?.renewals ?? null,
    ...DAY_QUERY_OPTIONS,
  });

  const rows = query.data ?? null;
  const error = actionError || (query.isError ? getErrorMessage(query.error) : '');

  async function act(row: ContractRenewal, run: () => Promise<ContractRenewal>) {
    setBusy(row.id);
    try {
      const updated = await run();
      queryClient.setQueryData<ContractRenewal[]>(queryKey, prev => (prev ?? []).map(r => (r.id === updated.id ? updated : r)));
      setActionError('');
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  const open = (rows ?? []).filter(r => ['open', 'offered', 'countered'].includes(r.status));
  const closed = (rows ?? []).filter(r => !['open', 'offered', 'countered'].includes(r.status)).slice(0, 5);

  return (
    <section aria-label="Contract renewals" className="bg-panel rounded-lg border border-gray-800 p-4 mb-4">
      <h2 className="font-semibold text-white">Contract renewals</h2>
      <p className="mt-1 text-xs text-gray-500">
        Talks open eight weeks before a deal ends. Anyone without a new deal when it ends becomes a free agent.
      </p>
      {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
      {!rows && !error && <Skeleton lines={2} className="mt-3" label="Loading contracts" />}
      {rows && open.length === 0 && <p className="mt-3 text-sm text-gray-500">No deals are up for renewal.</p>}
      {open.length > 0 && (
        <ul className="mt-3 space-y-3">
          {open.map(row => {
            const value = offers[row.id] ?? String(row.ask_salary);
            const amount = Number(value);
            return (
              <li key={row.id} className="rounded border border-gray-800 p-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-white font-medium">{row.wrestler_name}</span>
                  <span className="text-xs text-gray-400">Deal ends {row.deadline}</span>
                </div>
                <p className="mt-1 text-gray-300">
                  Asks {money(row.ask_salary)} (now {money(row.current_salary)}).
                  {row.status === 'open' && row.offers_left > 0 && ` ${row.offers_left} offer(s) before they walk.`}
                </p>
                {row.market_value && (
                  <p className="mt-1 text-xs text-gray-400" data-testid="renewal-market-value">
                    Market value {row.market_value.index}/100 ({row.market_value.band})
                  </p>
                )}
                {row.drive && (
                  <p className="mt-1 text-xs text-gray-400" data-testid="renewal-drive">
                    Driven by: <span className="text-gray-200">{row.drive.label}</span>. {row.drive.reads}
                  </p>
                )}
                {row.rival_bid && (
                  <p className="mt-1 text-xs text-red-300">
                    Another federation has made them an offer for when this deal ends. Sign them first to keep them.
                  </p>
                )}
                {row.agent_line && (
                  <p className="mt-1 text-xs italic text-gray-300">Their agent: &ldquo;{row.agent_line}&rdquo;</p>
                )}
                {row.outcome && <p className="mt-1 text-xs text-amber-300">{row.outcome}</p>}
                {row.status === 'offered' && (
                  <p className="mt-1 text-xs text-gray-400">You offered {money(row.offer_salary)}. Waiting on their answer.</p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {row.status === 'countered' && row.counter_salary != null && (
                    <button
                      type="button"
                      disabled={busy === row.id}
                      onClick={() => { void act(row, () => api.answerRenewal(row.id, 'accept-counter')); }}
                      className="rounded bg-green-700 px-3 py-1.5 text-xs text-white hover:bg-green-600 disabled:opacity-50"
                    >
                      Sign at {money(row.counter_salary)}
                    </button>
                  )}
                  {row.status !== 'offered' && (
                    <>
                      <label className="text-xs text-gray-400" htmlFor={`offer-${row.id}`}>Offer per week</label>
                      <input
                        id={`offer-${row.id}`}
                        type="number"
                        min={500}
                        step={50}
                        value={value}
                        onChange={e => setOffers(prev => ({ ...prev, [row.id]: e.target.value }))}
                        className="w-28 rounded border border-gray-700 bg-black px-2 py-1 text-white"
                      />
                      <fieldset className="flex flex-wrap gap-2 text-xs text-gray-400">
                        <legend className="sr-only">Clauses</legend>
                        {CLAUSES.map(([key, label]) => (
                          <label key={key} className="flex items-center gap-1">
                            <input type="checkbox" checked={(clauses[row.id] ?? []).includes(key)}
                              onChange={e => setClauses(prev => {
                                const now = prev[row.id] ?? [];
                                return { ...prev, [row.id]: e.target.checked ? [...now, key] : now.filter(k => k !== key) };
                              })} />
                            {label}{row.drive && ` (−${row.drive.clauses[key]}%)`}
                          </label>
                        ))}
                      </fieldset>
                      <button
                        type="button"
                        disabled={busy === row.id || !(amount >= 500)}
                        onClick={() => { void act(row, () => (clauses[row.id]?.length
                          ? api.offerRenewal(row.id, amount, undefined, clauses[row.id])
                          : api.offerRenewal(row.id, amount))); }}
                        className="rounded border border-amber-800 px-3 py-1.5 text-xs text-amber-300 hover:bg-amber-950 disabled:opacity-50"
                      >
                        Offer a year
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    disabled={busy === row.id}
                    onClick={() => { void act(row, () => api.answerRenewal(row.id, 'release')); }}
                    className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:bg-gray-900 disabled:opacity-50"
                  >
                    Let them go
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {closed.length > 0 && (
        <ul className="mt-4 space-y-1 text-xs text-gray-400">
          {closed.map(row => (
            <li key={row.id}>
              {row.wrestler_name}: {RENEWAL_STATUS_LABELS[row.status]}
              {row.closed_date && ` on ${row.closed_date}`}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
