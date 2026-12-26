import { useEffect, useState } from 'react';
import { api, type TurnStatus } from '../api/client';
import { useRealtimeOptional } from '../context/RealtimeContext';

/**
 * Who may move the day on in this world, read again each new day and patched
 * in place whenever a turn_state_delta arrives over the world WebSocket.
 */
export function useTurnStatus(worldId: string | null | undefined, dayKey?: string) {
  const realtime = useRealtimeOptional();
  const [localTurn, setLocalTurn] = useState<TurnStatus | null>(null);
  const syncNonce = worldId ? (realtime?.syncNonceByWorld[worldId] ?? 0) : 0;
  const setTurnForWorld = realtime?.setTurnForWorld;

  useEffect(() => {
    if (!worldId) return;
    const controller = new AbortController();
    api.getTurn(worldId, controller.signal)
      .then(next => {
        if (!controller.signal.aborted && next && typeof next.shared === 'boolean') {
          setLocalTurn(next);
          setTurnForWorld?.(worldId, next);
        }
      })
      .catch(() => { /* the Shared World panel shows the error */ });
    return () => controller.abort();
  }, [worldId, dayKey, syncNonce, setTurnForWorld]);

  const turn = (worldId && realtime?.turnByWorld[worldId]) || localTurn;
  const setTurn = (next: TurnStatus | null) => {
    setLocalTurn(next);
    if (worldId && next) setTurnForWorld?.(worldId, next);
  };

  return { turn, setTurn };
}
