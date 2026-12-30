import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type ContractRenewal } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { RENEWAL_STATUS_LABELS, money } from './RenewalsPanel';
import { Button } from './ui';

/**
 * A wrestler's own contract talks: the federation's offer, and accept,
 * counter or walk. Shows nothing until talks have opened. Reloads when
 * `dayKey` changes.
 */
export default function ContractTalksPanel({ wrestlerId, dayKey }: { wrestlerId: string; dayKey?: string | null }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [counter, setCounter] = useState('');

  const queryKey = ['wrestler-renewal', wrestlerId, dayKey ?? null] as const;
  // A failed load shows nothing: the panel only matters while talks are on,
  // and the dashboard already reports when the wrestler's data can't load.
  const { data: renewal = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const res = await api.getWrestlerRenewal(wrestlerId, signal);
      return res.renewal ?? null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  async function act(run: () => Promise<ContractRenewal>) {
    setBusy(true);
    try {
      queryClient.setQueryData<ContractRenewal | null>(queryKey, await run());
      setError('');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!renewal && !error) return null;
  const amount = Number(counter);

  return (
    <section aria-label="Contract talks" className="bg-panel rounded-lg border border-gray-800 p-4">
      <SectionHeading as="h2" variant="panel" className="text-white font-medium">Contract talks</SectionHeading>
      {error && <p role="alert" className="mt-2 text-sm text-red-400">{error}</p>}
      {renewal && (
        <>
          <p className="mt-1 text-sm text-gray-300">
            Your deal with {renewal.federation_name} ends {renewal.deadline}. You earn {money(renewal.current_salary)} now.
          </p>
          <p className="mt-1 text-xs text-gray-400">{RENEWAL_STATUS_LABELS[renewal.status]}</p>
          {renewal.status === 'offered' && renewal.offer_salary != null && (
            <p className="mt-2 text-sm text-white">
              They offer {money(renewal.offer_salary)} for {renewal.length_weeks} weeks.
            </p>
          )}
          {renewal.status === 'countered' && (
            <p className="mt-2 text-sm text-gray-300">You asked for {money(renewal.counter_salary)}. Waiting on your promoter.</p>
          )}
          {renewal.agent_line && (
            <p className="mt-1 text-xs italic text-gray-300">Your agent: &ldquo;{renewal.agent_line}&rdquo;</p>
          )}
          {renewal.outcome && <p className="mt-1 text-xs text-amber-300">{renewal.outcome}</p>}
          {renewal.status === 'offered' && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button
                variant="success"
                size="xs"
                disabled={busy}
                onClick={() => { void act(() => api.answerRenewal(renewal.id, 'accept')); }}
              >
                Accept
              </Button>
              <label className="text-xs text-gray-400" htmlFor="renewal-counter">Ask for per week</label>
              <input
                id="renewal-counter"
                type="number"
                min={500}
                step={50}
                value={counter}
                onChange={e => setCounter(e.target.value)}
                className="w-28 rounded border border-gray-700 bg-black px-2 py-1 text-white"
              />
              <button
                type="button"
                disabled={busy || !(amount >= 500)}
                onClick={() => { void act(() => api.counterRenewal(renewal.id, amount)); }}
                className="rounded border border-amber-800 px-3 py-1.5 text-xs text-amber-300 hover:bg-amber-950 disabled:opacity-50"
              >
                Counter
              </button>
            </div>
          )}
          {['open', 'offered', 'countered'].includes(renewal.status) && (
            <button
              type="button"
              disabled={busy}
              onClick={() => { void act(() => api.answerRenewal(renewal.id, 'walk')); }}
              className="mt-3 rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:bg-gray-900 disabled:opacity-50"
            >
              Walk when it ends
            </button>
          )}
        </>
      )}
    </section>
  );
}
