import { useEffect, useState } from 'react';
import { api, type SweetSpot } from '../api/client';

interface LengthSweetSpotProps {
  worldId: string;
  wrestlerIds: string[];
  /** The minutes the match is set to run, or null for the usual length. */
  minutes: number | null;
  onUse: (minutes: number | null) => void;
}

/** A suggested length for this pairing, from their stamina and styles, and a click to use it. */
export default function LengthSweetSpot({ worldId, wrestlerIds, minutes, onUse }: LengthSweetSpotProps) {
  const [spot, setSpot] = useState<SweetSpot | null>(null);
  const key = wrestlerIds.join(',');

  useEffect(() => {
    const controller = new AbortController();
    const ids = key.split(',').filter(Boolean);
    if (ids.length < 2) return () => controller.abort();
    api.getSweetSpot(worldId, ids, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && typeof data.minutes === 'number') setSpot(data); })
      .catch(() => { /* booking works without the suggestion */ });
    return () => controller.abort();
  }, [worldId, key]);

  if (!spot || wrestlerIds.length < 2) return null;
  const using = minutes === spot.minutes;
  return (
    <div className="text-xs text-gray-400 flex flex-wrap items-center gap-2" data-testid="length-sweet-spot">
      <span>
        Sweet spot: about {spot.minutes} minutes{spot.reasons.length > 0 ? ` (${spot.reasons.join(', ')})` : ''}.
      </span>
      <button type="button" onClick={() => onUse(using ? null : spot.minutes)}
        className="px-2 py-0.5 rounded border border-gray-700 text-gray-200 hover:border-amber-500">
        {using ? `Booking for ${spot.minutes} min` : `Book it for ${spot.minutes} min`}
      </button>
    </div>
  );
}
