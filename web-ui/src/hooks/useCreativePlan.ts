import { useCallback, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type FederationVision, type VisionUpdateInput } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

/**
 * The promoter's creative plan (booking vision).
 * Loads only while `enabled`, and again whenever `dayKey` (the world's current date) changes.
 */
export function useCreativePlan(
  federationId: string | null | undefined,
  dayKey: string | null | undefined,
  enabled = true,
) {
  const queryClient = useQueryClient();
  const [actionError, setActionError] = useState('');
  const [saving, setSaving] = useState(false);

  const queryKey = useMemo(
    () => ['federation-vision', federationId ?? null, dayKey ?? null] as const,
    [federationId, dayKey],
  );

  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => api.getFederationVision(federationId as string, signal),
    enabled: Boolean(federationId) && enabled,
    ...DAY_QUERY_OPTIONS,
  });

  const reload = useCallback(() => {
    setActionError('');
    void query.refetch();
  }, [query]);

  const run = useCallback(async (call: () => Promise<FederationVision>): Promise<boolean> => {
    setSaving(true);
    try {
      const next = await call();
      queryClient.setQueryData(queryKey, next);
      setActionError('');
      return true;
    } catch (err) {
      setActionError(getErrorMessage(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [queryClient, queryKey]);

  const save = useCallback((changes: VisionUpdateInput) => {
    if (!federationId) return Promise.resolve(false);
    return run(() => api.updateFederationVision(federationId, changes));
  }, [federationId, run]);

  const regenerate = useCallback(() => {
    if (!federationId) return Promise.resolve(false);
    return run(() => api.regenerateFederationVision(federationId));
  }, [federationId, run]);

  const data = query.data ?? null;
  const error = actionError || (query.isError ? getErrorMessage(query.error) : '');

  return { data, error, saving, reload, save, regenerate };
}
