import { useCallback, useMemo, type SetStateAction } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type TurnStatus } from '../api/client';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

/**
 * Who may move the day on in this world, read again each new day. A failed
 * read leaves the turn unknown, which callers treat as a solo world.
 */
export function useTurnStatus(worldId: string | null | undefined, dayKey?: string) {
  const queryClient = useQueryClient();
  const queryKey = useMemo(
    () => ['turn-status', worldId ?? null, dayKey ?? null] as const,
    [worldId, dayKey],
  );

  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const next = await api.getTurn(worldId as string, signal);
      return next && typeof next.shared === 'boolean' ? next : null;
    },
    enabled: Boolean(worldId),
    ...DAY_QUERY_OPTIONS,
  });

  const setTurn = useCallback((next: SetStateAction<TurnStatus | null>) => {
    queryClient.setQueryData<TurnStatus | null>(queryKey, prev => {
      const current = prev ?? null;
      return typeof next === 'function' ? next(current) : next;
    });
  }, [queryClient, queryKey]);

  const turn = query.data ?? null;

  return { turn, setTurn };
}
