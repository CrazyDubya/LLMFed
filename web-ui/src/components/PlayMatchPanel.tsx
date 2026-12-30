import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type PlayMatchView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface PlayMatchPanelProps {
  worldId: string;
  wrestlerId: string;
  /** Changes when the day moves on, so the next match is read again. */
  dayKey?: string | null;
}

const box = 'rounded bg-surface p-3 space-y-2';
const button = 'px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50 text-left';

function isView(value: unknown): value is PlayMatchView {
  return !!value && typeof value === 'object' && 'match' in (value as PlayMatchView);
}

function signed(n: number): string {
  return n > 0 ? `+${n}` : `${n}`;
}

/** Call the big moments of your next booked match before the show runs it. */
export default function PlayMatchPanel({ worldId, wrestlerId, dayKey }: PlayMatchPanelProps) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['play-match', worldId, wrestlerId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getPlayMatch(worldId, wrestlerId, signal);
      return isView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view || !view.match) return null;
  const match = view.match;

  async function makeCall(key: string) {
    setBusy(true);
    setError('');
    try {
      const next = await api.callMatchBeat(worldId, wrestlerId, match.id, key);
      if (isView(next)) queryClient.setQueryData<PlayMatchView | null>(queryKey, next);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const beats = view.beats ?? [];
  const versus = match.opponents.length ? `vs ${match.opponents.join(', ')}` : 'your match';

  return (
    <section aria-labelledby="play-match" className="mt-6 border-t border-gray-800 pt-5 space-y-3">
      <SectionHeading as="h2" variant="panel" id="play-match" className="text-white font-medium">Call your match</SectionHeading>
      <p className="text-xs text-gray-400">
        {versus} at {match.show}, {match.date}{match.stipulation ? ` (${match.stipulation})` : ''}.
        Your calls tilt the odds and the crowd when the show runs it. A call can't be taken back.
      </p>
      {view.with && (
        <p className="text-xs text-amber-300">
          {view.with.name} is a player too, and has picked {view.with.picked} of {view.beats_total ?? 5}. Picks are sealed until
          you've both made one, then they play off each other. You can pick ahead.
        </p>
      )}
      {view.partner && (
        <p className="text-xs text-amber-300">
          You and {view.partner} split the calls: whoever didn't make the last one makes the next.
        </p>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {beats.length > 0 && (
        <ol className="space-y-1" aria-label="Your calls so far">
          {beats.map(b => (
            <li key={b.beat} className="text-xs text-gray-300">
              <span className="text-gray-500">{b.title}:</span> {b.by ? `${b.by}: ` : ''}{b.label}.{' '}
              <span className={b.success === false ? 'text-red-400' : b.success ? 'text-green-400' : 'text-gray-400'}>
                {b.line}
              </span>
              {b.theirs && <span className="block text-gray-500">They picked: {b.theirs}. {b.together}</span>}
            </li>
          ))}
        </ol>
      )}

      {view.next && view.wait_for ? (
        <p className="text-xs text-gray-300">{view.next.title} is {view.wait_for}'s to call.</p>
      ) : view.next ? (
        <div className={box}>
          <p className="text-xs text-gray-500">{view.next.title} ({beats.length + 1} of {view.beats_total ?? 5})</p>
          <p className="text-sm text-white">{view.next.text}</p>
          <div className="flex flex-col gap-1">
            {view.next.calls.map(c => (
              <button key={c.key} type="button" className={button} disabled={busy} onClick={() => void makeCall(c.key)}>
                {c.label}{' '}
                <span className="text-gray-500">· {c.chance === null ? 'safe' : `${c.chance}% to work`}</span>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <p className="text-xs text-gray-300">
          {beats.some(b => b.sealed) ? 'Your picks are all in. Any still sealed at the bell are played on their own. ' : ''}
          Every beat is called. You go in with {signed(view.momentum ?? 0)} momentum, and the crowd moves the
          rating {signed(view.stars ?? 0)} stars.
        </p>
      )}
    </section>
  );
}
