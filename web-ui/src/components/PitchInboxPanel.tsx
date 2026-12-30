import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type PitchInboxItem } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { careerLabel } from '../utils/career';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface PitchInboxPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the inbox is read again. */
  dayKey?: string | null;
}

/** Character pitches from wrestler players on your roster, waiting for your call. */
export default function PitchInboxPanel({ worldId, dayKey }: PitchInboxPanelProps) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['pitch-inbox', worldId, dayKey ?? null] as const;
  const { data: pitches = [] } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getPitchInbox(worldId, signal);
      return Array.isArray(data?.pitches) ? data.pitches : [];
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (pitches.length === 0 && !error) return null;

  async function decide(id: string, approve: boolean) {
    setBusy(true);
    setError('');
    try {
      const data = await api.decidePitch(worldId, id, approve);
      queryClient.setQueryData<PitchInboxItem[]>(queryKey, Array.isArray(data?.pitches) ? data.pitches : []);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="pitch-inbox" className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3">
      <SectionHeading as="h2" variant="panel" id="pitch-inbox" className="text-white font-medium">Character pitches</SectionHeading>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      <ul className="space-y-3">
        {pitches.map(p => (
          <li key={p.id} className="rounded bg-surface p-3 space-y-1">
            <p className="text-xs text-gray-300">
              <span className="text-amber-300 font-semibold">{p.wrestler_name}</span> wants to become{' '}
              <span className="text-white">{p.gimmick_name}</span> ({careerLabel(p.archetype)}, {p.alignment})
            </p>
            <p className="text-xs text-gray-400">{p.pitch}</p>
            <div className="flex gap-2">
              <button type="button" disabled={busy} onClick={() => void decide(p.id, true)}
                className="px-2 py-1 rounded text-xs border border-amber-600 text-amber-200 disabled:opacity-50">
                Approve {p.gimmick_name}
              </button>
              <button type="button" disabled={busy} onClick={() => void decide(p.id, false)}
                className="px-2 py-1 rounded text-xs border border-gray-700 text-gray-300 disabled:opacity-50">
                Turn down
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
