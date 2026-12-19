import { useState } from 'react';
import type { FederationIntents, IntentDecision, WrestlerIntent } from '../../api/client';
import {
  INTENT_STATUS_CLASSES,
  INTENT_STATUS_LABELS,
  describeIntent,
  intentCost,
  intentTypeLabel,
} from '../../utils/intents';

type Props = {
  data: FederationIntents | null;
  error: string;
  busyId: string | null;
  onResolve: (intentId: string, decision: IntentDecision, note?: string) => Promise<void>;
  onRetry: () => void;
};

const RECENT_LIMIT = 15;

function deferCount(intent: WrestlerIntent): number {
  const deferred = intent.payload?.deferred;
  return typeof deferred === 'number' ? deferred : 0;
}

function PendingRow({ intent, busy, onResolve }: {
  intent: WrestlerIntent;
  busy: boolean;
  onResolve: Props['onResolve'];
}) {
  const [note, setNote] = useState('');
  const deferred = deferCount(intent);
  const cost = intentCost(intent);
  const decide = (decision: IntentDecision) => { void onResolve(intent.id, decision, note.trim() || undefined); };
  return (
    <li className="rounded border border-gray-800 bg-surface p-3" aria-label={describeIntent(intent)}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-sm text-white">{describeIntent(intent)}</p>
          <p className="mt-0.5 text-xs text-gray-500">
            {intentTypeLabel(intent.intent_type)}
            {intent.created_date ? ` · asked ${intent.created_date}` : ''}
            {intent.source === 'player' ? ' · from a player' : ''}
            {deferred > 0 ? ` · put off ${deferred} time${deferred === 1 ? '' : 's'}` : ''}
          </p>
          {cost && (
            <p className="mt-1 text-xs text-amber-300" data-testid="intent-cost">If you say no or let it sit: {cost}</p>
          )}
        </div>
        <div className="flex gap-2">
          <button type="button" disabled={busy} onClick={() => decide('grant')}
            className="rounded bg-green-700 px-3 py-1 text-xs text-white hover:bg-green-600 disabled:bg-gray-700">
            Grant
          </button>
          <button type="button" disabled={busy} onClick={() => decide('deny')}
            className="rounded bg-red-800 px-3 py-1 text-xs text-white hover:bg-red-700 disabled:bg-gray-700">
            Deny
          </button>
          <button type="button" disabled={busy} onClick={() => decide('defer')}
            className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-300 hover:border-gray-500 disabled:opacity-50">
            Later
          </button>
        </div>
      </div>
      <input
        type="text"
        value={note}
        onChange={e => setNote(e.target.value)}
        disabled={busy}
        maxLength={200}
        placeholder="Note to the wrestler (optional)"
        aria-label={`Note for ${intent.wrestler_name ?? 'wrestler'}`}
        className="mt-2 w-full rounded border border-gray-800 bg-panel px-2 py-1 text-xs text-gray-200"
      />
    </li>
  );
}

export default function LockerRoomTab({ data, error, busyId, onResolve, onRetry }: Props) {
  const intents = data?.intents ?? [];
  const pending = intents.filter(i => i.status === 'pending');
  const recent = intents
    .filter(i => i.status !== 'pending')
    .sort((a, b) => (b.resolved_date ?? b.created_date ?? '').localeCompare(a.resolved_date ?? a.created_date ?? ''))
    .slice(0, RECENT_LIMIT);

  return (
    <div className="space-y-4">
      {error && (
        <p role="alert" className="rounded border border-red-800 bg-red-900/30 p-3 text-sm text-red-300">
          The Locker Room could not be loaded: {error}{' '}
          <button type="button" onClick={onRetry} className="ml-2 underline">Retry</button>
        </p>
      )}
      {!data && !error && <p role="status" className="text-sm text-gray-400">Loading the Locker Room…</p>}
      {data && (
        <>
          <section className="rounded-lg border border-gray-800 bg-panel p-4">
            <h2 className="heading-display font-semibold text-white">Waiting on you ({pending.length})</h2>
            <p className="mt-1 text-sm text-gray-400">
              Wrestlers ask for matches, title shots and feuds. Granting books them on an upcoming card or starts
              the storyline. Turning them down, or leaving a request too long, costs morale.
            </p>
            {pending.length === 0 ? (
              <p className="mt-4 text-sm text-gray-500">Nobody is waiting on an answer.</p>
            ) : (
              <ul className="mt-4 space-y-2">
                {pending.map(intent => (
                  <PendingRow key={intent.id} intent={intent} busy={busyId === intent.id} onResolve={onResolve} />
                ))}
              </ul>
            )}
          </section>

          <section className="rounded-lg border border-gray-800 bg-panel p-4">
            <h2 className="heading-display font-semibold text-white">Recently answered</h2>
            {recent.length === 0 ? (
              <p className="mt-2 text-sm text-gray-500">No answered requests yet.</p>
            ) : (
              <ul className="mt-3 divide-y divide-gray-800">
                {recent.map(intent => (
                  <li key={intent.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                    <span className="text-gray-300">{describeIntent(intent)}</span>
                    <span className="flex items-center gap-2">
                      {intent.resolution_note && (
                        <span className="text-xs text-gray-500">{intent.resolution_note}</span>
                      )}
                      <span className={`rounded px-2 py-0.5 text-xs ${INTENT_STATUS_CLASSES[intent.status]}`}>
                        {INTENT_STATUS_LABELS[intent.status]}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}
