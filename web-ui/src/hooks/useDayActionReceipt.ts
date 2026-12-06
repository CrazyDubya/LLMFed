import { useCallback, useMemo, useState } from 'react';
import { api, type PlayerAction } from '../api/client';

type ReceiptStatus = 'pending' | 'completed' | 'failed' | 'unknown';
type Scope = { worldId: string | null; playerEntityId: string | null };

function receiptStatus(status?: string): ReceiptStatus {
  switch (status) {
    case 'pending':
    case 'processing':
      return 'pending';
    case 'completed':
    case 'failed':
      return status;
    default:
      return 'unknown';
  }
}

export function useDayActionReceipt(worldId: string | null, playerEntityId: string | null) {
  const scope = useMemo(() => ({ worldId, playerEntityId }), [worldId, playerEntityId]);
  const [receipt, setReceipt] = useState<{ scope: Scope; label: string; status: ReceiptStatus } | null>(null);

  const trackAction = useCallback((action: PlayerAction, label: string) => {
    const submitted = { scope, label, status: receiptStatus(action.status) };
    setReceipt(submitted);

    return async () => {
      if (!worldId) return;
      let status: ReceiptStatus = 'unknown';
      try {
        const actions = await api.listActions(worldId);
        status = receiptStatus(actions.find(row => row.id === action.id)?.status);
      } catch {
        // The action was queued even if its outcome could not be checked.
      }
      setReceipt(current => current === submitted ? { ...submitted, status } : current);
    };
  }, [scope, worldId]);

  return {
    receipt: receipt?.scope === scope ? receipt : null,
    dismissReceipt: () => setReceipt(null),
    trackAction,
  };
}
