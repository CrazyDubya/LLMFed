import { useEffect, useState } from 'react';
import { api, type FranchiseDesk } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import FranchiseGuidanceForm from './FranchiseGuidanceForm';
import FranchiseQueue from './FranchiseQueue';
import FranchiseRecord from './FranchiseRecord';

interface FranchisePanelProps {
  federationId: string;
  /** Changes when the day moves on, so the desk is read again. */
  dayKey?: string | null;
}

/** How your franchise runs when you're not there: guidance, the queue, what waits on you and what it decided. */
export default function FranchisePanel({ federationId, dayKey }: FranchisePanelProps) {
  const [desk, setDesk] = useState<FranchiseDesk | null>(null);
  const [loadError, setLoadError] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getFranchise(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted) { setDesk(data); setLoadError(''); } })
      .catch(e => { if (!controller.signal.aborted) setLoadError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (loadError) return <p role="alert" className="text-sm text-red-400">{loadError}</p>;
  if (!desk) return <p className="text-sm text-gray-500">Opening the franchise desk…</p>;

  /** Runs one change. True when it was saved. */
  const act = async (fn: () => Promise<FranchiseDesk>): Promise<boolean> => {
    if (busy) return false;
    setBusy(true);
    setError('');
    try {
      setDesk(await fn());
      return true;
    } catch (e) {
      setError(getErrorMessage(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const shared = { desk, busy, act, federationId };
  return (
    <div className="space-y-4" data-testid="franchise">
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      <FranchiseRecord {...shared} part="waiting" />
      <FranchiseGuidanceForm {...shared} />
      <FranchiseQueue {...shared} />
      <FranchiseRecord {...shared} part="made" />
    </div>
  );
}

export interface FranchisePartProps {
  desk: FranchiseDesk;
  busy: boolean;
  act: (fn: () => Promise<FranchiseDesk>) => Promise<boolean>;
  federationId: string;
}
