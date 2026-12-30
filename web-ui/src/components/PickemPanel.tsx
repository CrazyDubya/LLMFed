import { useEffect, useState } from 'react';
import { api, type PickemCard, type PickemHome, type PickemMatch } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface PickemPanelProps {
  worldId: string;
  /** Changes when the day moves on, so shows and scores are read again. */
  dayKey?: string | null;
}

function isHome(data: unknown): data is PickemHome {
  return !!data && typeof data === 'object' && Array.isArray((data as PickemHome).upcoming)
    && Array.isArray((data as PickemHome).leaders);
}

function resultLabel(match: PickemMatch): string | null {
  const pick = match.your_pick;
  if (!pick || !pick.result) return null;
  if (pick.result === 'right') return pick.underdog ? `Called the upset, +${pick.points}` : `Right, +${pick.points}`;
  if (pick.result === 'wrong') return 'Missed';
  return 'No result, no points';
}

/** Call who wins each match on upcoming shows, and see who reads the world best. */
export default function PickemPanel({ worldId, dayKey }: PickemPanelProps) {
  const [home, setHome] = useState<PickemHome | null>(null);
  const [showId, setShowId] = useState<string | null>(null);
  const [card, setCard] = useState<PickemCard | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getPickem(worldId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setHome(isHome(data) ? data : null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setHome(null);
      });
    return () => controller.abort();
  }, [worldId, dayKey]);

  useEffect(() => {
    if (!showId) {
      setCard(null);
      return;
    }
    const controller = new AbortController();
    api.getPickemCard(worldId, showId, controller.signal)
      .then(data => {
        if (!controller.signal.aborted) setCard(data && Array.isArray(data.matches) ? data : null);
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(getErrorMessage(err));
      });
    return () => controller.abort();
  }, [worldId, showId, dayKey]);

  if (!home) return null;

  const pick = async (match: PickemMatch, wrestlerId: string) => {
    if (!card || busy) return;
    setBusy(match.match_id);
    setError('');
    try {
      let updatedCard: PickemCard;
      if (match.your_pick?.wrestler_id === wrestlerId) {
        await api.clearPick(worldId, card.show_id, match.match_id);
        updatedCard = await api.getPickemCard(worldId, card.show_id);
      } else {
        updatedCard = await api.makePick(worldId, card.show_id, match.match_id, wrestlerId);
      }
      setCard(updatedCard);
      const picked = updatedCard.matches.filter(m => m.your_pick !== null).length;
      setHome(current => current && {
        ...current,
        upcoming: current.upcoming.map(s => s.show_id === updatedCard.show_id ? { ...s, picked } : s),
      });
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="bg-inset border border-gray-800 rounded-lg p-4 space-y-3" aria-labelledby="pickem-title">
      <div className="flex items-center justify-between">
        <SectionHeading as="h2" variant="panel" id="pickem-title" className="text-sm font-bold text-gray-200">Pick'em</SectionHeading>
        {home.you && (
          <span className="text-xs text-amber-400">
            You: #{home.you.rank} of {home.players}, {home.you.points} pts
          </span>
        )}
      </div>

      {home.upcoming.length === 0 ? (
        <p className="text-xs text-gray-500">No shows to pick right now. Booked matches show up here before they run.</p>
      ) : (
        <ul className="flex flex-wrap gap-2" aria-label="Shows to pick">
          {home.upcoming.map(s => (
            <li key={s.show_id}>
              <button
                type="button"
                onClick={() => setShowId(showId === s.show_id ? null : s.show_id)}
                aria-pressed={showId === s.show_id}
                className={`px-2 py-1 rounded text-xs border ${showId === s.show_id
                  ? 'border-amber-500 text-amber-300' : 'border-gray-700 text-gray-300 hover:border-gray-500'}`}
              >
                {s.name} · {s.game_date} · {s.you_book_it ? 'yours' : `${s.picked}/${s.matches} picked`}
              </button>
            </li>
          ))}
        </ul>
      )}

      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {card && (
        <div className="space-y-2">
          {card.you_book_it && (
            <p className="text-xs text-gray-400">You book this show, so its finishes are yours, not picks.</p>
          )}
          {!card.you_book_it && card.status === 'open' && (
            <p className="text-xs text-gray-500">
              Tap who wins. Right is {card.points_right} point; calling an underdog is {card.points_underdog}.
            </p>
          )}
          {card.matches.map(match => (
            <div key={match.match_id} className="border border-gray-800 rounded p-2">
              <p className="text-[11px] uppercase tracking-wide text-gray-500 mb-1">
                {match.is_title_match ? 'Title match' : match.match_type.replace(/_/g, ' ')}
                {match.stipulation ? ` · ${match.stipulation}` : ''}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                {match.sides.map((side, i) => (
                  <div key={i} className="flex items-center gap-2">
                    {i > 0 && <span className="text-xs text-gray-500">vs</span>}
                    {side.map(entrant => {
                      const chosen = match.your_pick?.wrestler_id === entrant.wrestler_id;
                      const canPick = match.open && !card.you_book_it;
                      return (
                        <button
                          key={entrant.wrestler_id}
                          type="button"
                          disabled={!canPick || busy === match.match_id}
                          onClick={() => pick(match, entrant.wrestler_id)}
                          aria-pressed={chosen}
                          className={`px-2 py-1 rounded text-xs border disabled:cursor-default ${chosen
                            ? 'border-amber-500 bg-amber-500/10 text-amber-200'
                            : 'border-gray-700 text-gray-200'} ${entrant.won ? 'font-bold' : ''}`}
                        >
                          {entrant.name}
                          {entrant.picks !== null ? ` (${entrant.picks})` : ''}
                          {entrant.won ? ' · won' : ''}
                        </button>
                      );
                    })}
                  </div>
                ))}
              </div>
              {resultLabel(match) && <p className="text-xs text-gray-400 mt-1">{resultLabel(match)}</p>}
            </div>
          ))}
        </div>
      )}

      {home.leaders.length > 0 && (
        <ol className="text-xs space-y-0.5" aria-label="Pick'em leaderboard">
          {home.leaders.slice(0, 5).map(row => (
            <li key={row.rank} className={`flex justify-between ${row.is_you ? 'text-amber-300' : 'text-gray-300'}`}>
              <span>{row.rank}. {row.name}</span>
              <span>{row.points} pts · {row.right}-{row.wrong}{row.upsets ? ` · ${row.upsets} upsets` : ''}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
