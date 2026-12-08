import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { api, type PlayerAction } from '../api/client';

type ReceiptStatus = 'pending' | 'completed' | 'failed' | 'unknown';
type Scope = { worldId: string | null; playerEntityId: string | null };
type Receipt = { scope: Scope; label: string; status: ReceiptStatus };
type TrackedAction = {
  id: string;
  receipt: Receipt;
  running: boolean;
  recheck: boolean;
};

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
  const activeScope = useRef<Scope | null>(null);
  const tracked = useRef<TrackedAction | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);

  useLayoutEffect(() => {
    activeScope.current = scope;
    return () => {
      activeScope.current = null;
      tracked.current = null;
    };
  }, [scope]);

  const trackAction = useCallback((action: PlayerAction, label: string) => {
    if (activeScope.current !== scope) return;
    const submitted = { scope, label, status: receiptStatus(action.status) };
    tracked.current = { id: action.id, receipt: submitted, running: false, recheck: false };
    setReceipt(submitted);
  }, [scope]);

  const refreshReceipt = useCallback(async () => {
    const action = tracked.current;
    if (!worldId || !action?.id || action.receipt.scope !== scope || activeScope.current !== scope) return;
    const unresolved = () => action.receipt.status === 'pending' || action.receipt.status === 'unknown';
    if (!unresolved()) return;
    if (action.running) {
      action.recheck = true;
      return;
    }
    action.running = true;
    do {
      action.recheck = false;
      const row = await api.getAction(worldId, action.id).catch(() => null);
      if (tracked.current !== action) return;
      action.receipt = { ...action.receipt, status: receiptStatus(row?.status) };
      setReceipt(action.receipt);
    } while (action.recheck && unresolved());
    action.running = false;
  }, [scope, worldId]);

  const dismissReceipt = useCallback(() => {
    if (activeScope.current === scope) {
      tracked.current = null;
      setReceipt(null);
    }
  }, [scope]);

  return {
    receipt: receipt?.scope === scope ? receipt : null,
    dismissReceipt,
    trackAction,
    refreshReceipt,
  };
}
