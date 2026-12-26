import { useCallback, useEffect, useState } from 'react';
import { api, type BriefcaseView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface BriefcasePanelProps {
  federationId: string;
  /** Changes when the day moves on, so the briefcase is read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';

function isView(data: unknown): data is BriefcaseView {
  return !!data && typeof data === 'object' && Array.isArray((data as BriefcaseView).history)
    && Array.isArray((data as BriefcaseView).briefcases) && Array.isArray((data as BriefcaseView).divisions);
}

const LABELS = { men: "men's briefcase", women: "women's briefcase", open: 'briefcase' };

function pastLine(status: string, outcome: string | null): string {
  if (status === 'cashed') return outcome === 'won' ? 'cashed in and won' : 'cashed in and lost';
  if (status === 'expired') return 'ran out unused';
  return 'left with the holder';
}

/** The promotion's briefcases, one a division: who holds each, where they could cash in, and the cash-in itself. */
export default function BriefcasePanel({ federationId, dayKey }: BriefcasePanelProps) {
  const [view, setView] = useState<BriefcaseView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback((signal?: AbortSignal) => {
    api.getBriefcase(federationId, signal)
      .then(data => { if (!signal?.aborted && isView(data)) setView(data); })
      .catch(e => { if (!signal?.aborted) setError(getErrorMessage(e)); });
  }, [federationId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load, dayKey]);

  const cashIn = async (showId: string, caseId: string) => {
    setBusy(true);
    setError('');
    try {
      const data = await api.cashInBriefcase(federationId, showId, caseId);
      if (isView(data)) setView(data);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (!view) return null;
  const free = view.divisions.filter(d => d.can_contest).map(d => LABELS[d.division]);
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="briefcase-heading">
      <SectionHeading as="h2" variant="panel" id="briefcase-heading" className="text-sm font-semibold text-amber-300">Briefcases</SectionHeading>
      {view.briefcases.map(c => (
        <div key={c.id} className="space-y-1">
          <p className="text-sm text-gray-200" data-testid="briefcase-holder">
            {c.holder_name} holds the {LABELS[c.division]}
            {c.championship_name ? ` for the ${c.championship_name}` : ''}
            {c.champion_name ? ` (champion: ${c.champion_name})` : ''}, with {c.days_left} days left.
          </p>
          {c.status === 'pending' ? (
            <p className="text-xs text-amber-300">The cash-in is on the card. It happens right after the champion's match.</p>
          ) : c.cash_in_shows.length > 0 ? (
            <ul className="space-y-1">
              {c.cash_in_shows.map(s => (
                <li key={s.show_id} className="flex items-center justify-between gap-2 text-xs text-gray-300">
                  <span>{s.show_name} ({s.game_date}){s.is_live ? ', live now' : ''}</span>
                  <button type="button" className={button} disabled={busy} onClick={() => cashIn(s.show_id, c.id)}>
                    {s.is_live ? 'Cash in next' : 'Cash in here'}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-gray-500">Book the champion on a show and the holder can cash in right after the champion's match.</p>
          )}
        </div>
      ))}
      {free.length > 0 ? (
        <p className="text-xs text-gray-400">
          The {free.join(' and the ')} {free.length > 1 ? 'are' : 'is'} free. Book a ladder match with the briefcase on the line
          to give someone a title shot they can cash in any time in the next year.
        </p>
      ) : view.briefcases.length === 0 && (
        <p className="text-xs text-gray-400">{view.divisions.map(d => d.blocked_by).filter(Boolean).join('. ')}.</p>
      )}
      {view.history.length > 0 && (
        <ul className="text-xs text-gray-500 space-y-0.5">
          {view.history.map(h => (
            <li key={h.id}>{h.holder_name} won the {LABELS[h.division]} on {h.won_on} and {pastLine(h.status, h.outcome)}.</li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
