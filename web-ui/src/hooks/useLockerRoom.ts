import { useCallback, useEffect, useState } from 'react';
import { api, type FederationIntents, type IntentDecision } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/**
 * The promoter's Locker Room inbox: wrestlers' requests to the booker.
 * Reloads whenever `dayKey` (the world's current date) changes, and after a decision.
 */
export function useLockerRoom(federationId: string | null | undefined, dayKey: string | null | undefined) {
  const [data, setData] = useState<FederationIntents | null>(null);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!federationId) return;
    const controller = new AbortController();
    api.getFederationIntents(federationId, undefined, controller.signal)
      .then(next => {
        if (controller.signal.aborted) return;
        setData(next);
        setError('');
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(getErrorMessage(err));
      });
    return () => controller.abort();
  }, [federationId, dayKey, version]);

  const reload = useCallback(() => setVersion(v => v + 1), []);

  const resolve = useCallback(async (intentId: string, decision: IntentDecision, note?: string) => {
    setBusyId(intentId);
    try {
      await api.resolveIntent(intentId, decision, note);
      setError('');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusyId(null);
      reload();
    }
  }, [reload]);

  return { data, error, busyId, reload, resolve };
}
