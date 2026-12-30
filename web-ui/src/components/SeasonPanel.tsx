import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type SeasonAward, type SeasonView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface SeasonPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the season is read again. */
  dayKey?: string | null;
}

function isSeason(data: unknown): data is SeasonView {
  return !!data && typeof data === 'object' && Array.isArray((data as SeasonView).awards)
    && Array.isArray((data as SeasonView).calendar);
}

function Award({ award, busy, onVote }: { award: SeasonAward; busy: boolean; onVote: (nomineeId: string) => void }) {
  if (award.status === 'awarded') {
    const row = award.winner_id && award.tally ? award.tally[award.winner_id] : null;
    return (
      <li className="text-xs">
        <span className="text-gray-400">{award.name}:</span>{' '}
        <span className="text-amber-300 font-semibold">{award.winner_label}</span>
        {row && (
          <span className="text-gray-500"> (writers {row.writers}, fans {row.fans}, people {row.people})</span>
        )}
      </li>
    );
  }
  return (
    <li className="space-y-1">
      <p className="text-xs text-gray-300 font-semibold">{award.name}</p>
      <div className="flex flex-wrap gap-1" role="group" aria-label={`Vote for ${award.name}`}>
        {award.nominees.map(n => (
          <button key={n.id} type="button" disabled={busy} aria-pressed={award.your_vote === n.id}
            title={n.detail ?? undefined} onClick={() => onVote(n.id)}
            className={`px-2 py-0.5 rounded text-[11px] border ${award.your_vote === n.id
              ? 'border-amber-500 text-amber-200' : 'border-gray-700 text-gray-300 hover:border-gray-500'}`}>
            {n.label}
          </button>
        ))}
      </div>
    </li>
  );
}

/** The year: what's coming, the awards to vote on, your challenges and the trophy case. */
export default function SeasonPanel({ worldId, dayKey }: SeasonPanelProps) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['season', worldId, dayKey ?? null] as const;
  const { data: season = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getSeason(worldId, signal);
      return isSeason(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!season) return null;

  const act = async (fn: () => Promise<SeasonView | void>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const next = await fn();
      const updated = next && isSeason(next) ? next : await api.getSeason(worldId);
      queryClient.setQueryData<SeasonView | null>(queryKey, isSeason(updated) ? updated : null);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const upcoming = season.calendar.filter(c => !c.past).slice(0, 5);
  const voting = season.awards.some(a => a.voting_open);
  const ch = season.challenges;
  const open = ch ? ch.catalogue.filter(c => !c.taken) : [];
  const last = season.past_years[0];

  return (
    <section className="bg-inset border border-gray-800 rounded-lg p-4 space-y-3" aria-labelledby="season-title">
      <SectionHeading as="h2" variant="panel" id="season-title" className="text-sm font-bold text-gray-200">The {season.year} season</SectionHeading>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {upcoming.length > 0 && (
        <div>
          <p className="text-xs text-gray-400 mb-1">Coming up</p>
          <ul className="text-xs text-gray-300 space-y-0.5">
            {upcoming.map(c => (
              <li key={`${c.date}-${c.label}`}>
                <span className="text-gray-500">{c.date}</span> {c.label}
              </li>
            ))}
          </ul>
        </div>
      )}

      {season.awards.length > 0 && (
        <div>
          <p className="text-xs text-gray-400 mb-1">
            {voting ? 'Awards: vote for your pick. Writers, fans and everyone here count the same.' : 'Awards'}
          </p>
          <ul className="space-y-2">
            {season.awards.map(a => (
              <Award key={a.award_id} award={a} busy={busy}
                onVote={id => act(() => api.voteForAward(worldId, a.award_id, id))} />
            ))}
          </ul>
        </div>
      )}

      {ch && (
        <div className="space-y-1">
          <p className="text-xs text-gray-400">Your challenges ({ch.picks_left} of 3 left to pick this year)</p>
          <ul className="space-y-1">
            {ch.mine.map(c => (
              <li key={c.challenge_id} className="flex items-center justify-between gap-2 text-xs">
                <span className={c.status === 'completed' ? 'text-amber-300' : c.status === 'missed'
                  ? 'text-gray-500 line-through' : 'text-gray-200'}>
                  {c.title}
                  {c.status === 'active' && c.target > 1 && (
                    <span className="text-gray-500"> {c.progress.toLocaleString()} of {c.target.toLocaleString()}</span>
                  )}
                  {c.status === 'completed' && ' (trophy won)'}
                </span>
                {c.status === 'active' && (
                  <button type="button" disabled={busy} aria-label={`Drop ${c.title}`}
                    onClick={() => act(() => api.dropChallenge(worldId, c.challenge_id))}
                    className="text-[11px] text-gray-500 hover:text-gray-300">Drop</button>
                )}
              </li>
            ))}
          </ul>
          {ch.picks_left > 0 && open.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {open.map(c => (
                <button key={c.key} type="button" disabled={busy} title={c.detail}
                  onClick={() => act(() => api.pickChallenge(worldId, c.key))}
                  className="px-2 py-0.5 rounded text-[11px] border border-gray-700 text-gray-300 hover:border-gray-500">
                  {c.title}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {season.trophies.length > 0 && (
        <div>
          <p className="text-xs text-gray-400 mb-1">Trophy case</p>
          <ul className="text-xs text-amber-200 space-y-0.5">
            {season.trophies.map((t, i) => <li key={i}>{t.year}: {t.title}</li>)}
          </ul>
        </div>
      )}

      {last && (
        <div>
          <p className="text-xs text-gray-400 mb-1">Last season ({last.year})</p>
          <p className="text-xs text-gray-300">
            {last.shows} shows{last.average_rating !== null ? ` at ${last.average_rating} stars on average` : ''},{' '}
            {last.fans.toLocaleString()} fans, {last.title_changes} title changes.
            {last.hall_of_fame.length > 0 && ` Hall of Fame: ${last.hall_of_fame.join(', ')}.`}
          </p>
          {last.winners.length > 0 && (
            <ul className="text-[11px] text-gray-400 list-disc ml-4">
              {last.winners.map(w => <li key={w}>{w}</li>)}
            </ul>
          )}
        </div>
      )}

      {season.hall_of_fame.length > 0 && (
        <p className="text-[11px] text-gray-500">
          Hall of Fame: {season.hall_of_fame.map(h => h.name).join(', ')}
        </p>
      )}
    </section>
  );
}
