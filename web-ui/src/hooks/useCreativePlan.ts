import { useCallback, useEffect, useState } from 'react';
import { api, type FederationVision, type VisionUpdateInput } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/**
 * The promoter's creative plan (booking vision).
 * Loads only while `enabled`, and again whenever `dayKey` (the world's current date) changes.
 */
export function useCreativePlan(
  federationId: string | null | undefined,
  dayKey: string | null | undefined,
  enabled = true,
) {
  const [data, setData] = useState<FederationVision | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!federationId || !enabled) return;
    const controller = new AbortController();
    api.getFederationVision(federationId, controller.signal)
      .then(next => {
        if (controller.signal.aborted) return;
        setData(next);
        setError('');
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(getErrorMessage(err));
      });
    return () => controller.abort();
  }, [federationId, dayKey, enabled, version]);

  const reload = useCallback(() => setVersion(v => v + 1), []);

  const run = useCallback(async (call: () => Promise<FederationVision>): Promise<boolean> => {
    setSaving(true);
    try {
      setData(await call());
      setError('');
      return true;
    } catch (err) {
      setError(getErrorMessage(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, []);

  const save = useCallback((changes: VisionUpdateInput) => {
    if (!federationId) return Promise.resolve(false);
    return run(() => api.updateFederationVision(federationId, changes));
  }, [federationId, run]);

  const regenerate = useCallback(() => {
    if (!federationId) return Promise.resolve(false);
    return run(() => api.regenerateFederationVision(federationId));
  }, [federationId, run]);

  return { data, error, saving, reload, save, regenerate };
}
