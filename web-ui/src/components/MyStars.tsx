import { useEffect, useState } from 'react';
import { api, type MyStars as Rating } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const CHOICES = Array.from({ length: 11 }, (_, i) => i / 2);

/** Your own rating of a match, next to the game's. Asks for it unless it's given (null when you can't rate it). */
export default function MyStars({ matchId, given, onRated }: {
  matchId: string; given?: Rating | null; onRated?: (rating: Rating) => void;
}) {
  const [rating, setRating] = useState<Rating | null>(given ?? null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (given !== undefined) {
      setRating(given);
      return;
    }
    const controller = new AbortController();
    api.getMyStars(matchId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data?.match_id) setRating(data); })
      .catch(() => { /* not a match you can rate */ });
    return () => controller.abort();
  }, [matchId, given]);

  if (!rating) return null;
  const give = async (value: string) => {
    setError('');
    try {
      const rated = await api.rateMatch(matchId, value === '' ? null : Number(value));
      setRating(rated);
      onRated?.(rated);
    } catch (e) {
      setError(getErrorMessage(e));
    }
  };
  const { yours, game } = rating;
  const apart = yours !== null && game !== null ? Math.round((yours - game) * 100) / 100 : null;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-gray-400">
      <label>Your stars{' '}
        <select value={yours ?? ''} onChange={e => void give(e.target.value)}
          className="rounded border border-gray-700 bg-surface p-1 text-gray-200">
          <option value="">Not rated</option>
          {CHOICES.map(n => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      {apart !== null && <span>{Math.abs(apart) < 0.5 ? 'You and the game agree.' : `${Math.abs(apart)} ${apart > 0 ? 'more' : 'less'} than the game gave it.`}</span>}
      {rating.average !== null && <span>{rating.raters} of you average {rating.average}.</span>}
      {error && <span role="alert" className="text-red-400">{error}</span>}
    </div>
  );
}
