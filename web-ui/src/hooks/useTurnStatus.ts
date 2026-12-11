import { useEffect, useState } from 'react';
import { api, type TurnStatus } from '../api/client';

/**
 * Who may move the day on in this world, read again each new day. A failed
 * read leaves the turn unknown, which callers treat as a solo world.
 */
export function useTurnStatus(worldId: string | null | undefined, dayKey?: string) {
  const [turn, setTurn] = useState<TurnStatus | null>(null);

  useEffect(() => {
    if (!worldId) return;
    const controller = new AbortController();
    api.getTurn(worldId, controller.signal)
      .then(next => { if (!controller.signal.aborted && next && typeof next.shared === 'boolean') setTurn(next); })
      .catch(() => { /* the Shared World panel shows the error */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  return { turn, setTurn };
}
