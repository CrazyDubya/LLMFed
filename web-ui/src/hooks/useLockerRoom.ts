import { useCallback, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, type IntentDecision } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

/**
 * The promoter's Locker Room inbox: wrestlers' requests to the booker.
 * Reloads whenever `dayKey` (the world's current date) changes, and after a decision.
 */
export function useLockerRoom(federationId: string | null | undefined, dayKey: string | null | undefined) {
  const [actionError, setActionError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ['federation-intents', federationId ?? null, dayKey ?? null],
    queryFn: ({ signal }) => api.getFederationIntents(federationId as string, undefined, signal),
    enabled: Boolean(federationId),
    ...DAY_QUERY_OPTIONS,
  });

  const { refetch } = query;

  const reload = useCallback(() => {
    setActionError('');
    void refetch();
  }, [refetch]);

  const resolve = useCallback(async (intentId: string, decision: IntentDecision, note?: string) => {
    setBusyId(intentId);
    try {
      await api.resolveIntent(intentId, decision, note);
      setActionError('');
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setBusyId(null);
      void refetch();
    }
  }, [refetch]);

  const data = query.data ?? null;
  const error = actionError || (query.isError ? getErrorMessage(query.error) : '');

  return { data, error, busyId, reload, resolve };
}
