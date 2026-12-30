import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import {
  INTENT_STATUS_CLASSES,
  INTENT_STATUS_LABELS,
  describeIntent,
} from '../utils/intents';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { Skeleton } from './ui';

const SHOWN = 8;

/**
 * "My requests": what this wrestler has asked the booker for and the answers.
 * Reloads when `dayKey` (the world's current date) changes.
 */
type AskKind = 'request_match' | 'open_challenge';

const ASK_LABELS: Record<AskKind, string> = {
  request_match: 'Ask for a match',
  open_challenge: 'Issue an open challenge',
};

export default function MyRequestsPanel({ worldId, wrestlerId, dayKey }: {
  worldId: string;
  wrestlerId: string;
  dayKey?: string | null;
}) {
  const [actionError, setActionError] = useState('');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState<{ kind: AskKind; day: string | null | undefined } | null>(null);

  const query = useQuery({
    queryKey: ['wrestler-intents', wrestlerId, dayKey ?? null],
    queryFn: async ({ signal }) => (await api.getWrestlerIntents(wrestlerId, signal))?.intents ?? null,
    ...DAY_QUERY_OPTIONS,
  });

  const intents = query.data ?? null;
  const error = actionError || (query.isError ? getErrorMessage(query.error) : '');
  const sentToday = sent !== null && sent.day === dayKey;
  const hasOpen = (intents ?? []).some(i => i.status === 'pending' || i.status === 'granted');

  async function ask(kind: AskKind) {
    setSending(true);
    try {
      await api.submitAction(worldId, kind, { wrestler_id: wrestlerId });
      setSent({ kind, day: dayKey });
      setActionError('');
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <section aria-label="My requests" className="bg-panel rounded-lg border border-gray-800 p-4">
      <SectionHeading as="h2" variant="panel" className="text-white font-medium">My requests</SectionHeading>
      <p className="mt-1 text-xs text-gray-500">What you've asked the booker for, and what they said.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {(Object.keys(ASK_LABELS) as AskKind[]).map(kind => (
          <button
            key={kind}
            type="button"
            disabled={sending || sentToday || hasOpen}
            onClick={() => { void ask(kind); }}
            className="rounded border border-amber-800 px-3 py-1.5 text-xs text-amber-300 hover:bg-amber-950 disabled:opacity-50"
          >
            {ASK_LABELS[kind]}
          </button>
        ))}
      </div>
      {sentToday && sent && (
        <p aria-live="polite" className="mt-2 text-xs text-green-400">
          Sent. The booker sees your {sent.kind === 'open_challenge' ? 'open challenge' : 'match request'} when the day advances.
        </p>
      )}
      {!sentToday && hasOpen && (
        <p className="mt-2 text-xs text-gray-500">You already have a request with the booker.</p>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-red-400">Couldn't load your requests: {error}</p>}
      {!intents && !error && <Skeleton lines={2} className="mt-3" label="Loading requests" />}
      {intents && intents.length === 0 && (
        <p className="mt-3 text-sm text-gray-500">No requests yet. Use the buttons above to ask the booker for a match.</p>
      )}
      {intents && intents.length > 0 && (
        <ul className="mt-3 space-y-2">
          {intents.slice(0, SHOWN).map(intent => (
            <li key={intent.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="text-gray-300">
                {describeIntent(intent, false)}
                {intent.created_date && <span className="ml-1 text-xs text-gray-500">({intent.created_date})</span>}
              </span>
              <span className="flex items-center gap-2">
                {intent.resolution_note && <span className="text-xs text-gray-500">{intent.resolution_note}</span>}
                <span className={`rounded px-2 py-0.5 text-xs ${INTENT_STATUS_CLASSES[intent.status]}`}>
                  {INTENT_STATUS_LABELS[intent.status]}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
