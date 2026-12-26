import { useEffect, useState } from 'react';
import { api, type LifeEventResponse, type LifeEvents } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { Button } from './ui';

const money = (n: number) => `$${Math.round(n).toLocaleString('en-US')}`;

/** News from your wrestlers' own lives. Offer time off, help, money or privacy. Shows nothing on a quiet week. */
export default function LifeEventsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string }) {
  const [view, setView] = useState<LifeEvents | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getLifeEvents(federationId, controller.signal)
      .then(next => { setView(next); setError(''); })
      .catch(() => undefined);
    return () => controller.abort();
  }, [federationId, dayKey]);

  const waiting = view?.waiting ?? [];
  const recent = view?.recent ?? [];
  if (waiting.length === 0 && recent.length === 0) return null;

  async function answer(id: string, response: LifeEventResponse) {
    setBusy(true);
    try {
      setView(await api.answerLifeEvent(id, response));
      setError('');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Life outside the ring" className="mb-4 rounded-lg border border-gray-800 bg-inset p-4">
      <h3 className="mb-2 text-sm font-semibold text-gray-300">Life outside the ring</h3>
      {error && <p role="alert" className="mb-2 text-xs text-red-400">{error}</p>}
      <ul className="space-y-3">
        {waiting.map(event => {
          const labels: Record<LifeEventResponse, string> = {
            time_off: 'Two weeks off', help: `Pay for help (${money(event.help_cost)})`,
            money: `Two weeks' pay (${money(event.money_cost)})`, privacy: 'Keep it private',
          };
          return (
            <li key={event.id} className="rounded border border-gray-700 p-2 text-xs text-gray-300">
              <p className="text-sm text-white">{event.summary}</p>
              <p className="mt-0.5 text-gray-500">
                {event.in_confidence ? 'They told you in confidence.' : 'The press knows.'} Answer by {event.answer_by}.
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {event.responses.map(response => (
                  <Button key={response} size="sm" variant="secondary" disabled={busy}
                    aria-label={`${event.name}: ${labels[response]}`} onClick={() => { void answer(event.id, response); }}>
                    {labels[response]}
                  </Button>
                ))}
              </div>
            </li>
          );
        })}
      </ul>
      {recent.length > 0 && (
        <ul className="mt-3 space-y-0.5 text-xs text-gray-400">
          {recent.map(row => <li key={row.id}><span className="text-gray-500">{row.on}</span> {row.outcome}</li>)}
        </ul>
      )}
    </section>
  );
}
